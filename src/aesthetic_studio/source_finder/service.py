"""Orchestration for resolving Pinterest Pins to higher-quality media sources."""

from __future__ import annotations

from aesthetic_studio.source_finder.models import AssetCandidate, MediaType, ResolutionResult
from aesthetic_studio.source_finder.providers.pinterest import PinterestApiError, PinterestClient
from aesthetic_studio.source_finder.providers.serpapi import ReverseSearchError, SerpApiLensProvider
from aesthetic_studio.source_finder.quality import rank_candidates
from aesthetic_studio.source_finder.urls import (
    media_type_from_url,
    parse_pinterest_pin_id,
    pinterest_original_variant,
)


def resolve_pinterest_url(
    url: str,
    *,
    pinterest_token: str | None = None,
    serpapi_key: str | None = None,
) -> ResolutionResult:
    """Resolve one Pin using permitted API access and optional reverse-image search.

    Pinterest pages are never scraped. A Pinterest API token is needed to retrieve
    Pin metadata; without one, the result explains how to provide an authorized
    API connection or a direct media URL.
    """
    pin_id = parse_pinterest_pin_id(url)
    result = ResolutionResult(input_url=url, pin_id=pin_id)
    if pin_id is None:
        direct_kind = media_type_from_url(url)
        if direct_kind != "unknown":
            result.media_type = MediaType(direct_kind)
            result.candidates.append(AssetCandidate(
                url=url, source="User-supplied direct media URL", media_type=MediaType(direct_kind)
            ))
            original = pinterest_original_variant(url)
            if original and original != url:
                result.candidates.append(AssetCandidate(
                    url=original,
                    source="Pinterest CDN original-size variant",
                    media_type=MediaType(direct_kind),
                    is_original=True,
                ))
            if serpapi_key and direct_kind in {"image", "gif"}:
                try:
                    result.candidates.extend(SerpApiLensProvider(serpapi_key).search(url))
                except ReverseSearchError as exc:
                    result.warnings.append(str(exc))
            elif not serpapi_key and direct_kind in {"image", "gif"}:
                result.warnings.append(
                    "Set SERPAPI_API_KEY to enable Google Lens source discovery."
                )
            result.candidates = rank_candidates(_deduplicate(result.candidates))
        else:
            result.errors.append("This is not a recognized Pinterest Pin URL or direct media URL.")
        return result

    if not pinterest_token:
        result.warnings.append(
            "Pinterest Pin metadata requires an authorized Pinterest API access token. "
            "Pinterest page scraping is intentionally not used."
        )
        result.warnings.append(
            "You can still paste a direct i.pinimg.com media URL to test original-size retrieval."
        )
        return result

    try:
        pin = PinterestClient(pinterest_token).get_pin(pin_id)
    except PinterestApiError as exc:
        result.errors.append(str(exc))
        return result

    result.title = str(pin.get("title") or "")
    result.description = str(pin.get("description") or "")
    source_url = pin.get("link")
    result.source_url = source_url if isinstance(source_url, str) else None
    result.candidates.extend(PinterestClient.candidates(pin))
    if result.candidates:
        result.media_type = result.candidates[0].media_type

    # Try the original CDN variant for each documented Pinterest image URL.
    for candidate in list(result.candidates):
        original = pinterest_original_variant(candidate.url)
        if original and original != candidate.url:
            result.candidates.append(AssetCandidate(
                url=original,
                page_url=candidate.page_url,
                title=candidate.title,
                source="Pinterest CDN original-size variant",
                media_type=candidate.media_type,
                is_original=True,
                notes=["Original-size path was tested; availability is verified at download time."],
            ))

    if serpapi_key and result.candidates:
        # Lens is an image-search provider. For video Pins, the API's preview image
        # is searched when one is present; it does not prove a video match.
        image_candidate = next(
            (
                item
                for item in result.candidates
                if item.media_type in {MediaType.IMAGE, MediaType.GIF}
            ),
            None,
        )
        if image_candidate:
            try:
                matches = SerpApiLensProvider(serpapi_key).search(image_candidate.url)
                result.candidates.extend(matches)
            except ReverseSearchError as exc:
                result.warnings.append(str(exc))
        else:
            result.warnings.append(
                "Reverse visual search needs a still-image preview; "
                "no image preview was exposed by the Pin API."
            )
    elif not serpapi_key:
        result.warnings.append("Set SERPAPI_API_KEY to enable Google Lens source discovery.")

    result.candidates = rank_candidates(_deduplicate(result.candidates))
    if not result.candidates:
        result.warnings.append(
            "No downloadable media variants were exposed by the connected sources."
        )
    return result


def _deduplicate(candidates: list[AssetCandidate]) -> list[AssetCandidate]:
    unique: dict[str, AssetCandidate] = {}
    for candidate in candidates:
        current = unique.get(candidate.url)
        if current is None or candidate.pixels > current.pixels:
            unique[candidate.url] = candidate
    return list(unique.values())
