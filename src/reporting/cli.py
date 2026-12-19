"""Command-line entry points for trace reporting, export, viewing, and evaluation."""

import argparse

from src.reporting.evaluate import write_comparison
from src.reporting.exporter import export_playwright
from src.reporting.report import write_report
from src.reporting.viewer import serve_viewer


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m src.reporting")
    commands = parser.add_subparsers(dest="command", required=True)

    report = commands.add_parser("report", help="Render a schema-v1 trace as Markdown and JSON.")
    report.add_argument("trace")
    report.add_argument("--out-dir", default="reports")

    export = commands.add_parser("export-playwright", help="Export a verified trace as a Playwright spec.")
    export.add_argument("trace")
    export.add_argument("--out", required=True)
    export.add_argument("--base-url")

    viewer = commands.add_parser("serve-viewer", help="Serve the local-only trace viewer.")
    viewer.add_argument("--host", default="127.0.0.1")
    viewer.add_argument("--port", type=int, default=8000)

    evaluate = commands.add_parser("evaluate", help="Compare at least two measured agent runs.")
    evaluate.add_argument("--dataset", required=True)
    evaluate.add_argument("--runs", required=True)
    evaluate.add_argument("--out-dir", default="reports/evaluation")
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    try:
        if args.command == "report":
            paths = write_report(args.trace, args.out_dir)
            for path in paths:
                print(path)
        elif args.command == "export-playwright":
            print(export_playwright(args.trace, args.out, base_url=args.base_url))
        elif args.command == "serve-viewer":
            serve_viewer(host=args.host, port=args.port)
        elif args.command == "evaluate":
            for path in write_comparison(args.dataset, args.runs, args.out_dir):
                print(path)
    except (OSError, ValueError) as exc:
        parser.exit(2, f"{parser.prog}: error: {exc}\n")


if __name__ == "__main__":
    main()
