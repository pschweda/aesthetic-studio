"""Optional Google Lens source discovery through SerpApi."""

from __future__ import annotations

import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from aesthetic_studio.source_finder.models import AssetCandidate, MediaType
from aesthetic_studio.source_finder.urls import media_type_from_url


class ReverseSearchError(RuntimeError):
    """Raised when the configured reverse-image provider fails."""


class SerpApiLensProvider:
    """Search visual matches for a public image URL using a SerpApi account."""

    def __init__(self, api_key: str, *, timeout: float = 35.0) -> None:
        self.api_key = api_key.strip()
        self.timeout = timeout

    def search(self, image_url: str) -> list[AssetCandidate]:
        query = urlencode({
            "engine": "google_lens",
            "url": image_url,
            "type": "visual_matches",
            "api_key": self.api_key,
        })
        request = Request(
            f"https://serpapi.com/search.json?{query}",
            headers={"Accept": "application/json"},
        )
        try:
            with urlopen(request, timeout=self.timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:500]
            raise ReverseSearchError(f"SerpApi returned HTTP {exc.code}: {detail}") from exc
        except (URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise ReverseSearchError(f"Google Lens search failed: {exc}") from exc
        if payload.get("error"):
            raise ReverseSearchError(str(payload["error"]))

        candidates: list[AssetCandidate] = []
        for item in payload.get("visual_matches", []):
            if not isinstance(item, dict):
                continue
            image_url = item.get("original") or item.get("thumbnail")
            page_url = item.get("link")
            if not isinstance(image_url, str) or not image_url.startswith("https://"):
                continue
            width = item.get("image_width") or item.get("original_width")
            height = item.get("image_height") or item.get("original_height")
            kind = media_type_from_url(image_url)
            candidates.append(AssetCandidate(
                url=image_url,
                page_url=page_url if isinstance(page_url, str) else None,
                title=str(item.get("title") or ""),
                source=str(item.get("source") or "Google Lens match"),
                media_type=(
                    MediaType(kind)
                    if kind in MediaType._value2member_map_
                    else MediaType.UNKNOWN
                ),
                width=width if isinstance(width, int) else None,
                height=height if isinstance(height, int) else None,
            ))
        return candidates
