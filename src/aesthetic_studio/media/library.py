"""JSON-backed persistence for the local media library."""

from __future__ import annotations

import json
import os
import tempfile
import uuid
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from aesthetic_studio.media.models import MediaAsset

LIBRARY_SCHEMA_VERSION = 3
DEFAULT_MEDIA_LIBRARY_PATH = Path(".local/media-library.json")
MEDIA_LIBRARY_DIRECTORY = Path(".local/libraries")
MEDIA_LIBRARY_SETTINGS_PATH = Path(".local/media-library-settings.json")


def get_default_media_library_path() -> Path:
    """Return the persisted default library, falling back to the legacy path."""
    try:
        payload = json.loads(MEDIA_LIBRARY_SETTINGS_PATH.read_text(encoding="utf-8"))
        configured = (
            payload.get("default_library_path")
            if isinstance(payload, dict) else None
        )
        if isinstance(configured, str) and configured.strip():
            path = Path(configured).expanduser()
            if path.is_file():
                return path
    except (OSError, UnicodeError, json.JSONDecodeError):
        pass
    return DEFAULT_MEDIA_LIBRARY_PATH


def set_default_media_library_path(path: str | Path) -> None:
    """Persist the selected library path in a small app-settings JSON file."""
    destination = Path(path).expanduser().resolve()
    if not destination.is_file():
        raise MediaLibraryError(f"Media library does not exist: {destination}")
    MediaLibrary.load(destination)  # Reject corrupt or incompatible libraries.
    settings_path = MEDIA_LIBRARY_SETTINGS_PATH
    temporary_path: str | None = None
    try:
        settings_path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n",
            dir=settings_path.parent, prefix=f".{settings_path.name}.",
            suffix=".tmp", delete=False,
        ) as temporary_file:
            temporary_path = temporary_file.name
            json.dump(
                {"schema_version": 1, "default_library_path": str(destination)},
                temporary_file, indent=2,
            )
            temporary_file.write("\n")
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
        os.replace(temporary_path, settings_path)
    except (OSError, TypeError, ValueError) as exc:
        if temporary_path is not None:
            try:
                Path(temporary_path).unlink(missing_ok=True)
            except OSError:
                pass
        raise MediaLibraryError(f"Could not save default media library setting: {exc}") from exc


class MediaLibraryError(RuntimeError):
    """Raised when a media library cannot be loaded or saved."""


