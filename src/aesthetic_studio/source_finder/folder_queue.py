"""Folder scanning and durable manifests for local reference-image batches."""
# ruff: noqa: I001

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from PIL import Image, UnidentifiedImageError


SUPPORTED_IMAGE_SUFFIXES = frozenset(
    {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff"}
)
QueueStatus = Literal["pending", "completed", "failed"]


@dataclass(slots=True)
class FolderQueueItem:
    """One validated image and its stable content identity within a source folder."""

    relative_path: str
    sha256: str
    size_bytes: int
    modified_ns: int
    width: int
    height: int
    format: str
    status: QueueStatus = "pending"
    error: str = ""
    candidates: list[dict[str, object]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def identity(self) -> str:
        return self.sha256


@dataclass(slots=True)
class FolderScanReport:
    """Results of scanning a folder without changing its contents."""

    root: str
    items: list[FolderQueueItem]
    skipped: list[dict[str, str]]

    @property
    def total_images(self) -> int:
        return len(self.items)


class FolderQueueError(ValueError):
    """Raised when a queue manifest is invalid or unsafe."""


def scan_image_folder(folder: str | Path, *, recursive: bool = True) -> FolderScanReport:
    """Find supported, readable images; originals are opened read-only and never copied."""
    root = Path(folder).expanduser().resolve()
    if not root.exists() or not root.is_dir():
        raise FolderQueueError(f"Image folder does not exist or is not a directory: {root}")

    paths = root.rglob("*") if recursive else root.iterdir()
    items: list[FolderQueueItem] = []
    skipped: list[dict[str, str]] = []
    for path in sorted(paths, key=lambda value: str(value).casefold()):
        if not path.is_file() or path.is_symlink():
            continue
        if path.suffix.casefold() not in SUPPORTED_IMAGE_SUFFIXES:
            continue
        try:
            stat = path.stat()
            digest = _sha256_file(path)
            with Image.open(path) as image:
                image.verify()
            with Image.open(path) as image:
                width, height = image.size
                image_format = image.format or path.suffix.lstrip(".").upper()
            if width <= 0 or height <= 0:
                raise FolderQueueError("Image has invalid dimensions.")
            items.append(
                FolderQueueItem(
                    relative_path=path.relative_to(root).as_posix(),
                    sha256=digest,
                    size_bytes=stat.st_size,
                    modified_ns=stat.st_mtime_ns,
                    width=width,
                    height=height,
                    format=image_format.upper(),
                )
            )
        except (OSError, UnidentifiedImageError, Image.DecompressionBombError, ValueError) as exc:
            skipped.append({"relative_path": path.relative_to(root).as_posix(), "reason": str(exc)})
    return FolderScanReport(root=str(root), items=items, skipped=skipped)


def save_folder_queue(report: FolderScanReport, manifest_path: str | Path) -> Path:
    """Atomically save queue state outside the source folder."""
    destination = Path(manifest_path).expanduser().resolve()
    source_root = Path(report.root).resolve()
    if destination == source_root or source_root in destination.parents:
        raise FolderQueueError("Queue manifests must be saved outside the original image folder.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 1,
        "source_root": str(source_root),
        "created_at": datetime.now(UTC).isoformat(),
        "items": [asdict(item) for item in report.items],
        "skipped": report.skipped,
    }
    temporary_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=destination.parent, delete=False
        ) as handle:
            temporary_name = handle.name
            json.dump(payload, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
        os.replace(temporary_name, destination)
    finally:
        if temporary_name and os.path.exists(temporary_name):
            os.unlink(temporary_name)
    return destination


def load_folder_queue(manifest_path: str | Path) -> FolderScanReport:
    """Load a saved queue and reject malformed paths or unsupported schema versions."""
    source = Path(manifest_path).expanduser().resolve()
    try:
        payload = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise FolderQueueError(f"Could not read queue manifest: {exc}") from exc
    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        raise FolderQueueError("Unsupported or invalid folder queue manifest.")
    source_root = payload.get("source_root")
    if not isinstance(source_root, str) or not source_root:
        raise FolderQueueError("Queue manifest does not contain a valid source folder.")
    root = Path(source_root).resolve()
    if not root.is_dir():
        raise FolderQueueError(f"Original image folder is no longer available: {root}")

    items: list[FolderQueueItem] = []
    for raw in payload.get("items", []):
        try:
            relative = Path(raw["relative_path"])
            if relative.is_absolute() or ".." in relative.parts:
                raise FolderQueueError("Queue contains an unsafe relative image path.")
            image_path = (root / relative).resolve()
            if not image_path.is_relative_to(root):
                raise FolderQueueError("Queue image path escapes the original folder.")
            item = FolderQueueItem(
                **{
                    **raw,
                    "candidates": raw.get("candidates", []),
                    "warnings": raw.get("warnings", []),
                }
            )
            if item.status not in {"pending", "completed", "failed"}:
                raise FolderQueueError("Queue contains an unknown item status.")
            if not image_path.is_file():
                item.status = "failed"
                item.error = "Original image is missing; rescan the source folder."
            elif _sha256_file(image_path) != item.sha256:
                item.status = "failed"
                item.error = "Original image changed since scanning; rescan before researching."
            items.append(item)
        except (KeyError, TypeError) as exc:
            raise FolderQueueError(f"Invalid queue item: {exc}") from exc
    skipped = payload.get("skipped", [])
    if not isinstance(skipped, list):
        raise FolderQueueError("Queue skipped-file list is invalid.")
    return FolderScanReport(root=str(root), items=items, skipped=skipped)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
