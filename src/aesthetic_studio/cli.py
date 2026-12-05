"""Command-line entry point for Aesthetic Studio."""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from dataclasses import asdict

from aesthetic_studio.media.library import MediaLibrary, MediaLibraryError
from aesthetic_studio.media.models import MediaKind
from aesthetic_studio.media.scanner import scan_media
from aesthetic_studio.media.thumbnails import ThumbnailError, create_thumbnail
from aesthetic_studio.media.validation import validate_assets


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
    scan_parser.add_argument("--json", action="store_true", help="Print the result as JSON.")

    thumbnail_parser = commands.add_parser(
        "thumbnails",
        help="Generate preview thumbnails for image and video assets in the library.",
    )
    thumbnail_parser.add_argument(
        "--library",
        default=".local/media-library.json",
        help="Library JSON path (default: .local/media-library.json).",
    )
    thumbnail_parser.add_argument(
        "--output-dir",
        default=".local/thumbnails",
        help="Thumbnail output directory (default: .local/thumbnails).",
    )
    thumbnail_parser.add_argument(
        "--size",
        default="320x320",
        help="Maximum thumbnail dimensions as WIDTHxHEIGHT (default: 320x320).",
    )
    thumbnail_parser.add_argument(
        "--force",
        action="store_true",
        help="Regenerate thumbnails even when a cached file already exists.",
    )
    thumbnail_parser.add_argument("--json", action="store_true", help="Print the result as JSON.")

    validate_parser = commands.add_parser(
        "validate",
        help="Check library records against their source files.",
    )
    validate_parser.add_argument(
        "--library",
        default=".local/media-library.json",
        help="Library JSON path (default: .local/media-library.json).",
    )
    validate_parser.add_argument("--json", action="store_true", help="Print the result as JSON.")
    return parser


def _load_library(path: str) -> MediaLibrary:
    return MediaLibrary.load(path)


def _run_scan(args: argparse.Namespace) -> int:
    result = scan_media(args.path, recursive=not args.no_recursive)
    try:
        library = _load_library(args.library)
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


def _run_thumbnails(args: argparse.Namespace) -> int:
    try:
        library = _load_library(args.library)
    except MediaLibraryError as exc:
        print(f"ERROR: {exc}")
        return 1

    try:
        dimensions = tuple(int(value) for value in args.size.lower().split("x"))
        if len(dimensions) != 2 or any(value <= 0 for value in dimensions):
            raise ValueError
    except ValueError:
        print("ERROR: --size must be two positive integers in WIDTHxHEIGHT format.")
        return 2

    generated: list[dict[str, str]] = []
    errors: list[dict[str, str]] = []
    for asset in library.assets.values():
        if asset.kind not in (MediaKind.IMAGE, MediaKind.VIDEO):
            continue
        try:
            thumbnail = create_thumbnail(
                asset,
                args.output_dir,
                size=dimensions,
                force=args.force,
            )
        except (ThumbnailError, OSError, ValueError) as exc:
            errors.append({"asset_id": asset.asset_id, "path": asset.path, "message": str(exc)})
        else:
            generated.append(
                {"asset_id": asset.asset_id, "path": asset.path, "thumbnail": str(thumbnail)}
            )

    if args.json:
        print(
            json.dumps(
                {
                    "summary": {
                        "eligible_count": len(generated) + len(errors),
                        "generated_count": len(generated),
                        "error_count": len(errors),
                    },
                    "thumbnails": generated,
                    "errors": errors,
                },
                indent=2,
            )
        )
    else:
        print(
            f"Processed {len(generated) + len(errors)} visual asset(s): "
            f"{len(generated)} thumbnail(s) available, {len(errors)} error(s)."
        )
        print(f"Thumbnail directory: {args.output_dir}")
        for error in errors:
            print(f"ERROR: {error['path']}: {error['message']}")

    return 1 if errors else 0


def _run_validate(args: argparse.Namespace) -> int:
    try:
        library = _load_library(args.library)
    except MediaLibraryError as exc:
        print(f"ERROR: {exc}")
        return 1

    issues = validate_assets(list(library.assets.values()))
    error_count = sum(issue.severity == "error" for issue in issues)
    warning_count = sum(issue.severity == "warning" for issue in issues)

    if args.json:
        print(
            json.dumps(
                {
                    "summary": {
                        "asset_count": len(library.assets),
                        "issue_count": len(issues),
                        "error_count": error_count,
                        "warning_count": warning_count,
                    },
                    "issues": [asdict(issue) for issue in issues],
                },
                indent=2,
            )
        )
    else:
        print(
            f"Validated {len(library.assets)} asset(s): {error_count} error(s), "
            f"{warning_count} warning(s)."
        )
        for issue in issues:
            print(f"{issue.severity.upper()} [{issue.code}] {issue.path}: {issue.message}")

    return 1 if error_count else 0


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command-line application and return a process exit code."""
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "scan":
        return _run_scan(args)
    if args.command == "thumbnails":
        return _run_thumbnails(args)
    if args.command == "validate":
        return _run_validate(args)

    parser.error("Unknown command.")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
