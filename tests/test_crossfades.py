"""Tests for optional, duration-preserving visual crossfades."""

from __future__ import annotations

from pathlib import Path

import pytest

from aesthetic_studio.generation.profiles import GenerationProfile
from aesthetic_studio.generation.sequence import SequenceGenerationError, SequenceSettings
from aesthetic_studio.project.models import Timeline, TimelineItem, TimelineItemKind
from aesthetic_studio.rendering import FFmpegRenderError, build_ffmpeg_command


def make_timeline(
    tmp_path: Path,
    durations: tuple[float, ...] = (2.0, 3.0, 1.0),
    *,
    transition: float = 0.4,
) -> Timeline:
    items = []
    cursor = 0.0
    for index, duration in enumerate(durations):
        source = tmp_path / f"still-{index}.jpg"
        source.touch()
        items.append(
            TimelineItem(
                source_path=str(source),
                kind=TimelineItemKind.IMAGE,
                start_seconds=cursor,
                duration_seconds=duration,
            )
        )
        cursor += duration
    return Timeline(items=items, transition_duration_seconds=transition)


def test_crossfade_command_overlaps_each_boundary_without_shortening_project(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(
        "aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg"
    )
    timeline = make_timeline(tmp_path)

    command = build_ffmpeg_command(timeline, tmp_path / "render.mp4")

    assert "xfade=transition=fade:duration=0.4:offset=1.6[vx1]" in command.filter_complex
    assert "xfade=transition=fade:duration=0.4:offset=4.6[vx2]" in command.filter_complex
    assert "concat=n=" not in command.filter_complex
    assert command.duration_seconds == pytest.approx(6.0)
    assert "-t" in command.arguments
    assert "settb=AVTB" in command.filter_complex


def test_crossfade_duration_adapts_to_short_segments(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(
        "aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg"
    )
    timeline = make_timeline(tmp_path, (2.0, 0.4), transition=0.8)

    command = build_ffmpeg_command(timeline, tmp_path / "render.mp4")

    assert "xfade=transition=fade:duration=0.2:offset=1.8[vx1]" in command.filter_complex
    assert command.duration_seconds == pytest.approx(2.4)


def test_zero_crossfade_preserves_existing_hard_cut_graph(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(
        "aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg"
    )
    timeline = make_timeline(tmp_path, transition=0.0)

    command = build_ffmpeg_command(timeline, tmp_path / "render.mp4")

    assert "concat=n=3:v=1:a=0[vout]" in command.filter_complex
    assert "xfade=" not in command.filter_complex
    assert command.duration_seconds == pytest.approx(6.0)


def test_crossfade_setting_round_trips_in_timeline_and_defaults_for_old_projects(
    tmp_path: Path,
) -> None:
    timeline = make_timeline(tmp_path, (2.0, 2.0), transition=0.35)

    restored = Timeline.from_dict(timeline.to_dict())
    assert restored.transition_duration_seconds == pytest.approx(0.35)

    legacy_payload = timeline.to_dict()
    legacy_payload["settings"].pop("transition_duration_seconds")
    legacy_restored = Timeline.from_dict(legacy_payload)
    assert legacy_restored.transition_duration_seconds == 0.0


def test_crossfade_setting_is_preserved_in_generation_profiles() -> None:
    profile = GenerationProfile(
        name="Soft transitions",
        settings=SequenceSettings(transition_duration_seconds=0.35),
    )

    restored = GenerationProfile.from_dict(profile.to_dict())

    assert restored.settings.transition_duration_seconds == pytest.approx(0.35)


def test_sequence_settings_reject_negative_crossfade_duration() -> None:
    with pytest.raises(SequenceGenerationError, match="non-negative"):
        SequenceSettings(transition_duration_seconds=-0.1)


def test_renderer_rejects_negative_project_crossfade_duration(
    tmp_path: Path,
) -> None:
    timeline = make_timeline(tmp_path, transition=0.0)
    timeline.transition_duration_seconds = -0.1

    with pytest.raises(FFmpegRenderError):
        build_ffmpeg_command(timeline, tmp_path / "render.mp4", ffmpeg_path="ffmpeg")
