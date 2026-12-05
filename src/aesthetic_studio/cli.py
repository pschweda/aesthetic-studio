"""Command-line entry point for Aesthetic Studio."""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence

from aesthetic_studio.media.library import MediaLibrary, MediaLibraryError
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
        "--library",
        default=".local/media-library.json",
        help="Library JSON path (default: .local/media-library.json).",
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
        try:
            library = MediaLibrary.load(args.library)
            newly_added = library.add_assets(result.assets)
            library.save(args.library)
        except MediaLibraryError as exc:
            print(f"ERROR: {exc}")
            return 1

        if args.json:
            payload = {
                "summary": {
                    "scanned_count": result.scanned_count,
                    "newly_added_count": newly_added,
                    "library_asset_count": len(library.assets),
                    "error_count": len(result.errors),
                },
                "assets": [asset.to_dict() for asset in result.assets],
                "errors": [
                    {"path": error.path, "message": error.message} for error in result.errors
                ],
            }
            print(json.dumps(payload, indent=2))
        else:
            print(
                f"Scanned {result.scanned_count} media asset(s); "
                f"added {newly_added} new record(s)."
            )
            print(f"Library contains {len(library.assets)} asset(s): {args.library}")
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


if (__name__ == "__main__"):
    raise SystemExit(main())
