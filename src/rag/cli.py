"""CLI for indexing product context and searching the local RAG database."""

import argparse
import json
from pathlib import Path

from src.rag.store import SQLiteRAGStore


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m src.rag.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    index = commands.add_parser("index", help="Index a text, Markdown, or JSON source file.")
    index.add_argument("file")
    index.add_argument("--db", default="data/qa-context.sqlite3")
    index.add_argument("--id", required=True)
    index.add_argument("--metadata", default="{}")
    search = commands.add_parser("search", help="Retrieve matching context.")
    search.add_argument("query")
    search.add_argument("--db", default="data/qa-context.sqlite3")
    search.add_argument("--limit", type=int, default=5)
    search.add_argument("--filter", action="append", default=[])
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    try:
        store = SQLiteRAGStore(args.db)
        if args.command == "index":
            source = Path(args.file)
            metadata = json.loads(args.metadata)
            if not isinstance(metadata, dict):
                raise ValueError("--metadata must decode to a JSON object.")
            metadata.setdefault("source", source.name)
            text = source.read_text(encoding="utf-8")
            count = store.index_text(args.id, text, metadata)
            print(json.dumps({"document_id": args.id, "chunks_indexed": count}))
        elif args.command == "search":
            filters = {}
            for item in args.filter:
                key, separator, value = item.partition("=")
                if not separator:
                    raise ValueError("--filter values must use key=value.")
                filters[key] = value
            results = store.retrieve(args.query, limit=args.limit, filters=filters)
            print(
                json.dumps(
                    [result.__dict__ for result in results],
                    ensure_ascii=False,
                    indent=2,
                )
            )
    except (OSError, ValueError) as exc:
        parser.exit(2, f"{parser.prog}: error: {exc}\n")


if __name__ == "__main__":
    main()
