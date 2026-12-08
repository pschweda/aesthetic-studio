"""Protocols shared by source discovery providers.

Provider contracts deliberately describe capabilities rather than vendor details.
This keeps the orchestration layer usable when optional integrations are absent.
"""

from __future__ import annotations

from typing import Protocol


class PinMetadataProvider(Protocol):
    """Capability for retrieving Pin metadata through an authorized API client."""

    def get_pin(self, pin_id: str) -> dict:
        """Return the API payload for one Pin."""
        ...


class LocalImageSearchProvider(Protocol):
    """Capability for reverse-searching a local image without publishing it."""

    def search(self, image_path: str) -> dict:
        """Return JSON-serializable candidates and provenance for one local image."""
        ...
