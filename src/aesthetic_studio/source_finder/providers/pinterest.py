"""Official Pinterest API client. No Pinterest page scraping is performed."""

from __future__ import annotations

import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from aesthetic_studio.source_finder.models import AssetCandidate, MediaType
from aesthetic_studio.source_finder.urls import media_type_from_url


class PinterestApiError(RuntimeError):
    """Raised when the official Pinterest API cannot return a Pin."""


class PinterestClient:
    def __init__(self, access_token: str, *, timeout: float = 20.0) -> None:
        self.access_token = access_token.strip()
        self.timeout = timeout

    def get_pin(self, pin_id: str) -> dict:
        request = Request(
            f"https://api.pinterest.com/v5/pins/{pin_id}",
            headers={"Authorization": f"Bearer {self.access_token}", "Accept": "application/json"},
        )
        try:
            with urlopen(request, timeout=self.timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:500]
            raise PinterestApiError(f"Pinterest API returned HTTP {exc.code}: {detail}") from exc
        except (URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise PinterestApiError(f"Could not retrieve Pin metadata: {exc}") from exc
        if not isinstance(payload, dict):
            raise PinterestApiError("Pinterest API returned an unexpected response.")
        return payload

    @staticmethod
    def candidates(pin: dict) -> list[AssetCandidate]:
        """Extract documented media URL variants from a Pin API response."""
        found: dict[str, AssetCandidate] = {}

        def visit(value: object, context: str = "") -> None:
            if isinstance(value, dict):
                url = value.get("url")
                if isinstance(url, str) and url.startswith("https://"):
                    kind = media_type_from_url(url)
                    width = value.get("width")
                    height = value.get("height")
                    if kind != "unknown" or (isinstance(width, int) and isinstance(height, int)):
                        media_type = (
                            MediaType(kind)
                            if kind in MediaType._value2member_map_
                            else MediaType.UNKNOWN
                        )
                        candidate = AssetCandidate(
                            url=url,
                            title=str(pin.get("title") or ""),
                            source="Pinterest API",
                            media_type=media_type,
                            width=width if isinstance(width, int) else None,
                            height=height if isinstance(height, int) else None,
                            is_original="original" in context.lower(),
                        )
                        found[url] = candidate
                for key, child in value.items():
                    visit(child, f"{context}.{key}")
            elif isinstance(value, list):
                for child in value:
                    visit(child, context)

        visit(pin.get("media", {}), "media")
        return list(found.values())
