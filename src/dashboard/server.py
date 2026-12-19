"""Loopback-only dashboard and API connecting the local agent components."""

import argparse
import asyncio
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
from pathlib import Path
import re
import threading
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit
from uuid import uuid4

from dotenv import load_dotenv

from src.harness.models import AgentState, RunStatus
from src.harness.runner import _env_bool, run_agent
from src.rag.store import SQLiteRAGStore
from src.reporting.evaluate import (
    compare_evaluations,
    render_markdown,
    render_svg,
)
from src.reporting.exporter import export_playwright
from src.reporting.report import write_report
from src.reporting.schema import load_trace, write_trace

_LOG = logging.getLogger("src.dashboard")
_MAX_BODY_BYTES = 2 * 1024 * 1024
_SAFE_ID = re.compile(r"^[A-Za-z0-9._-]{1,120}$")
_STATIC = Path(__file__).parent / "static"


class RunManager:
    """Runs one authorized agent job at a time and publishes state snapshots."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._jobs: dict[str, dict[str, Any]] = {}

    def start(self, payload: dict[str, Any]) -> dict[str, Any]:
        url = _required_text(payload, "url", 2048)
        story = _required_text(payload, "story", 4000)
        parsed = urlsplit(url)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
        ):
            raise ValueError("url must be an absolute HTTP(S) URL without embedded credentials.")
        page_consent = payload.get("confirm_page_data_sharing")
        if type(page_consent) is not bool or not page_consent:
            raise ValueError("Confirm that rendered page data may be sent to the configured provider.")
        if not _env_bool("ALLOW_PAGE_DATA_TO_LLM", False):
            raise ValueError("The server must also enable ALLOW_PAGE_DATA_TO_LLM=true.")
        if not _configuration()["provider_configured"]:
            raise ValueError("Configure a supported provider, model, credential, and token pricing first.")
        mutation_consent = payload.get("confirm_mutating_actions", False)
        headless = payload.get("headless", True)
        if type(mutation_consent) is not bool or type(headless) is not bool:
            raise ValueError("Consent and headless fields must be booleans.")
        if mutation_consent and not _env_bool("ALLOW_MUTATING_ACTIONS", False):
            raise ValueError("The server must also enable ALLOW_MUTATING_ACTIONS=true.")

        with self._lock:
            if any(job["status"] in {"queued", "running"} for job in self._jobs.values()):
                raise RuntimeError("A run is already active; wait for it to finish before starting another.")
            run_id = uuid4().hex
            initial_state = AgentState(goal=story, current_url=url)
            job = {
                "id": run_id,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "status": "queued",
                "request": {
                    "url": url,
                    "story": story,
                    "headless": headless,
                    "confirm_mutating_actions": mutation_consent,
                },
                "state": initial_state.model_dump(mode="json"),
                "trace_path": None,
                "error": None,
            }
            self._jobs[run_id] = job
            worker = threading.Thread(
                target=self._run_worker,
                args=(run_id, page_consent, mutation_consent, headless),
                name=f"qa-run-{run_id[:8]}",
                daemon=True,
            )
            worker.start()
            return self._public_job(job)

    def get(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(run_id)
            return self._public_job(job) if job else None

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            jobs = sorted(
                self._jobs.values(),
                key=lambda job: job["created_at"],
                reverse=True,
            )
            return [self._public_job(job) for job in jobs[:50]]

    def _run_worker(
        self,
        run_id: str,
        page_consent: bool,
        mutation_consent: bool,
        headless: bool,
    ) -> None:
        with self._lock:
            self._jobs[run_id]["status"] = "running"
        request = self._jobs[run_id]["request"]
        namespace = argparse.Namespace(
            url=request["url"],
            story=request["story"],
            headless=headless,
            max_steps=None,
        )

        def publish(state: AgentState) -> None:
            with self._lock:
                job = self._jobs[run_id]
                job["state"] = state.model_dump(mode="json")
                job["status"] = state.status.value

        try:
            state, trace_path = asyncio.run(
                run_agent(
                    namespace,
                    confirm_page_data_sharing=page_consent,
                    confirm_mutating_actions=mutation_consent,
                    on_progress=publish,
                )
            )
            with self._lock:
                job = self._jobs[run_id]
                job["state"] = state.model_dump(mode="json")
                job["status"] = state.status.value
                job["trace_path"] = str(trace_path)
        except Exception as exc:
            _LOG.exception("Agent run %s failed", run_id)
            with self._lock:
                job = self._jobs[run_id]
                state = AgentState.model_validate(job["state"])
                state.status = RunStatus.FAILED
                state.stop_reason = "agent run failed"
                state.errors.append(f"{type(exc).__name__}: {exc}")
                state.final_output = {
                    "status": state.status.value,
                    "stop_reason": state.stop_reason,
                }
                trace_path = (
                    Path(os.getenv("TRACE_OUTPUT_DIR", "reports/traces"))
                    / f"{state.scenario_id}.json"
                )
                job["state"] = state.model_dump(mode="json")
                job["status"] = state.status.value
                job["error"] = f"{type(exc).__name__}: {exc}"
                job["trace_path"] = str(write_trace(state, trace_path))

    @staticmethod
    def _public_job(job: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": job["id"],
            "created_at": job["created_at"],
            "status": job["status"],
            "request": job["request"],
            "state": job["state"],
            "trace_path": job["trace_path"],
            "error": job["error"],
        }


_RUNS = RunManager()


class DashboardHandler(BaseHTTPRequestHandler):
    server_version = "KiteDashboard/1"

    def do_GET(self) -> None:
        if not self._valid_host():
            self._send_json(403, {"error": "Only loopback requests are accepted."})
            return
        path = urlsplit(self.path).path
        try:
            if path == "/":
                self._send_static("index.html", "text/html; charset=utf-8")
            elif path == "/assets/app.js":
                self._send_static("app.js", "text/javascript; charset=utf-8")
            elif path == "/assets/styles.css":
                self._send_static("styles.css", "text/css; charset=utf-8")
            elif path == "/health":
                self._send_json(200, {"status": "ok"})
            elif path == "/api/config":
                self._send_json(200, _configuration())
            elif path == "/api/runs":
                self._send_json(200, {"runs": _RUNS.list()})
            elif path.startswith("/api/runs/"):
                run_id = _safe_path_id(path.removeprefix("/api/runs/"))
                job = _RUNS.get(run_id)
                self._send_json(200 if job else 404, job or {"error": "Run not found."})
            elif path == "/api/traces":
                self._send_json(200, _list_traces())
            elif path.startswith("/api/traces/"):
                trace_id = _safe_path_id(path.removeprefix("/api/traces/"))
                self._send_json(200, _read_trace(trace_id))
            elif path == "/api/rag/search":
                query = parse_qs(urlsplit(self.path).query).get("q", [""])[0]
                if not query.strip():
                    raise ValueError("Provide a non-empty q search query.")
                store = SQLiteRAGStore(os.getenv("RAG_DB_PATH", "data/qa-context.sqlite3"))
                results = [
                    {
                        "document_id": item.document_id,
                        "content": item.content,
                        "metadata": item.metadata,
                        "score": item.score,
                    }
                    for item in store.retrieve(query, limit=8)
                ]
                self._send_json(200, {"results": results})
            elif path == "/api/evaluations":
                self._send_json(200, {"evaluations": _list_evaluations()})
            else:
                self._send_json(404, {"error": "Not found."})
        except (OSError, ValueError, KeyError) as exc:
            self._send_json(400, {"error": str(exc)})

    def do_POST(self) -> None:
        if not self._valid_host():
            self._send_json(403, {"error": "Only loopback requests are accepted."})
            return
        if not self._same_origin():
            self._send_json(403, {"error": "Cross-origin requests are not accepted."})
            return
        try:
            payload = self._read_json()
            path = urlsplit(self.path).path
            if path == "/api/runs":
                self._send_json(202, _RUNS.start(payload))
            elif path == "/api/reports":
                self._create_report(payload)
            elif path == "/api/exports":
                self._create_export(payload)
            elif path == "/api/rag/documents":
                self._index_document(payload)
            elif path == "/api/evaluations":
                self._create_evaluation(payload)
            else:
                self._send_json(404, {"error": "Not found."})
        except (KeyError, OSError, ValueError) as exc:
            self._send_json(400, {"error": str(exc)})
        except RuntimeError as exc:
            self._send_json(409, {"error": str(exc)})
        except Exception:
            _LOG.exception("Dashboard API request failed")
            self._send_json(500, {"error": "The backend operation failed; check the server log."})

    def _create_report(self, payload: dict[str, Any]) -> None:
        trace_id = _safe_path_id(_required_text(payload, "trace_id", 120))
        trace_path = _trace_path(trace_id)
        markdown_path, json_path = write_report(trace_path, Path("reports/generated"))
        self._send_json(
            201,
            {
                "markdown": markdown_path.read_text(encoding="utf-8"),
                "report": json.loads(json_path.read_text(encoding="utf-8")),
            },
        )

    def _create_export(self, payload: dict[str, Any]) -> None:
        trace_id = _safe_path_id(_required_text(payload, "trace_id", 120))
        base_url = payload.get("base_url")
        if base_url is not None and not isinstance(base_url, str):
            raise ValueError("base_url must be a string.")
        trace_path = _trace_path(trace_id)
        output_path = Path("reports/generated") / f"{trace_id}.spec.ts"
        export_playwright(trace_path, output_path, base_url=base_url)
        self._send_json(201, {"source": output_path.read_text(encoding="utf-8")})

    def _index_document(self, payload: dict[str, Any]) -> None:
        document_id = _required_text(payload, "document_id", 200)
        content = _required_text(payload, "content", 1_000_000)
        metadata = payload.get("metadata", {})
        if not isinstance(metadata, dict):
            raise ValueError("metadata must be a JSON object.")
        store = SQLiteRAGStore(os.getenv("RAG_DB_PATH", "data/qa-context.sqlite3"))
        count = store.index_text(document_id, content, metadata)
        self._send_json(201, {"document_id": document_id, "chunks_indexed": count})

    def _create_evaluation(self, payload: dict[str, Any]) -> None:
        comparison = compare_evaluations(payload.get("dataset"), payload.get("runs"))
        evaluation_id = uuid4().hex
        output = Path("reports/evaluation") / evaluation_id
        output.mkdir(parents=True, exist_ok=False)
        (output / "comparison.json").write_text(
            json.dumps(comparison, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        (output / "comparison.md").write_text(render_markdown(comparison), encoding="utf-8")
        (output / "comparison.svg").write_text(render_svg(comparison), encoding="utf-8")
        self._send_json(201, {"id": evaluation_id, "comparison": comparison})

    def _read_json(self) -> dict[str, Any]:
        if self.headers.get_content_type() != "application/json":
            raise ValueError("Content-Type must be application/json.")
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise ValueError("Content-Length must be an integer.") from exc
        if length < 1 or length > _MAX_BODY_BYTES:
            raise ValueError(f"Request body must be between 1 and {_MAX_BODY_BYTES} bytes.")
        body = json.loads(self.rfile.read(length), parse_constant=_reject_constant)
        if not isinstance(body, dict):
            raise ValueError("Request body must be a JSON object.")
        return body

    def _same_origin(self) -> bool:
        origin = self.headers.get("Origin")
        if not origin:
            return True
        parsed = urlsplit(origin)
        return parsed.scheme == "http" and parsed.netloc == self.headers.get("Host")

    def _valid_host(self) -> bool:
        host_header = self.headers.get("Host", "")
        host = urlsplit(f"//{host_header}").hostname
        return host in {"127.0.0.1", "::1", "localhost"}

    def _send_static(self, filename: str, content_type: str) -> None:
        try:
            body = (_STATIC / filename).read_bytes()
        except OSError:
            self._send_json(404, {"error": "Dashboard asset not found."})
            return
        self.send_response(200)
        self._headers(content_type, len(body))
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status: int, value: Any) -> None:
        body = json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.send_response(status)
        self._headers("application/json; charset=utf-8", len(body))
        self.end_headers()
        self.wfile.write(body)

    def _headers(self, content_type: str, length: int) -> None:
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "connect-src 'self'; img-src 'self' data:; object-src 'none'; "
            "base-uri 'none'; frame-ancestors 'none'",
        )

    def log_message(self, format_string: str, *args: Any) -> None:
        _LOG.info("%s - %s", self.client_address[0], format_string % args)


def _configuration() -> dict[str, Any]:
    provider = os.getenv("LLM_PROVIDER", "").strip().lower()
    if not provider:
        configured_names = [
            name
            for name, variable in (("gemini", "GEMINI_API"), ("groq", "GROQ_API"))
            if os.getenv(variable, "").strip()
        ]
        if len(configured_names) == 1:
            provider = configured_names[0]
    credential_name = {"gemini": "GEMINI_API", "groq": "GROQ_API"}.get(provider)
    configured = bool(
        credential_name
        and os.getenv(credential_name, "").strip()
        and os.getenv("LLM_MODEL", "").strip()
        and os.getenv("LLM_INPUT_USD_PER_MILLION", "").strip()
        and os.getenv("LLM_OUTPUT_USD_PER_MILLION", "").strip()
    )
    return {
        "provider": provider or "not configured",
        "provider_configured": configured,
        "page_data_sharing_enabled": _env_bool("ALLOW_PAGE_DATA_TO_LLM", False),
        "mutating_actions_enabled": _env_bool("ALLOW_MUTATING_ACTIONS", False),
        "trace_count": len(list(_trace_directory().glob("*.json"))),
    }


def _trace_directory() -> Path:
    return Path(os.getenv("TRACE_OUTPUT_DIR", "reports/traces"))


def _trace_path(trace_id: str) -> Path:
    path = _trace_directory() / f"{trace_id}.json"
    if not path.is_file():
        raise ValueError(f"Trace {trace_id!r} does not exist.")
    return path


def _list_traces() -> dict[str, Any]:
    traces = []
    errors = []
    for path in sorted(_trace_directory().glob("*.json"), key=lambda item: item.stat().st_mtime, reverse=True)[:100]:
        try:
            trace = load_trace(path)
            traces.append(
                {
                    "id": trace["scenario_id"],
                    "title": trace["title"],
                    "verified": trace["verified"],
                    "step_count": len(trace["steps"]),
                    "modified_at": datetime.fromtimestamp(
                        path.stat().st_mtime, timezone.utc
                    ).isoformat(),
                }
            )
        except ValueError as exc:
            errors.append({"file": path.name, "error": str(exc)})
    return {"traces": traces, "errors": errors}


def _read_trace(trace_id: str) -> dict[str, Any]:
    trace = load_trace(_trace_path(trace_id))
    if trace["scenario_id"] != trace_id:
        raise ValueError("Trace identifier does not match the requested file.")
    return trace


def _list_evaluations() -> list[dict[str, Any]]:
    root = Path("reports/evaluation")
    results = []
    if not root.exists():
        return results
    for path in sorted(root.glob("*/comparison.json"), key=lambda item: item.stat().st_mtime, reverse=True)[:50]:
        comparison = json.loads(path.read_text(encoding="utf-8"))
        results.append(
            {
                "id": path.parent.name,
                "scenario_count": comparison["scenario_count"],
                "agents": comparison["agents"],
            }
        )
    return results


def _required_text(payload: dict[str, Any], key: str, max_length: int) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip() or len(value) > max_length:
        raise ValueError(f"{key} must be a non-empty string of at most {max_length} characters.")
    return value.strip()


def _safe_path_id(value: str) -> str:
    decoded = unquote(value)
    if not _SAFE_ID.fullmatch(decoded):
        raise ValueError("The identifier contains invalid characters.")
    return decoded


def _reject_constant(value: str) -> None:
    raise ValueError(f"Non-finite JSON value is not permitted: {value}")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run the local QA dashboard.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    return parser


def main() -> None:
    env_file = Path(__file__).resolve().parents[1] / ".env"
    load_dotenv(env_file, override=False)
    args = _build_parser().parse_args()
    if args.host not in {"127.0.0.1", "::1", "localhost"}:
        raise SystemExit("The dashboard may only bind to loopback.")
    if not 1 <= args.port <= 65535:
        raise SystemExit("--port must be between 1 and 65535.")
    server = ThreadingHTTPServer((args.host, args.port), DashboardHandler)
    server.daemon_threads = True
    print(f"QA dashboard listening on http://{args.host}:{args.port}/", flush=True)
    try:
        server.serve_forever()
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
