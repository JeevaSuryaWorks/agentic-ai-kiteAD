import argparse
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Sequence
from urllib.parse import urlsplit

from .bug_report import write_bug_report
from .evaluation import evaluate, write_evaluation_files
from .playwright_export import trace_to_playwright
from .schemas import DataError, load_json, validate_trace


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Browser-agent trace reporting and evaluation toolkit")
    commands = parser.add_subparsers(dest="command", required=True)

    report = commands.add_parser("report", help="Generate Markdown and JSON bug reports from a trace")
    report.add_argument("trace", type=Path)
    report.add_argument("--out-dir", type=Path, default=Path("reports"))

    export = commands.add_parser("export-playwright", help="Export a verified trace as a Playwright spec")
    export.add_argument("trace", type=Path)
    export.add_argument("--out", type=Path, required=True)
    export.add_argument("--base-url", help="Fallback staging URL; may also be set with DEMO_STAGING_BASE_URL")

    evaluate_command = commands.add_parser("evaluate", help="Score recorded agent runs against a real evaluation dataset")
    evaluate_command.add_argument("--dataset", type=Path, required=True)
    evaluate_command.add_argument("--runs", type=Path, required=True)
    evaluate_command.add_argument("--out-dir", type=Path, default=Path("reports/evaluation"))

    viewer = commands.add_parser("serve-viewer", help="Serve the local trace viewer")
    viewer.add_argument("--host", default="127.0.0.1")
    viewer.add_argument("--port", type=int, default=8000)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "report":
            paths = write_bug_report(load_json(args.trace), args.out_dir)
            for path in paths:
                print(path)
        elif args.command == "export-playwright":
            source = validate_trace(load_json(args.trace))
            code = trace_to_playwright(source, args.base_url)
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(code, encoding="utf-8")
            print(args.out)
        elif args.command == "evaluate":
            result = evaluate(load_json(args.dataset), load_json(args.runs))
            for path in write_evaluation_files(result, args.out_dir):
                print(path)
        elif args.command == "serve-viewer":
            viewer_dir = Path(__file__).parent / "viewer"
            routes = {
                "/": (viewer_dir / "index.html", "text/html; charset=utf-8"),
                "/src/reporting/viewer/": (viewer_dir / "index.html", "text/html; charset=utf-8"),
                "/src/reporting/viewer/index.html": (viewer_dir / "index.html", "text/html; charset=utf-8"),
                "/src/reporting/viewer/styles.css": (viewer_dir / "styles.css", "text/css; charset=utf-8"),
                "/src/reporting/viewer/app.js": (viewer_dir / "app.js", "text/javascript; charset=utf-8"),
            }

            class ViewerHandler(BaseHTTPRequestHandler):
                def do_GET(self):
                    route = routes.get(urlsplit(self.path).path)
                    if route is None:
                        self.send_error(404)
                        return
                    file_path, content_type = route
                    content = file_path.read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", content_type)
                    self.send_header("Content-Length", str(len(content)))
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.end_headers()
                    self.wfile.write(content)

            server = ThreadingHTTPServer((args.host, args.port), ViewerHandler)
            print(f"Trace viewer: http://{args.host}:{args.port}/src/reporting/viewer/ (Ctrl+C to stop)")
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                server.server_close()
        return 0
    except (DataError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
