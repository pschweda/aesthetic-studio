"""Directory scanning and batch media ingestion."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from aesthetic_studio.media.models import MediaAsset
from aesthetic_studio.media.probe import MediaProbeError, probe_media


@dataclass(slots=True)
class ScanError:
    """A file-level or scan-level problem that should not stop other imports."""

    path: str
    message: str


@dataclass(slots=True)
class ScanResult:
    """Assets successfully imported during one scan, plus any failures."""

    assets: list[MediaAsset] = field(default_factory=list)
    errors: list[ScanError] = field(default_factory=list)

    @property
    def scanned_count(self) -> int:
        """Return the number of files that produced an asset record."""
        return len(self.assets)


def scan_media(
    source: str | Path,
    *,
    recursive: bool = True,
    ffprobe_path: str | None = None,
) -> ScanResult:
    """Scan a file or directory and return records for supported media.

    Unsupported files are ignored. A supported but unreadable file is recorded
    as an error while scanning continues with the remaining files.
    """
    root = Path(source).expanduser()
    result = ScanResult()

    if not root.exists():
        result.errors.append(ScanError(str(root), "Path does not exist."))
        return result

    if root.is_file():
        candidates = [root]
    elif root.is_dir():
        candidates = root.rglob("*") if recursive else root.iterdir()
    else:
        result.errors.append(ScanError(str(root), "Path is neither a file nor a directory."))
        return result

    for candidate in sorted(candidates, key=lambda item: str(item).casefold()):
        if not candidate.is_file():
            continue
        try:
            asset = probe_media(candidate, ffprobe_path=ffprobe_path)
        except MediaProbeError as exc:
            # Unsupported extensions are expected in mixed folders and are not failures.
            if str(exc).startswith("Unsupported media format:"):
                continue
            result.errors.append(ScanError(str(candidate), str(exc)))
        except OSError as exc:
            result.errors.append(ScanError(str(candidate), str(exc)))
        else:
            result.assets.append(asset)

    return result
