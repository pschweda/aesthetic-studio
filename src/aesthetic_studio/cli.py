"""Command-line entry point for Aesthetic Studio."""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence

from aesthetic_studio.media.scanner import scan_media


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="aesthetic-studio",
        description="Inspect and manage media assets for Aesthetic Studio.",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    scan_parser = commands.add_parser("scan", help="Scan a file or directory for media assets.")
    scan_parser.add_argument("path", help="File or directory to scan.")
    scan_parser.add_argument(
        "--no-recursive",
        action="store_true",
        help="Only inspect files directly inside the supplied directory.",
    )
    scan_parser.add_argument(
        "--json",
        action="store_true",
        help="Print the scan result as JSON.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command-line application and return a process exit code."""
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "scan":
        result = scan_media(args.path, recursive=not args.no_recursive)
        if args.json:
            payload = {
                "summary": {
                    "scanned_count": result.scanned_count,
                    "error_count": len(result.errors),
                },
                "assets": [asset.to_dict() for asset in result.assets],
                "errors": [
                    {"path": error.path, "message": error.message} for error in result.errors
                ],
            }
            print(json.dumps(payload, indent=2))
        else:
            print(f"Imported {result.scanned_count} media asset(s).")
            for asset in result.assets:
                dimensions = (
                    f", {asset.width}x{asset.height}"
                    if asset.width is not None and asset.height is not None
                    else ""
                )
                duration = (
                    f", {asset.duration_seconds:.2f}s"
                    if asset.duration_seconds is not None
                    else ""
                )
                print(f"- [{asset.kind.value}] {asset.filename}{dimensions}{duration}")
            for error in result.errors:
                print(f"ERROR: {error.path}: {error.message}")
            if result.errors:
                print(f"Completed with {len(result.errors)} error(s).")

        return 1 if result.errors else 0

    parser.error("Unknown command.")
    return 2
