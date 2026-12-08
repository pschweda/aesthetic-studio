"""Provider-independent orchestration for media source discovery."""
# ruff: noqa: I001

from __future__ import annotations

from collections.abc import Callable, Sequence

from aesthetic_studio.source_finder.models import AssetCandidate, MediaType, ResolutionResult
from aesthetic_studio.source_finder.providers.base import PinMetadataProvider
from aesthetic_studio.source_finder.providers.serpapi import ReverseSearchError, SerpApiLensProvider
from aesthetic_studio.source_finder.quality import rank_candidates
from aesthetic_studio.source_finder.urls import (
    media_type_from_url,
    parse_pinterest_pin_id,
    pinterest_original_variant,
)


ProgressCallback = Callable[[int, int, ResolutionResult], None]


def resolve_source(
    value: str,
    *,
    pinterest_token: str | None = None,
    serpapi_key: str | None = None,
    pin_provider: PinMetadataProvider | None = None,
) -> ResolutionResult:
    """Resolve one user-supplied Pin or direct media URL.

    Pinterest is an optional metadata provider. Direct media and reverse-image
    discovery continue to work without Pinterest credentials. No Pinterest page
    scraping is performed.
    """
    pin_id = parse_pinterest_pin_id(value)
    result = ResolutionResult(input_url=value, pin_id=pin_id)
    if pin_id is None:
        direct_kind = media_type_from_url(value)
        if direct_kind != "unknown":
            result.media_type = MediaType(direct_kind)
            result.candidates.append(AssetCandidate(
                url=value,
                source="User-supplied direct media URL",
                media_type=MediaType(direct_kind),
            ))
            original = pinterest_original_variant(value)
            if original and original != value:
                result.candidates.append(AssetCandidate(
                    url=original,
                    source="Pinterest CDN original-size variant",
                    media_type=MediaType(direct_kind),
                    is_original=True,
                ))
            _add_reverse_matches(result, serpapi_key, value)
            result.candidates = rank_candidates(_deduplicate(result.candidates))
        else:
            result.errors.append("This is not a recognized Pinterest Pin URL or direct media URL.")
        return result

    if pin_provider is None and pinterest_token:
        # Import the vendor implementation only when the optional integration is used.
        from aesthetic_studio.source_finder.providers.pinterest import PinterestClient

        pin_provider = PinterestClient(pinterest_token)

    if pin_provider is None:
        result.warnings.append(
            "Pinterest Pin metadata requires an authorized Pinterest API connection. "
            "Pinterest page scraping is intentionally not used."
        )
        result.warnings.append(
            "You can still research local images or provide a direct public media URL."
        )
        return result

    try:
        pin = pin_provider.get_pin(pin_id)
    except Exception as exc:
        from aesthetic_studio.source_finder.providers.pinterest import PinterestApiError

        if isinstance(exc, PinterestApiError):
            result.errors.append(str(exc))
            return result
        raise

    result.title = str(pin.get("title") or "")
    result.description = str(pin.get("description") or "")
    source_url = pin.get("link")
    result.source_url = source_url if isinstance(source_url, str) else None

    # Import the vendor extractor only for the optional Pinterest integration.
    from aesthetic_studio.source_finder.providers.pinterest import PinterestClient

    result.candidates.extend(PinterestClient.candidates(pin))
    if result.candidates:
        result.media_type = result.candidates[0].media_type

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

    image_candidate = next(
        (
            item for item in result.candidates
            if item.media_type in {MediaType.IMAGE, MediaType.GIF}
        ),
        None,
    )
    if image_candidate:
        _add_reverse_matches(result, serpapi_key, image_candidate.url)
    elif serpapi_key:
        result.warnings.append(
            "Reverse visual search needs a still-image preview; "
            "no image preview was exposed by the Pin API."
        )
    else:
        result.warnings.append("Set SERPAPI_API_KEY to enable Google Lens source discovery.")

    result.candidates = rank_candidates(_deduplicate(result.candidates))
    if not result.candidates:
        result.warnings.append(
            "No downloadable media variants were exposed by the connected sources."
        )
    return result


def resolve_sources(
    values: Sequence[str],
    *,
    pinterest_token: str | None = None,
    serpapi_key: str | None = None,
    pin_provider: PinMetadataProvider | None = None,
    progress_callback: ProgressCallback | None = None,
) -> list[ResolutionResult]:
    """Resolve a batch sequentially, isolating failures to their individual inputs.

    The callback receives (completed_count, total_count, result) after each item.
    Sequential execution avoids unexpectedly parallel API requests and makes
    progress reporting and later resumable folder queues straightforward.
    """
    results: list[ResolutionResult] = []
    total = len(values)
    for index, value in enumerate(values, start=1):
        try:
            result = resolve_source(
                value,
                pinterest_token=pinterest_token,
                serpapi_key=serpapi_key,
                pin_provider=pin_provider,
            )
        except Exception as exc:
            result = ResolutionResult(
                input_url=value,
                pin_id=parse_pinterest_pin_id(value),
                errors=[f"Unexpected discovery error: {type(exc).__name__}: {exc}"],
            )
        results.append(result)
        if progress_callback is not None:
            progress_callback(index, total, result)
    return results


def resolve_pinterest_url(
    url: str,
    *,
    pinterest_token: str | None = None,
    serpapi_key: str | None = None,
) -> ResolutionResult:
    """Backward-compatible alias for the original public resolver."""
    return resolve_source(
        url,
        pinterest_token=pinterest_token,
        serpapi_key=serpapi_key,
    )


def _add_reverse_matches(
    result: ResolutionResult,
    serpapi_key: str | None,
    image_url: str,
) -> None:
    if not serpapi_key:
        if media_type_from_url(image_url) in {"image", "gif"}:
            result.warnings.append("Set SERPAPI_API_KEY to enable Google Lens source discovery.")
        return
    if media_type_from_url(image_url) not in {"image", "gif"}:
        return
    try:
        result.candidates.extend(SerpApiLensProvider(serpapi_key).search(image_url))
    except ReverseSearchError as exc:
        result.warnings.append(str(exc))


def _deduplicate(candidates: list[AssetCandidate]) -> list[AssetCandidate]:
    unique: dict[str, AssetCandidate] = {}
    for candidate in candidates:
        current = unique.get(candidate.url)
        if current is None or candidate.pixels > current.pixels:
            unique[candidate.url] = candidate
    return list(unique.values())