@dataclass(slots=True)
class MediaCollection:
    """A named, reusable grouping of media-library assets."""

    collection_id: str
    name: str
    asset_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-compatible representation."""
        return {
            "collection_id": self.collection_id,
            "name": self.name,
            "asset_ids": list(self.asset_ids),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> MediaCollection:
        """Restore a collection from its JSON-compatible representation."""
        collection_id = data.get("collection_id")
        name = data.get("name")
        asset_ids = data.get("asset_ids", [])
        if not isinstance(collection_id, str) or not collection_id.strip():
            raise MediaLibraryError("Collection field 'collection_id' must be a non-empty string.")
        if not isinstance(name, str) or not name.strip():
            raise MediaLibraryError("Collection field 'name' must be a non-empty string.")
        if not isinstance(asset_ids, list) or not all(
            isinstance(asset_id, str) and asset_id for asset_id in asset_ids
        ):
            raise MediaLibraryError("Collection field 'asset_ids' must be a list of asset IDs.")
        return cls(
            collection_id=collection_id,
            name=name.strip(),
            asset_ids=list(dict.fromkeys(asset_ids)),
        )


@dataclass(slots=True)
class MediaLibrary:
    """A lightweight local index of imported media assets and named collections."""

    assets: dict[str, MediaAsset] = field(default_factory=dict)
    collections: dict[str, MediaCollection] = field(default_factory=dict)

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
                    selection_weight=existing.selection_weight,
                    category=existing.category,
                )
            self.assets[asset.asset_id] = asset
        return added

    def add_new_assets(self, assets: list[MediaAsset]) -> int:
        """Append unseen assets without modifying any existing library record."""
        added = 0
        for asset in assets:
            if asset.asset_id in self.assets:
                continue
            self.assets[asset.asset_id] = asset
            added += 1
        return added

    def remove_asset(self, asset_id: str) -> bool:
        """Remove an asset and its references from every collection."""
        removed = self.assets.pop(asset_id, None) is not None
        if removed:
            for collection in self.collections.values():
                collection.asset_ids = [
                    item_id for item_id in collection.asset_ids if item_id != asset_id
                ]
        return removed

    def create_collection(
        self, name: str, *, collection_id: str | None = None
    ) -> MediaCollection:
        """Create a uniquely named collection and return it."""
        normalized_name = name.strip() if isinstance(name, str) else ""
        if not normalized_name:
            raise MediaLibraryError("Collection name must not be empty.")
        if any(
            collection.name.casefold() == normalized_name.casefold()
            for collection in self.collections.values()
        ):
            raise MediaLibraryError(f"A collection named '{normalized_name}' already exists.")
        identifier = collection_id or str(uuid.uuid4())
        if not identifier.strip() or identifier in self.collections:
            raise MediaLibraryError("Collection ID must be non-empty and unique.")
        collection = MediaCollection(identifier, normalized_name)
        self.collections[identifier] = collection
        return collection

    def rename_collection(self, collection_id: str, name: str) -> MediaCollection:
        """Rename a collection without changing its identity or membership."""
        collection = self._get_collection(collection_id)
        normalized_name = name.strip() if isinstance(name, str) else ""
        if not normalized_name:
            raise MediaLibraryError("Collection name must not be empty.")
        if any(
            other.collection_id != collection_id
            and other.name.casefold() == normalized_name.casefold()
            for other in self.collections.values()
        ):
            raise MediaLibraryError(f"A collection named '{normalized_name}' already exists.")
        collection.name = normalized_name
        return collection

    def delete_collection(self, collection_id: str) -> bool:
        """Delete a collection without deleting any of its media assets."""
        return self.collections.pop(collection_id, None) is not None

    def add_assets_to_collection(
        self, collection_id: str, asset_ids: list[str]
    ) -> int:
        """Add existing assets to a collection; return the number newly added."""
        collection = self._get_collection(collection_id)
        missing = [asset_id for asset_id in asset_ids if asset_id not in self.assets]
        if missing:
            raise MediaLibraryError(
                f"Cannot add unknown media asset(s) to collection: {', '.join(missing)}"
            )
        existing = set(collection.asset_ids)
        added = 0
        for asset_id in asset_ids:
            if asset_id not in existing:
                collection.asset_ids.append(asset_id)
                existing.add(asset_id)
                added += 1
        return added

    def remove_assets_from_collection(
        self, collection_id: str, asset_ids: list[str]
    ) -> int:
        """Remove asset references from a collection; keep the assets in the library."""
        collection = self._get_collection(collection_id)
        requested = set(asset_ids)
        retained = [asset_id for asset_id in collection.asset_ids if asset_id not in requested]
        removed = len(collection.asset_ids) - len(retained)
        collection.asset_ids = retained
        return removed

    def _get_collection(self, collection_id: str) -> MediaCollection:
        try:
            return self.collections[collection_id]
        except KeyError as exc:
            raise MediaLibraryError(f"Unknown media collection: {collection_id}") from exc

    def to_dict(self) -> dict[str, Any]:
        """Return the versioned JSON representation."""
        return {
            "schema_version": LIBRARY_SCHEMA_VERSION,
            "assets": [
                asset.to_dict()
                for asset in sorted(self.assets.values(), key=lambda item: item.path.casefold())
            ],
            "collections": [
                collection.to_dict()
                for collection in sorted(
                    self.collections.values(), key=lambda item: item.name.casefold()
                )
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
            raise MediaLibraryError(
                f"Could not save media library to {destination}: {exc}"
            ) from exc

    @classmethod
    def load(cls, path: str | Path) -> MediaLibrary:
        """Load a library, migrating schema version 1 by adding an empty collections list."""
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
                or version not in (1, 2, LIBRARY_SCHEMA_VERSION)
            ):
                raise MediaLibraryError(
                    f"Unsupported media library schema version: {version!r}."
                )
            records = payload.get("assets")
            if not isinstance(records, list):
                raise MediaLibraryError("Media library field 'assets' must be a list.")
            assets = [MediaAsset.from_dict(record) for record in records]
            if version == 1:
                collection_records = []
            else:
                collection_records = payload.get("collections")
                if not isinstance(collection_records, list):
                    raise MediaLibraryError("Media library field 'collections' must be a list.")
            collections = [
                MediaCollection.from_dict(record) for record in collection_records
            ]
            if len({item.collection_id for item in collections}) != len(collections):
                raise MediaLibraryError("Media library contains duplicate collection IDs.")
            names = [item.name.casefold() for item in collections]
            if len(set(names)) != len(names):
                raise MediaLibraryError("Media library contains duplicate collection names.")
            asset_map = {asset.asset_id: asset for asset in assets}
            for collection in collections:
                collection.asset_ids = [
                    asset_id for asset_id in collection.asset_ids if asset_id in asset_map
                ]
            return cls(
                assets=asset_map,
                collections={item.collection_id: item for item in collections},
            )
        except MediaLibraryError:
            raise
        except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            raise MediaLibraryError(f"Could not load media library from {source}: {exc}") from exc

