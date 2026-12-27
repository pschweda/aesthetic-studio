"""Persistence and render-order tests for project visual-effect layers."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from aesthetic_studio.project.models import (
    TextEffectLayer,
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


def test_text_effect_layers_round_trip_and_preserve_order(tmp_path: Path) -> None:
    timeline = _timeline(
        tmp_path,
        text_effect_layers=[
            TextEffectLayer("soft-blur", 0.2),
            TextEffectLayer("drop-shadow", 0.65),
            TextEffectLayer("invert-colors", 0.4),
            TextEffectLayer("invert-brightness", 1.0, enabled=False),
            TextEffectLayer("wobble", 0.3),
        ],
    )

    restored = Timeline.from_dict(timeline.to_dict())

    assert [
        (layer.effect, layer.intensity, layer.enabled, layer.radius)
        for layer in restored.text_effect_layers
    ] == [
        ("soft-blur", 0.2, True, 12.0),
        ("drop-shadow", 0.65, True, 12.0),
        ("invert-colors", 0.4, True, 12.0),
        ("invert-brightness", 1.0, False, 12.0),
        ("wobble", 0.3, True, 12.0),
    ]


def test_legacy_project_without_text_effect_layers_remains_compatible(tmp_path: Path) -> None:
    payload = _timeline(tmp_path).to_dict()
    payload.pop("text_effect_layers")

    restored = Timeline.from_dict(payload)

    assert restored.text_effect_layers == []


def test_text_effect_layer_rejects_unknown_effect_and_invalid_intensity() -> None:
    with pytest.raises(TimelineValidationError, match="Unsupported text effect"):
        TextEffectLayer("posterize")
    with pytest.raises(TimelineValidationError, match="text effect intensity"):
        TextEffectLayer("wobble", 1.1)


def test_renderer_applies_text_effect_stack_and_background_sampled_inversion(
    tmp_path: Path, monkeypatch
) -> None:
    timeline = _timeline(
        tmp_path,
        text_overlays=[
            TextOverlay(text="LYRICS", start_seconds=0, duration_seconds=2)
        ],
        text_effect_layers=[
            TextEffectLayer("soft-blur", 0.3),
            TextEffectLayer("drop-shadow", 0.6),
            TextEffectLayer("invert-colors", 0.4),
            TextEffectLayer("wobble", 0.5),
        ],
    )
    monkeypatch.setattr(
        "aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg"
    )

    graph = build_ffmpeg_command(timeline, tmp_path / "text-effects.mp4").filter_complex

    assert "gblur=sigma=12:steps=2" in graph
    assert "borderw=2" not in graph
    assert "tshadowbasevtextshadow0" in graph
    assert "tshadowblurvtextshadow0" in graph
    assert "shadowx=" not in graph
    assert "sin(t*2.7)" in graph
    assert "maskedmerge" in graph
    assert "lut=y='val*0.4'" in graph
    assert "negate=components=1" not in graph


def test_renderer_supports_luma_inversion_and_topmost_video_effects(
    tmp_path: Path, monkeypatch
) -> None:
    timeline = _timeline(
        tmp_path,
        text_overlays=[
            TextOverlay(text="LYRICS", start_seconds=0, duration_seconds=2)
        ],
        text_effect_layers=[TextEffectLayer("invert-brightness", 0.75)],
        visual_effect_layers=[
            VisualEffectLayer("lens-flare", "composition", 0.45),
            VisualEffectLayer("glitch", "composition", 0.3, seed=7),
        ],
    )
    monkeypatch.setattr(
        "aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg"
    )

    graph = build_ffmpeg_command(timeline, tmp_path / "top-effects.mp4").filter_complex

    assert "lutyuv=y='maxval-val'" in graph
    assert "negate=components=1" not in graph
    assert "drawbox=x=iw*0.08" in graph
    assert "rgbashift=rh=5:bh=-5" in graph
    assert graph.index("maskedmerge") < graph.index("drawbox=x=iw*0.08")
    assert graph.index("drawbox=x=iw*0.08") < graph.index("rgbashift=rh=5")


def test_multiple_text_inversion_layers_get_independent_mask_inputs(
    tmp_path: Path, monkeypatch
) -> None:
    timeline = _timeline(
        tmp_path,
        text_overlays=[
            TextOverlay(text="LYRICS", start_seconds=0, duration_seconds=2)
        ],
        text_effect_layers=[
            TextEffectLayer("invert-colors", 0.25),
            TextEffectLayer("invert-brightness", 0.75),
        ],
    )
    monkeypatch.setattr(
        "aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg"
    )

    graph = build_ffmpeg_command(timeline, tmp_path / "multiple-inverts.mp4").filter_complex

    assert "[tinvertmasktext0]split=2[tinvertmask0][tinvertmask1]" in graph
    assert graph.count("maskedmerge") == 2
    assert "lut=y='val*0.25'" in graph
    assert "lut=y='val*0.75'" in graph


def test_ffmpeg_supports_luma_only_inversion_filter() -> None:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.skip("FFmpeg is not installed")

    result = subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=64x64:duration=0.1",
            "-vf",
            "format=yuv420p,lutyuv=y='maxval-val'",
            "-frames:v",
            "1",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr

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
    scanlines = graph.index("drawgrid=w=iw:h=4:t=1:")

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

    assert graph.index("drawgrid=w=iw") < graph.index("vignette=angle=")


def test_many_lyric_overlays_share_one_brightness_inversion_pass(
    tmp_path: Path, monkeypatch
) -> None:
    overlays = [
        TextOverlay(text=f"word-{index}", start_seconds=index * 0.1, duration_seconds=0.1)
        for index in range(20)
    ]
    timeline = _timeline(
        tmp_path,
        text_overlays=overlays,
        text_effect_layers=[TextEffectLayer("invert-brightness", 0.8)],
    )
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")

    graph = build_ffmpeg_command(timeline, tmp_path / "shared-mask.mp4").filter_complex

    assert graph.count("maskedmerge") == 1
    assert graph.count("lutyuv=y='maxval-val'") == 1
    assert graph.count("color=c=black:s=1920x1080") == 1
    assert graph.count("drawtext=") == 20


def test_typewriter_brightness_inversion_uses_one_shared_video_merge(
    tmp_path: Path, monkeypatch
) -> None:
    timeline = _timeline(
        tmp_path,
        text_overlays=[
            TextOverlay(
                text="LYRICS", start_seconds=0, duration_seconds=2,
                animation_in="typewriter", animation_in_seconds=1,
            )
        ],
        text_effect_layers=[TextEffectLayer("invert-brightness", 0.8)],
    )
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")

    graph = build_ffmpeg_command(timeline, tmp_path / "typewriter-mask.mp4").filter_complex

    assert graph.count("maskedmerge") == 1
    assert graph.count("lutyuv=y='maxval-val'") == 1
    assert graph.count("drawtext=") == len("LYRICS")


def test_soft_blur_uses_gaussian_glow_with_configurable_radius(
    tmp_path: Path, monkeypatch
) -> None:
    timeline = _timeline(
        tmp_path,
        text_overlays=[TextOverlay(text="Glow", start_seconds=0, duration_seconds=2)],
        text_effect_layers=[TextEffectLayer("soft-blur", 0.6, radius=24.0)],
    )
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")

    graph = build_ffmpeg_command(timeline, tmp_path / "glow.mp4").filter_complex

    assert "color=c=black@0.0:s=1920x1080" in graph
    assert "color=c=0xFFFFFF:s=1920x1080" in graph
    assert "alphaextract,gblur=sigma=24:steps=2" in graph
    assert "[tglowcolor0][tglowmaskblur0]alphamerge[tglowrgba0]" in graph
    assert (
        "[vout][tglowrgba0]overlay=eof_action=pass:shortest=1[tglowoutput0]"
        in graph
    )
    assert graph.count("gblur=sigma=24:steps=2") == 1
    assert "borderw=" not in graph



def test_many_lyric_overlays_share_one_gaussian_blur_pass(
    tmp_path: Path, monkeypatch
) -> None:
    overlays = [
        TextOverlay(
            text=f"word{index}",
            start_seconds=index * 0.08,
            duration_seconds=0.2,
            font_size=18,
        )
        for index in range(20)
    ]
    timeline = _timeline(
        tmp_path,
        text_overlays=overlays,
        text_effect_layers=[TextEffectLayer("soft-blur", 0.6, radius=8.0)],
    )
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")

    graph = build_ffmpeg_command(timeline, tmp_path / "twenty-word-glow.mp4").filter_complex

    assert graph.count("gblur=sigma=8:steps=2") == 1
    assert graph.count("alphaextract") == 1
    assert graph.count("drawtext=") == 40
    assert "tglowmasktext0_19" in graph

@pytest.mark.parametrize("reverse_order", [False, True])
def test_ffmpeg_renders_combined_inversion_and_gaussian_text_glow(
    tmp_path: Path, reverse_order: bool
) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.skip("FFmpeg is not installed")

    from PIL import Image

    source = tmp_path / "background.png"
    Image.new("RGB", (64, 64), (28, 42, 58)).save(source)
    timeline = Timeline(
        width=64,
        height=64,
        frame_rate=10,
        items=[
            TimelineItem(
                source_path=str(source),
                kind=TimelineItemKind.IMAGE,
                start_seconds=0,
                duration_seconds=0.5,
            )
        ],
        text_overlays=[
            TextOverlay(
                text="Glow",
                start_seconds=0,
                duration_seconds=0.5,
                font_size=18,
            )
        ],
        text_effect_layers=[
            TextEffectLayer("soft-blur", 0.6, radius=4.0),
            TextEffectLayer("drop-shadow", 0.55, radius=2.0),
            TextEffectLayer("invert-brightness", 0.7),
        ],
    )
    if reverse_order:
        timeline.text_effect_layers.reverse()
    output = tmp_path / "combined-effects.mp4"
    command = build_ffmpeg_command(timeline, output, ffmpeg_path=ffmpeg)

    assert "blend=all_mode=multiply" in command.filter_complex
    assert "lut=y='255-val'" in command.filter_complex
    assert "blend=all_expr=" not in command.filter_complex
    result = subprocess.run(
        command.arguments,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert output.is_file()
    assert output.stat().st_size > 0


def test_drop_shadow_effect_uses_configurable_gaussian_radius(
    tmp_path: Path, monkeypatch
) -> None:
    timeline = _timeline(
        tmp_path,
        text_overlays=[TextOverlay(text="Shadow", start_seconds=0, duration_seconds=2)],
        text_effect_layers=[TextEffectLayer("drop-shadow", 0.7, radius=18.0)],
    )
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")

    graph = build_ffmpeg_command(timeline, tmp_path / "shadow-radius.mp4").filter_complex

    assert "tshadowbasevtext0" in graph
    assert "tshadowtextvtext0" in graph
    assert "gblur=sigma=18:steps=2" in graph
    assert "shadowcolor=" not in graph
    assert graph.index("gblur=sigma=18") < graph.rindex("drawtext=")
