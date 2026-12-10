"""Persistence and render-order tests for project visual-effect layers."""

from __future__ import annotations

from pathlib import Path

import pytest

from aesthetic_studio.project.models import (
    TextOverlay,
    Timeline,
    TimelineItem,
    TimelineItemKind,
    TimelineValidationError,
    VisualEffectLayer,
)
from aesthetic_studio.rendering import build_ffmpeg_command


def _timeline(tmp_path: Path, **settings) -> Timeline:
    source = tmp_path / "still.jpg"
    source.touch()
    item = TimelineItem(
        source_path=str(source),
        kind=TimelineItemKind.IMAGE,
        start_seconds=0,
        duration_seconds=2,
    )
    return Timeline(items=[item], **settings)


def test_effect_layers_round_trip_with_order_scope_and_seed(tmp_path: Path) -> None:
    timeline = _timeline(
        tmp_path,
        visual_effect_layers=[
            VisualEffectLayer("grain", "footage", 0.4, seed=17),
            VisualEffectLayer("vignette", "composition", 0.7, enabled=False, seed=29),
        ],
    )

    restored = Timeline.from_dict(timeline.to_dict())

    assert [
        (layer.effect, layer.scope, layer.intensity, layer.enabled, layer.seed)
        for layer in restored.visual_effect_layers
    ] == [
        ("grain", "footage", 0.4, True, 17),
        ("vignette", "composition", 0.7, False, 29),
    ]


def test_legacy_project_without_effect_layers_remains_compatible(tmp_path: Path) -> None:
    payload = _timeline(tmp_path).to_dict()
    payload.pop("visual_effect_layers")

    restored = Timeline.from_dict(payload)

    assert restored.visual_effect_layers == []


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"effect": "unknown"}, "Unsupported visual effect"),
        ({"scope": "text-only"}, "scope must be footage or composition"),
        ({"intensity": 1.1}, "effect intensity"),
        ({"seed": -1}, "effect seed"),
    ],
)
def test_effect_layer_rejects_invalid_values(kwargs: dict, message: str) -> None:
    values = {"effect": "grain"} | kwargs
    with pytest.raises(TimelineValidationError, match=message):
        VisualEffectLayer(**values)


def test_renderer_applies_footage_effects_before_text_and_composition_effects_after(
    tmp_path: Path, monkeypatch
) -> None:
    timeline = _timeline(
        tmp_path,
        text_overlays=[
            TextOverlay(text="LYRICS", start_seconds=0, duration_seconds=2)
        ],
        visual_effect_layers=[
            VisualEffectLayer("grain", "footage", 0.5, seed=41),
            VisualEffectLayer("vignette", "composition", 0.6),
            VisualEffectLayer("scanlines", "composition", 0.4),
        ],
    )
    monkeypatch.setattr(
        "aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg"
    )

    command = build_ffmpeg_command(timeline, tmp_path / "effects.mp4")
    graph = command.filter_complex

    footage_effect = graph.index("noise=alls=20:allf=t+u:all_seed=41")
    text = graph.index("drawtext=")
    composition_effect = graph.index("vignette=angle=")
    scanlines = graph.index("drawgrid=width=iw:height=4:thickness=1:")

    assert footage_effect < text < composition_effect < scanlines
    assert "[veffects_footage]" in graph
    assert "[veffects_composition]" in graph
    assert command.arguments[command.arguments.index("-map") + 1] == "[veffects_composition]"


def test_disabled_and_zero_intensity_layers_do_not_add_filters(
    tmp_path: Path, monkeypatch
) -> None:
    timeline = _timeline(
        tmp_path,
        visual_effect_layers=[
            VisualEffectLayer("grain", intensity=0.5, enabled=False),
            VisualEffectLayer("vignette", intensity=0.0),
        ],
    )
    monkeypatch.setattr(
        "aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg"
    )

    command = build_ffmpeg_command(timeline, tmp_path / "neutral.mp4")

    assert "noise=alls=" not in command.filter_complex
    assert "vignette=" not in command.filter_complex


def test_effect_layers_are_applied_in_saved_order(tmp_path: Path, monkeypatch) -> None:
    timeline = _timeline(
        tmp_path,
        visual_effect_layers=[
            VisualEffectLayer("scanlines", "footage", 0.2),
            VisualEffectLayer("vignette", "footage", 0.3),
        ],
    )
    monkeypatch.setattr(
        "aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg"
    )

    graph = build_ffmpeg_command(timeline, tmp_path / "ordered.mp4").filter_complex

    assert graph.index("drawgrid=width=iw") < graph.index("vignette=angle=")
