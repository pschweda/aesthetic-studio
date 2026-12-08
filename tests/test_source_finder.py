from __future__ import annotations

from aesthetic_studio.source_finder.models import AssetCandidate, MediaType
from aesthetic_studio.source_finder.quality import rank_candidates
from aesthetic_studio.source_finder.service import resolve_pinterest_url
from aesthetic_studio.source_finder.urls import (
    SourceUrlError,
    assert_public_url,
    media_type_from_url,
    parse_pinterest_pin_id,
    pinterest_original_variant,
)


def test_parse_canonical_pinterest_pin_url() -> None:
    assert parse_pinterest_pin_id("https://www.pinterest.com/pin/123456789/") == "123456789"
    assert parse_pinterest_pin_id("https://example.com/pin/123456789/") is None


def test_original_variant_preserves_image_path() -> None:
    source = "https://i.pinimg.com/736x/aa/bb/cc/image.jpg"
    assert pinterest_original_variant(source) == "https://i.pinimg.com/originals/aa/bb/cc/image.jpg"


def test_original_variant_rejects_non_pinterest_hosts() -> None:
    assert pinterest_original_variant("https://example.com/736x/image.jpg") is None


def test_media_type_recognizes_gif_and_video() -> None:
    assert media_type_from_url("https://cdn.example/a.gif") == "gif"
    assert media_type_from_url("https://cdn.example/a.mp4") == "video"


def test_quality_ranking_prefers_higher_resolution() -> None:
    small = AssetCandidate(
        url="https://cdn.example/s.jpg", width=640, height=480, media_type=MediaType.IMAGE
    )
    large = AssetCandidate(
        url="https://cdn.example/l.jpg", width=3840, height=2160, media_type=MediaType.IMAGE
    )
    assert rank_candidates([small, large])[0] is large


def test_pin_without_api_token_is_actionable_and_does_not_scrape() -> None:
    result = resolve_pinterest_url("https://www.pinterest.com/pin/123456789/")
    assert result.pin_id == "123456789"
    assert not result.candidates
    assert any("API access token" in warning for warning in result.warnings)


def test_direct_media_url_is_accepted_without_pinterest_api() -> None:
    result = resolve_pinterest_url("https://i.pinimg.com/736x/aa/bb/cc/image.gif")
    assert result.media_type is MediaType.GIF
    assert result.candidates[0].url.endswith("image.gif")
    assert any("originals" in candidate.url for candidate in result.candidates)


def test_private_network_urls_are_rejected() -> None:
    try:
        assert_public_url("http://127.0.0.1/private")
    except SourceUrlError:
        pass
    else:
        raise AssertionError("Private destinations must be rejected")
