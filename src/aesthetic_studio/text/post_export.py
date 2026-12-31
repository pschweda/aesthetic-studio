"""Ordered render metadata for manual publishing and the campaign planner."""

from __future__ import annotations

import csv
import tempfile
from pathlib import Path

FIELDS = ("queue_number", "filename", "seed", "hook", "caption", "hashtags")


def queued_output_path(base: Path, index: int, seed: int) -> Path:
    return base.with_name(f"{base.stem}-{index:03d}-seed-{seed}{base.suffix or '.mp4'}")


def write_post_manifest(path: Path, rows: list[dict]) -> None:
    """Replace the manifest after every successful render, never list failed outputs."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8-sig", newline="", dir=path.parent, delete=False,
        ) as stream:
            temporary = Path(stream.name)
            writer = csv.DictWriter(stream, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(rows)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def read_post_manifest(path: Path) -> list[tuple[str, str]]:
    """Read captions in queue order, paired to filenames relative to the manifest."""
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not set(FIELDS) <= set(reader.fieldnames or []):
            raise ValueError("Not an Aesthetic Studio render caption manifest.")
        rows = list(reader)
    result = []
    for expected, row in enumerate(rows, 1):
        name = row["filename"]
        if (row["queue_number"] != str(expected) or not name
                or Path(name).name != name or Path(name).suffix.lower() != ".mp4"
                or row["caption"] is None):
            raise ValueError("Invalid render manifest row.")
        video = (path.parent / name).resolve()
        if not video.is_file():
            raise ValueError(f"Rendered video not found: {video}")
        result.append((str(video), row["caption"]))
    if len({video for video, _ in result}) != len(result):
        raise ValueError("Duplicate video in render manifest.")
    return result
