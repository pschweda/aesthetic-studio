"""Shared collection and tag filtering for sequence-generation sources."""

from __future__ import annotations

from aesthetic_studio.media.library import MediaLibrary
from aesthetic_studio.media.models import MediaAsset


def filter_source_assets(
    library: MediaLibrary,
    *,
    collection: str | None = None,
    collections: tuple[str, ...] | list[str] = (),
    collection_mode: str = "any",
    tags: tuple[str, ...] | list[str] = (),
    tag_mode: str = "all",
) -> list[MediaAsset]:
    """Return library assets matching collection and optional tag expressions.

    Collection names and IDs are accepted case-insensitively. Multiple collections
    use any/all membership matching; selected tags use AND by default or OR when
    requested. The input library and its assets are never modified.
    """
    if tag_mode not in {"all", "any"}:
        raise ValueError("tag_mode must be 'all' or 'any'.")
    if collection_mode not in {"all", "any"}:
        raise ValueError("collection_mode must be 'all' or 'any'.")

    selected_collections = [
        value.strip().casefold()
        for value in (collection, *collections)
        if isinstance(value, str) and value.strip().casefold() != "all"
    ]
    collection_asset_sets: list[set[str]] = []
    for selected_collection in dict.fromkeys(selected_collections):
        match = next(
            (
                item
                for item in library.collections.values()
                if item.collection_id.casefold() == selected_collection
                or item.name.casefold() == selected_collection
            ),
            None,
        )
        collection_asset_sets.append(
            set(match.asset_ids) if match is not None else set()
        )

    selected_tags = {tag.strip().casefold() for tag in tags if tag.strip()}
    selected_assets: list[MediaAsset] = []
    for asset in library.assets.values():
        if collection_asset_sets:
            memberships = [asset.asset_id in asset_ids for asset_ids in collection_asset_sets]
            matches_collections = (
                all(memberships) if collection_mode == "all" else any(memberships)
            )
            if not matches_collections:
                continue
        if selected_tags:
            asset_tags = {tag.strip().casefold() for tag in asset.tags if tag.strip()}
            matches = (
                selected_tags.issubset(asset_tags)
                if tag_mode == "all"
                else bool(selected_tags.intersection(asset_tags))
            )
            if not matches:
                continue
        selected_assets.append(asset)
    return selected_assets
