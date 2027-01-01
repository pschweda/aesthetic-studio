"""Ordered render metadata for manual publishing and the campaign planner."""

from __future__ import annotations

import csv
import re
import tempfile
from pathlib import Path, PureWindowsPath

LEGACY_FIELDS = ("queue_number", "filename", "seed", "hook", "caption", "hashtags")
FIELDS = ("batch_number", *LEGACY_FIELDS)
MANIFEST_NAME = "hooks-captions.csv"
LEGACY_NAME = re.compile(r".+-hooks-captions(?: \(\d+\))?\.csv", re.IGNORECASE)


def queued_output_path(base: Path, index: int, seed: int) -> Path:
    return base.with_name(f"{base.stem}-{index:03d}-seed-{seed}{base.suffix or '.mp4'}")


def write_post_manifest(path: Path, rows: list[dict]) -> None:
    """Atomically save all completed rows, including earlier batches."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8-sig", newline="", dir=path.parent, delete=False,
        ) as stream:
            temporary = Path(stream.name)
            writer = csv.DictWriter(stream, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows({"batch_number": 1, **row} for row in rows)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _read_manifest_rows(path: Path) -> list[dict]:
    """Accept legacy one-batch files and current, ordered multi-batch files."""
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        header = reader.fieldnames or []
        if len(header) != len(set(header)) or set(header) not in (set(FIELDS), set(LEGACY_FIELDS)):
            raise ValueError(f"Not an Aesthetic Studio render caption manifest: {path.name}")
        raw_rows = list(reader)
    rows = []
    previous = (0, 0)
    filenames = set()
    for row in raw_rows:
        try:
            batch = int(row.get("batch_number", "1"))
            number = int(row["queue_number"])
            name = row["filename"]
            if (None in row or any(value is None for value in row.values())
                    or batch < 1 or number < 1 or (batch, number) <= previous
                    or not name or Path(name).name != name or PureWindowsPath(name).name != name
                    or Path(name).suffix.lower() != ".mp4"
                    or name.casefold() in filenames):
                raise ValueError("Invalid or duplicate render manifest row.")
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid render manifest row in {path.name}: {row}") from exc
        previous = (batch, number)
        filenames.add(name.casefold())
        rows.append({**row, "batch_number": batch, "queue_number": number})
    return rows


def _signature(path: Path) -> tuple[int, int, int] | None:
    """Detect another editor changing a caption file while the queue runs."""
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    return (stat.st_mtime_ns, stat.st_size, stat.st_ino)


def _replace_video_row(rows: list[dict], row: dict) -> list[dict]:
    """A replaced MP4 has only one current caption; retain the latest assignment."""
    key = row["filename"].casefold()
    return [old for old in rows if old["filename"].casefold() != key] + [row]


class FolderPostManifest:
    """One caption file per output folder, checkpointed after each rendered video."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        canonical = directory / MANIFEST_NAME
        candidates = sorted(
            (
                path for path in directory.iterdir()
                if path.is_file()
                and (path.name.casefold() == MANIFEST_NAME or LEGACY_NAME.fullmatch(path.name))
            ),
            key=lambda path: (path.stat().st_mtime_ns, path.name.casefold()),
        ) if directory.exists() else []
        # Prefer an already consolidated file even when superseded legacy
        # files are still present (for example if an archive move was interrupted).
        upgraded = []
        for path in candidates:
            with path.open(encoding="utf-8-sig", newline="") as stream:
                header = next(csv.reader(stream), [])
            if "batch_number" in header:
                upgraded.append(path)
        # Reuse an existing filename instead of creating another CSV.
        self.path = next(
            (path for path in candidates if path.name.casefold() == MANIFEST_NAME),
            (upgraded or candidates or [canonical])[0],
        )
        sources = [self.path, *(path for path in candidates if path != self.path)]
        self._signatures = {path: _signature(path) for path in sources}
        self._rows: list[dict] = []
        last_batch = 0
        latest_by_filename: dict[str, int] = {}
        for source in sources:
            if self._signatures[source] is None:
                continue
            rows = _read_manifest_rows(source)
            modified = self._signatures[source][0]
            if source == self.path:
                self._rows = rows
                latest_by_filename = {row["filename"].casefold(): modified for row in rows}
                last_batch = max((row["batch_number"] for row in rows), default=0)
                continue
            # Legacy exports are independent render processes. Renumber their batches
            # after the primary manifest and keep only the latest caption per filename.
            offset = last_batch
            for row in rows:
                key = row["filename"].casefold()
                # A newer consolidated export already owns the caption for
                # this video; do not resurrect an older assignment on retry.
                if key in latest_by_filename and latest_by_filename[key] >= modified:
                    continue
                row["batch_number"] += offset
                self._rows = _replace_video_row(self._rows, row)
                latest_by_filename[key] = modified
                last_batch = max(last_batch, row["batch_number"])
        self.batch_number = last_batch + 1
        self._last_queue_number = 0

    def append(self, row: dict) -> None:
        """Append one completed render without rewriting any earlier assignments."""
        if row["queue_number"] != self._last_queue_number + 1:
            raise ValueError("Render manifest rows must be appended in queue order.")
        for path, signature in self._signatures.items():
            if _signature(path) != signature:
                raise ValueError(
                    f"Caption manifest changed during rendering: {path.name}. "
                    "Close other editors and retry to avoid overwriting their changes."
                )
        updated = _replace_video_row(self._rows, {**row, "batch_number": self.batch_number})
        write_post_manifest(self.path, updated)
        self._rows = updated
        self._last_queue_number = row["queue_number"]
        self._signatures[self.path] = _signature(self.path)

        # Only after the combined file is safely committed, move superseded
        # generated manifests to a backup subfolder; never delete their contents.
        for source in list(self._signatures):
            if source == self.path:
                continue
            archive = self.directory / ".caption-manifest-backups"
            archive.mkdir(exist_ok=True)
            destination = archive / source.name
            count = 1
            while destination.exists():
                destination = archive / f"{source.stem} ({count}){source.suffix}"
                count += 1
            source.rename(destination)
            del self._signatures[source]


def read_post_manifest(path: Path) -> list[tuple[str, str]]:
    """Read captions in batch/queue order, paired to filenames relative to the manifest."""
    result = []
    for row in _read_manifest_rows(path):
        video = (path.parent / row["filename"]).resolve()
        if not video.is_file():
            raise ValueError(f"Rendered video not found: {video}")
        result.append((str(video), row["caption"]))
    return result
