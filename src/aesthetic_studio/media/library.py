"""JSON-backed persistence for the local media library."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from aesthetic_studio.media.models import MediaAsset

LIBRARY_SCHEMA_VERSION = 1


class MediaLibraryError(RuntimeError):
    """Raised when a media library cannot be loaded or saved."""


@dataclass(slots=True)
class MediaLibrary:
    """A lightweight local index of imported media assets."""

    assets: dict[str, MediaAsset] = field(default_factory=dict)

    def add_assets(self, assets: list[MediaAsset]) -> int:
        """Insert or update assets by stable ID; return the number of new records."""
        added = 0
        for asset in assets:
            existing = self.assets.get(asset.asset_id)
            if existing is None:
                added += 1
            else:
                asset = replace(
                    asset,
                    tags=list(dict.fromkeys([*existing.tags, *asset.tags])),
                    enabled=existing.enabled,
                )
            self.assets[asset.asset_id] = asset
        return added

    def remove_asset(self, asset_id: str) -> bool:
        """Remove an asset record and report whether it existed."""
        return self.assets.pop(asset_id, None) is not None

    def to_dict(self) -> dict[str, Any]:
        """Return the versioned JSON representation."""
        return {
            "schema_version": LIBRARY_SCHEMA_VERSION,
            "assets": [
                asset.to_dict()
                for asset in sorted(self.assets.values(), key=lambda item: item.path.casefold())
            ],
        }

    def save(self, path: str | Path) -> None:
        """Atomically save the library to a JSON file."""
        destination = Path(path).expanduser().resolve()
        temporary_path: str | None = None
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="\n",
                dir=destination.parent,
                prefix=f".{destination.name}.",
                suffix=".tmp",
                delete=False,
            ) as temporary_file:
                temporary_path = temporary_file.name
                json.dump(self.to_dict(), temporary_file, indent=2, ensure_ascii=False)
                temporary_file.write("\n")
                temporary_file.flush()
                os.fsync(temporary_file.fileno())
            os.replace(temporary_path, destination)
        except (OSError, TypeError, ValueError) as exc:
            if temporary_path is not None:
                try:
                    Path(temporary_path).unlink(missing_ok=True)
                except OSError:
                    pass
            raise MediaLibraryError(f"Could not save media library to {destination}: {exc}") from exc

    @classmethod
    def load(cls, path: str | Path) -> MediaLibrary:
        """Load a versioned media library, or return an empty library if absent."""
        source = Path(path).expanduser()
        if not source.exists():
            return cls()
        try:
            payload = json.loads(source.read_text(encoding="utf-8"))
            if not isinstance(payload, dict):
                raise MediaLibraryError("Media library root must be a JSON object.")
            version = payload.get("schema_version")
            if (
                not isinstance(version, int)
                or isinstance(version, bool)
                or version != LIBRARY_SCHEMA_VERSION
            ):
                raise MediaLibraryError(
                    f"Unsupported media library schema version: {version!r}."
                )
            records = payload.get("assets")
            if not isinstance(records, list):
                raise MediaLibraryError("Media library field 'assets' must be a list.")
            assets = [MediaAsset.from_dict(record) for record in records]
            return cls({asset.asset_id: asset for asset in assets})
        except MediaLibraryError:
            raise
        except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            raise MediaLibraryError(f"Could not load media library from {source}: {exc}") from exc
