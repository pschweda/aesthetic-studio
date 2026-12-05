"""Tests for music metadata and soundtrack timeline integration."""

from __future__ import annotations

from pathlib import Path

import pytest

from aesthetic_studio.audio import (
    MusicIntegrationError,
    create_soundtrack_track,
    load_music_asset,
)
from aesthetic_studio.media.models import MediaAsset, MediaKind


def make_audio_asset(path: Path, duration: float | None = 180.0) -> MediaAsset:
    path.touch()
    return MediaAsset(
        asset_id="music-asset",
        path=str(path.resolve()),
        kind=MediaKind.AUDIO,
        file_size_bytes=1000,
        duration_seconds=duration,
        audio_codec="mp3",
        audio_sample_rate=44100,
        audio_channels=2,
        has_audio=True,
    )


def test_load_music_asset_probes_audio_file(tmp_path: Path, monkeypatch) -> None:
    asset = make_audio_asset(tmp_path / "track.mp3")
    monkeypatch.setattr("aesthetic_studio.audio.music.probe_media", lambda path: asset)

    loaded = load_music_asset(asset.path)

    assert loaded is asset
    assert loaded.kind is MediaKind.AUDIO
    assert loaded.duration_seconds == 180.0


def test_load_music_asset_rejects_non_audio_file(tmp_path: Path, monkeypatch) -> None:
    image = MediaAsset(
        asset_id="image",
        path=str(tmp_path / "cover.png"),
        kind=MediaKind.IMAGE,
        file_size_bytes=100,
    )
    monkeypatch.setattr("aesthetic_studio.audio.music.probe_media", lambda path: image)

    with pytest.raises(MusicIntegrationError, match="must be an audio file"):
        load_music_asset(image.path)


def test_load_music_asset_wraps_probe_errors(monkeypatch) -> None:
    from aesthetic_studio.media.probe import MediaProbeError

    def fail(path):
        raise MediaProbeError("FFprobe unavailable")

    monkeypatch.setattr("aesthetic_studio.audio.music.probe_media", fail)

    with pytest.raises(MusicIntegrationError, match="FFprobe unavailable"):
        load_music_asset("track.mp3")


def test_soundtrack_defaults_to_full_source_duration(tmp_path: Path) -> None:
    asset = make_audio_asset(tmp_path / "track.mp3")

    track = create_soundtrack_track(asset)

    assert track.source_path == asset.path
    assert track.start_seconds == 0
    assert track.source_in_seconds == 0
    assert track.duration_seconds == 180
    assert track.volume == 1
    assert track.fade_in_seconds == 0
    assert track.fade_out_seconds == 0


def test_soundtrack_can_be_trimmed_with_volume_and_fades(tmp_path: Path) -> None:
    asset = make_audio_asset(tmp_path / "track.mp3")

    track = create_soundtrack_track(
        asset,
        duration_seconds=90,
        volume=0.75,
        fade_in_seconds=2,
        fade_out_seconds=3,
    )

    assert track.duration_seconds == 90
    assert track.volume == 0.75
    assert track.fade_in_seconds == 2
    assert track.fade_out_seconds == 3


def test_soundtrack_creation_is_deterministic(tmp_path: Path) -> None:
    asset = make_audio_asset(tmp_path / "track.mp3")

    first = create_soundtrack_track(asset, duration_seconds=90)
    second = create_soundtrack_track(asset, duration_seconds=90)

    assert first == second


def test_soundtrack_rejects_duration_longer_than_source(tmp_path: Path) -> None:
    asset = make_audio_asset(tmp_path / "track.mp3")

    with pytest.raises(MusicIntegrationError, match="exceeds the soundtrack duration"):
        create_soundtrack_track(asset, duration_seconds=181)


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"duration_seconds": 0}, "duration must be finite"),
        ({"volume": -0.1}, "volume must be between"),
        ({"volume": 1.1}, "volume must be between"),
        ({"fade_in_seconds": -1}, "cannot be negative"),
        ({"fade_out_seconds": 181}, "fades cannot exceed"),
        ({"fade_in_seconds": 100, "fade_out_seconds": 100}, "fades cannot exceed"),
    ],
)
def test_soundtrack_rejects_invalid_settings(
    tmp_path: Path, kwargs: dict, message: str
) -> None:
    asset = make_audio_asset(tmp_path / "track.mp3")

    with pytest.raises(MusicIntegrationError, match=message):
        create_soundtrack_track(asset, **kwargs)


def test_soundtrack_rejects_missing_duration_metadata(tmp_path: Path) -> None:
    asset = make_audio_asset(tmp_path / "track.mp3", duration=None)

    with pytest.raises(MusicIntegrationError, match="finite positive duration"):
        create_soundtrack_track(asset)
