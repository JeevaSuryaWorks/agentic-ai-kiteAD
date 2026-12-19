"""Local SQLite full-text retrieval with metadata filters and duplicate checking."""

import json
import re
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from collections.abc import Generator
from typing import Any


@dataclass(frozen=True)
class RetrievedDocument:
    document_id: str
    content: str
    metadata: dict[str, Any]
    score: float


class SQLiteRAGStore:
    """Persistent FTS5 index; no remote embedding service or fabricated results."""

    def __init__(self, database_path: str | Path) -> None:
        self.database_path = str(database_path)
        if self.database_path != ":memory:":
            Path(self.database_path).parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @contextmanager
    def _connection(self) -> Generator[sqlite3.Connection, None, None]:
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._connection() as connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS documents ("
                "document_id TEXT PRIMARY KEY, content TEXT NOT NULL, metadata_json TEXT NOT NULL)"
            )
            connection.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS documents_fts USING fts5("
                "document_id UNINDEXED, content, tokenize='unicode61')"
            )

    def upsert(self, document_id: str, content: str, metadata: dict[str, Any]) -> None:
        if not document_id.strip() or not content.strip():
            raise ValueError("document_id and content must be non-empty.")
        metadata_json = json.dumps(metadata, ensure_ascii=True, allow_nan=False)
        with self._connection() as connection:
            connection.execute(
                "INSERT INTO documents(document_id, content, metadata_json) VALUES (?, ?, ?) "
                "ON CONFLICT(document_id) DO UPDATE SET content=excluded.content, "
                "metadata_json=excluded.metadata_json",
                (document_id, content, metadata_json),
            )
            connection.execute("DELETE FROM documents_fts WHERE document_id = ?", (document_id,))
            connection.execute(
                "INSERT INTO documents_fts(document_id, content) VALUES (?, ?)",
                (document_id, content),
            )

    def index_text(
        self,
        document_id: str,
        content: str,
        metadata: dict[str, Any],
        *,
        chunk_size: int = 2400,
        overlap: int = 200,
    ) -> int:
        if chunk_size < 1 or overlap < 0 or overlap >= chunk_size:
            raise ValueError("chunk_size must be positive and overlap smaller than chunk_size.")
        chunks = chunk_text(content, chunk_size=chunk_size, overlap=overlap)
        prefix = f"{document_id}#chunk-"
        with self._connection() as connection:
            old_ids = [
                row["document_id"]
                for row in connection.execute(
                    "SELECT document_id FROM documents WHERE substr(document_id, 1, ?) = ?",
                    (len(prefix), prefix),
                )
            ]
            for old_id in old_ids:
                connection.execute("DELETE FROM documents_fts WHERE document_id = ?", (old_id,))
                connection.execute("DELETE FROM documents WHERE document_id = ?", (old_id,))
        for index, chunk in enumerate(chunks):
            chunk_metadata = {**metadata, "chunk_index": index}
            self.upsert(f"{document_id}#chunk-{index}", chunk, chunk_metadata)
        return len(chunks)

    def delete(self, document_id: str) -> None:
        with self._connection() as connection:
            connection.execute("DELETE FROM documents WHERE document_id = ?", (document_id,))
            connection.execute("DELETE FROM documents_fts WHERE document_id = ?", (document_id,))

    def retrieve(
        self,
        query: str,
        *,
        limit: int = 5,
        filters: dict[str, Any] | None = None,
    ) -> list[RetrievedDocument]:
        if limit < 1:
            raise ValueError("limit must be positive.")
        terms = _fts_terms(query)
        if not terms:
            return []
        match = " OR ".join(f'"{term}"' for term in terms)
        filter_clause = ""
        parameters: list[Any] = [match]
        for key, value in (filters or {}).items():
            if key not in {"feature", "page_url", "severity", "status", "kind"}:
                raise ValueError(f"Unsupported metadata filter: {key}")
            filter_clause += f" AND json_extract(d.metadata_json, '$.{key}') = ?"
            parameters.append(value)
        parameters.append(limit)
        results: list[RetrievedDocument] = []
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT d.document_id, d.content, d.metadata_json, bm25(documents_fts) AS rank "
                "FROM documents_fts JOIN documents d USING(document_id) "
                f"WHERE documents_fts MATCH ?{filter_clause} ORDER BY rank LIMIT ?",
                parameters,
            )
            for row in rows:
                metadata = json.loads(row["metadata_json"])
                results.append(
                    RetrievedDocument(
                        document_id=row["document_id"],
                        content=row["content"],
                        metadata=metadata,
                        score=1.0 / (1.0 + abs(float(row["rank"]))),
                    )
                )
                if len(results) >= limit:
                    break
        return results

    def find_duplicate(
        self,
        title: str,
        actual: str,
        *,
        threshold: float = 0.6,
        filters: dict[str, Any] | None = None,
    ) -> RetrievedDocument | None:
        if not 0 <= threshold <= 1:
            raise ValueError("threshold must be between 0 and 1.")
        query = f"{title} {actual}".strip()
        candidates = self.retrieve(query, limit=10, filters=filters)
        query_terms = set(_fts_terms(query))
        best: RetrievedDocument | None = None
        best_score = 0.0
        for candidate in candidates:
            candidate_terms = set(_fts_terms(candidate.content))
            union = query_terms | candidate_terms
            score = len(query_terms & candidate_terms) / len(union) if union else 0.0
            if score > best_score:
                best_score = score
                best = RetrievedDocument(
                    candidate.document_id,
                    candidate.content,
                    candidate.metadata,
                    score,
                )
        return best if best is not None and best_score >= threshold else None


def _fts_terms(value: str) -> list[str]:
    return re.findall(r"[\w]+", value, flags=re.UNICODE)


def chunk_text(text: str, *, chunk_size: int = 2400, overlap: int = 200) -> list[str]:
    if chunk_size < 1 or overlap < 0 or overlap >= chunk_size:
        raise ValueError("chunk_size must be positive and overlap smaller than chunk_size.")
    normalized = " ".join(text.split())
    if not normalized:
        return []
    chunks: list[str] = []
    start = 0
    while start < len(normalized):
        end = min(start + chunk_size, len(normalized))
        if end < len(normalized):
            boundary = normalized.rfind(" ", start, end)
            if boundary > start + chunk_size // 2:
                end = boundary
        chunks.append(normalized[start:end])
        if end == len(normalized):
            break
        start = max(start + 1, end - overlap)
    return chunks
