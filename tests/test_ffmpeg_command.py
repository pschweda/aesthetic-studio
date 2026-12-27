"""Tests for FFmpeg command construction and render-boundary validation."""

from __future__ import annotations

from pathlib import Path

import pytest

from aesthetic_studio.generation.visual_effect_sync import VisualEffectCurve, VisualEffectPoint
from aesthetic_studio.project.models import (
    AudioTrack,
    TextOverlay,
    Timeline,
    TimelineItem,
    TimelineItemKind,
)
from aesthetic_studio.rendering import (
    FFmpegRenderError,
    build_ffmpeg_command,
)


def make_image(path: Path) -> TimelineItem:
    path.touch()
    return TimelineItem(
        source_path=str(path),
        kind=TimelineItemKind.IMAGE,
        start_seconds=0,
        duration_seconds=2,
        fit_mode="cover",
    )


def make_video(path: Path, *, start: float = 0, source_in: float = 3) -> TimelineItem:
    path.touch()
    return TimelineItem(
        source_path=str(path),
        kind=TimelineItemKind.VIDEO,
        start_seconds=start,
        duration_seconds=2,
        source_in_seconds=source_in,
        fit_mode="contain",
    )


def test_builds_silent_image_command_with_cover_normalization(
    tmp_path: Path, monkeypatch
) -> None:
    image = make_image(tmp_path / "still.jpg")
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg.exe")
    timeline = Timeline(width=1280, height=720, frame_rate=25, items=[image])

    command = build_ffmpeg_command(timeline, tmp_path / "render.mp4")

    assert command.arguments[0] == "ffmpeg.exe"
    assert "-i" in command.arguments
    image_input = command.arguments.index("-i")
    assert command.arguments[image_input - 6 : image_input] == (
        "-loop", "1", "-framerate", "25", "-t", "2"
    )
    assert "movie=filename=" not in command.filter_complex
    assert command.duration_seconds == 2
    assert "scale=1280:720:force_original_aspect_ratio=increase" in command.filter_complex
    assert "crop=1280:720" in command.filter_complex
    assert "concat=n=1:v=1:a=0[vout]" in command.filter_complex
    assert "-an" in command.arguments
    assert "-map" in command.arguments
    assert "[aout]" not in command.arguments
    assert command.arguments[-1] == str((tmp_path / "render.mp4").resolve())


def test_builds_video_command_with_source_in_point_and_contain_fit(
    tmp_path: Path, monkeypatch
) -> None:
    video = make_video(tmp_path / "clip.mp4", source_in=7.25)
    monkeypatch.setattr(
        "aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg"
    )
    timeline = Timeline(width=1920, height=1080, items=[video])

    command = build_ffmpeg_command(timeline, tmp_path / "render.mp4")

    args = list(command.arguments)
    input_index = args.index("-i")
    assert args[input_index - 4 : input_index] == ["-ss", "7.25", "-t", "2"]
    assert "seek_point=7.25" not in command.filter_complex
    assert "[0:v]" in command.filter_complex
    assert "force_original_aspect_ratio=decrease" in command.filter_complex
    assert "pad=1920:1080" in command.filter_complex


def test_builds_mixed_sequence_in_timeline_order(tmp_path: Path, monkeypatch) -> None:
    image_path = tmp_path / "still.jpg"
    video_path = tmp_path / "clip.mp4"
    image = make_image(image_path)
    video = make_video(video_path, start=2)
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")
    timeline = Timeline(items=[image, video])

    command = build_ffmpeg_command(timeline, tmp_path / "render.mp4")

    assert command.filter_complex.index("[0:v]") < command.filter_complex.index("[1:v]")
    assert "concat=n=2:v=1:a=0[vout]" in command.filter_complex
    assert command.duration_seconds == 4


def test_builds_soundtrack_filter_with_volume_and_fades(
    tmp_path: Path, monkeypatch
) -> None:
    image = make_image(tmp_path / "still.jpg")
    audio_path = tmp_path / "song.mp3"
    audio_path.touch()
    soundtrack = AudioTrack(
        source_path=str(audio_path),
        start_seconds=0,
        duration_seconds=2,
        volume=0.75,
        fade_in_seconds=0.25,
        fade_out_seconds=0.5,
    )
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")
    timeline = Timeline(items=[image], audio_tracks=[soundtrack])

    command = build_ffmpeg_command(timeline, tmp_path / "render.mp4")

    assert "[1:a]atrim=duration=2" in command.filter_complex
    assert "volume=0.75" in command.filter_complex
    assert "afade=t=in:st=0:d=0.25" in command.filter_complex
    assert "afade=t=out:st=1.5:d=0.5" in command.filter_complex
    assert "-map" in command.arguments
    assert "[aout]" in command.arguments
    assert "-an" not in command.arguments
    assert "libx264" in command.arguments
    assert "aac" in command.arguments


def test_builds_visual_fade_in_and_out_filters(tmp_path: Path, monkeypatch) -> None:
    image = make_image(tmp_path / "still.jpg")
    image.fade_in_seconds = 0.4
    image.fade_out_seconds = 0.6
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")

    command = build_ffmpeg_command(Timeline(items=[image]), tmp_path / "render.mp4")

    assert "fade=t=in:st=0:d=0.4" in command.filter_complex
    assert "fade=t=out:st=1.4:d=0.6" in command.filter_complex
    assert command.duration_seconds == 2


def test_visual_treatments_add_color_blur_and_grain_filters(
    tmp_path: Path, monkeypatch
) -> None:
    image = make_image(tmp_path / "treated.jpg")
    timeline = Timeline(
        items=[image],
        color_brightness=0.1,
        color_contrast=1.2,
        color_saturation=0.8,
        color_gamma=1.1,
        blur_sigma=2.5,
        grain_strength=24,
    )
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")

    command = build_ffmpeg_command(timeline, tmp_path / "treated.mp4")

    assert "eq=brightness=0.1:contrast=1.2:saturation=0.8:gamma=1.1" in command.filter_complex
    assert "gblur=sigma=2.5" in command.filter_complex
    assert "noise=alls=24:allf=t+u" in command.filter_complex


def test_project_wide_treatments_are_applied_once_after_dense_timeline_assembly(
    tmp_path: Path, monkeypatch
) -> None:
    items = []
    for index in range(40):
        item = make_image(tmp_path / f"source-{index:02d}.jpg")
        item.start_seconds = float(index * 2)
        items.append(item)
    timeline = Timeline(
        items=items,
        color_brightness=0.1,
        color_contrast=1.2,
        color_saturation=0.8,
        color_gamma=1.1,
        blur_sigma=2.5,
        grain_strength=24,
    )
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")

    command = build_ffmpeg_command(timeline, tmp_path / "dense-treated.mp4")
    graph = command.filter_complex

    assert graph.count("eq=brightness=0.1:contrast=1.2:saturation=0.8:gamma=1.1") == 1
    assert graph.count("gblur=sigma=2.5") == 1
    assert graph.count("noise=alls=24:allf=t+u") == 1
    assert graph.index("concat=n=40:v=1:a=0[vout]") < graph.index("[vout]eq=")
    assert "[vglobal]" in graph
    assert command.arguments[command.arguments.index("-map") + 1] == "[vglobal]"


def test_neutral_visual_treatments_do_not_add_effect_filters(
    tmp_path: Path, monkeypatch
) -> None:
    image = make_image(tmp_path / "neutral.jpg")
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")

    command = build_ffmpeg_command(Timeline(items=[image]), tmp_path / "neutral.mp4")

    assert "eq=brightness=" not in command.filter_complex
    assert "gblur=" not in command.filter_complex
    assert "noise=" not in command.filter_complex


def test_renderer_rejects_out_of_range_visual_treatments(
    tmp_path: Path, monkeypatch
) -> None:
    image = make_image(tmp_path / "invalid.jpg")
    timeline = Timeline(items=[image])
    timeline.grain_strength = 101
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")

    with pytest.raises(FFmpegRenderError, match="grain_strength"):
        build_ffmpeg_command(timeline, tmp_path / "invalid.mp4")


def test_image_zoom_in_uses_zoompan_filter(tmp_path: Path, monkeypatch) -> None:
    image = make_image(tmp_path / "still.jpg")
    image.image_motion = "zoom-in"
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")

    command = build_ffmpeg_command(Timeline(items=[image]), tmp_path / "render.mp4")

    assert "zoompan=z='1+0.22*min(on/59,1)'" in command.filter_complex
    assert "s=1920x1080:fps=30" in command.filter_complex
    assert command.duration_seconds == 2


def test_image_zoom_out_uses_reverse_zoompan_filter(tmp_path: Path, monkeypatch) -> None:
    image = make_image(tmp_path / "still.jpg")
    image.image_motion = "zoom-out"
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")

    command = build_ffmpeg_command(Timeline(items=[image]), tmp_path / "render.mp4")

    assert "zoompan=z='1.22-0.22*min(on/59,1)'" in command.filter_complex



def test_zoom_progress_scales_with_image_duration(tmp_path: Path, monkeypatch) -> None:
    image = make_image(tmp_path / "long-still.jpg")
    image.duration_seconds = 4
    image.image_motion = "zoom-in"
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")

    command = build_ffmpeg_command(Timeline(items=[image]), tmp_path / "render.mp4")

    assert "zoompan=z='1+0.22*min(on/119,1)'" in command.filter_complex

@pytest.mark.parametrize(
    ("motion", "expected_position"),
    [
        ("pan-left", "x='(iw-iw/zoom)*(1-min(on/59,1))'"),
        ("pan-right", "x='(iw-iw/zoom)*min(on/59,1)'"),
        ("pan-up", "y='(ih-ih/zoom)*(1-min(on/59,1))'"),
        ("pan-down", "y='(ih-ih/zoom)*min(on/59,1)'"),
    ],
)
def test_directional_image_pan_uses_duration_aware_zoompan(
    tmp_path: Path, monkeypatch, motion: str, expected_position: str
) -> None:
    image = make_image(tmp_path / f"{motion}.jpg")
    image.image_motion = motion
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")

    command = build_ffmpeg_command(Timeline(items=[image]), tmp_path / "render.mp4")

    assert "zoompan=z='1.22'" in command.filter_complex
    assert expected_position in command.filter_complex
    assert "s=1920x1080:fps=30" in command.filter_complex


def test_video_items_never_receive_image_motion_filter(tmp_path: Path, monkeypatch) -> None:
    video = make_video(tmp_path / "clip.mp4")
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")

    command = build_ffmpeg_command(Timeline(items=[video]), tmp_path / "render.mp4")

    assert "zoompan" not in command.filter_complex


def test_default_visual_items_remain_hard_cuts(tmp_path: Path, monkeypatch) -> None:
    image = make_image(tmp_path / "still.jpg")
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")

    command = build_ffmpeg_command(Timeline(items=[image]), tmp_path / "render.mp4")

    assert "fade=t=" not in command.filter_complex


def test_builds_stretch_fit_filter(tmp_path: Path, monkeypatch) -> None:
    image = make_image(tmp_path / "still.jpg")
    image.fit_mode = "stretch"
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")

    command = build_ffmpeg_command(Timeline(items=[image]), tmp_path / "render.mp4")

    assert "scale=1920:1080" in command.filter_complex
    assert "force_original_aspect_ratio" not in command.filter_complex


def test_rejects_empty_visual_timeline() -> None:
    with pytest.raises(FFmpegRenderError, match="without visual items"):
        build_ffmpeg_command(Timeline(), "render.mp4", ffmpeg_path="ffmpeg")


def test_rejects_non_contiguous_visual_timeline(tmp_path: Path) -> None:
    image = make_image(tmp_path / "still.jpg")
    image.start_seconds = 1

    with pytest.raises(FFmpegRenderError, match="contiguous"):
        build_ffmpeg_command(Timeline(items=[image]), tmp_path / "render.mp4", ffmpeg_path="ffmpeg")


def test_rejects_missing_visual_source(tmp_path: Path) -> None:
    item = TimelineItem(
        source_path=str(tmp_path / "missing.jpg"),
        kind=TimelineItemKind.IMAGE,
        start_seconds=0,
        duration_seconds=1,
    )

    with pytest.raises(FFmpegRenderError, match="Visual source file does not exist"):
        build_ffmpeg_command(Timeline(items=[item]), tmp_path / "render.mp4", ffmpeg_path="ffmpeg")


def test_rejects_missing_ffmpeg_executable(tmp_path: Path, monkeypatch) -> None:
    image = make_image(tmp_path / "still.jpg")
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: None)

    with pytest.raises(FFmpegRenderError, match="FFmpeg was not found"):
        build_ffmpeg_command(Timeline(items=[image]), tmp_path / "render.mp4")


def test_rejects_non_mp4_output(tmp_path: Path) -> None:
    image = make_image(tmp_path / "still.jpg")

    with pytest.raises(FFmpegRenderError, match=r"\.mp4"):
        build_ffmpeg_command(Timeline(items=[image]), tmp_path / "render.mov", ffmpeg_path="ffmpeg")


def test_rejects_output_overwriting_source(tmp_path: Path) -> None:
    image = make_image(tmp_path / "still.jpg")

    with pytest.raises(FFmpegRenderError, match="overwrite a visual source"):
        build_ffmpeg_command(Timeline(items=[image]), image.source_path, ffmpeg_path="ffmpeg")


def test_builds_text_overlay_filter_after_visual_concatenation(
    tmp_path: Path, monkeypatch
) -> None:
    image = make_image(tmp_path / "still.jpg")
    overlay = TextOverlay(text="Title", start_seconds=0.5, duration_seconds=1)
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")
    timeline = Timeline(items=[image], text_overlays=[overlay])

    command = build_ffmpeg_command(timeline, tmp_path / "render.mp4")

    assert "[vout]drawtext=" in command.filter_complex
    assert "text=Title:expansion=none" in command.filter_complex
    assert "enable='between(t,0.5,1.5)'" in command.filter_complex
    assert "[vtext0]" in command.arguments


def test_drawtext_resolves_a_concrete_font_file_even_for_system_default(
    tmp_path: Path, monkeypatch
) -> None:
    image = make_image(tmp_path / "still.jpg")
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")
    font_file = tmp_path / "installed-font.ttf"
    monkeypatch.setattr(
        "aesthetic_studio.rendering.ffmpeg.resolve_font_file",
        lambda family: str(font_file) if family is None else str(font_file),
    )
    timeline = Timeline(
        items=[image],
        text_overlays=[TextOverlay(text="Default font", start_seconds=0, duration_seconds=1)],
    )

    command = build_ffmpeg_command(timeline, tmp_path / "render.mp4")

    assert f"fontfile={font_file}" in command.filter_complex
    assert "font='Sans'" not in command.filter_complex


def test_drawtext_can_apply_full_frame_background_for_lyric_styles(
    tmp_path: Path, monkeypatch
) -> None:
    image = make_image(tmp_path / "still.jpg")
    monkeypatch.setattr(
        "aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg"
    )
    monkeypatch.setattr(
        "aesthetic_studio.rendering.ffmpeg.resolve_font_file",
        lambda _family: str(tmp_path / "font.ttf"),
    )
    overlay = TextOverlay(
        text="brat",
        start_seconds=0.5,
        duration_seconds=1.5,
        background_enabled=True,
        background_color="#B8F000",
        background_opacity=0.9,
    )
    command = build_ffmpeg_command(
        Timeline(items=[image], text_overlays=[overlay]),
        tmp_path / "render.mp4",
    )

    drawbox = "drawbox=x=0:y=0:w=iw:h=ih:color=0xB8F000@0.9:t=fill"
    assert drawbox in command.filter_complex
    assert command.filter_complex.index("drawbox=") < command.filter_complex.index("drawtext=")
    assert "enable='between(t,0.5,2)'" in command.filter_complex


def test_rejects_multiple_soundtracks(tmp_path: Path) -> None:
    image = make_image(tmp_path / "still.jpg")
    first_path = tmp_path / "one.mp3"
    second_path = tmp_path / "two.mp3"
    first_path.touch()
    second_path.touch()
    tracks = [
        AudioTrack(source_path=str(path), start_seconds=0, duration_seconds=2)
        for path in (first_path, second_path)
    ]

    with pytest.raises(FFmpegRenderError, match="Only one soundtrack"):
        build_ffmpeg_command(
            Timeline(items=[image], audio_tracks=tracks),
            tmp_path / "render.mp4",
            ffmpeg_path="ffmpeg",
        )


def test_rejects_soundtrack_duration_mismatch(tmp_path: Path) -> None:
    image = make_image(tmp_path / "still.jpg")
    audio_path = tmp_path / "song.mp3"
    audio_path.touch()
    soundtrack = AudioTrack(
        source_path=str(audio_path),
        start_seconds=0,
        duration_seconds=1,
    )

    with pytest.raises(FFmpegRenderError, match="must match"):
        build_ffmpeg_command(
            Timeline(items=[image], audio_tracks=[soundtrack]),
            tmp_path / "render.mp4",
            ffmpeg_path="ffmpeg",
        )


def test_audio_emphasis_modulates_zoom_in_motion(
    tmp_path: Path, monkeypatch
) -> None:
    from aesthetic_studio.generation.image_motion_sync import (
        ImageMotionCurve,
        ImageMotionPoint,
    )

    image = make_image(tmp_path / "emphasis-zoom.jpg")
    image.image_motion = "zoom-in"
    curve = ImageMotionCurve(
        image.item_id,
        2.0,
        (ImageMotionPoint(0.0, 0.0), ImageMotionPoint(2.0, 1.0)),
    )
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")

    command = build_ffmpeg_command(
        Timeline(items=[image]),
        tmp_path / "render.mp4",
        image_motion_curves={image.item_id: curve},
    )

    assert "zoompan=z='1+0.22*(min(on/59,1)*(if(lte(on,1)" in command.filter_complex
    assert "on-0)/1" in command.filter_complex


def test_audio_emphasis_modulates_directional_pan(
    tmp_path: Path, monkeypatch
) -> None:
    from aesthetic_studio.generation.image_motion_sync import (
        ImageMotionCurve,
        ImageMotionPoint,
    )

    image = make_image(tmp_path / "emphasis-pan.jpg")
    image.image_motion = "pan-right"
    curve = ImageMotionCurve(
        image.item_id,
        2.0,
        (ImageMotionPoint(0.0, 0.25), ImageMotionPoint(2.0, 0.75)),
    )
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")

    command = build_ffmpeg_command(
        Timeline(items=[image]),
        tmp_path / "render.mp4",
        image_motion_curves={image.item_id: curve},
    )

    assert "x='(iw-iw/zoom)*(min(on/59,1)*(if(lte(on,1)" in command.filter_complex
    assert "0.25" in command.filter_complex
    assert "0.75" in command.filter_complex


@pytest.mark.parametrize("invalid_curve", ["unknown", "video", "static", "duration", "coverage"])
def test_rejects_invalid_audio_emphasis_motion_curve(
    tmp_path: Path, monkeypatch, invalid_curve: str
) -> None:
    from aesthetic_studio.generation.image_motion_sync import (
        ImageMotionCurve,
        ImageMotionPoint,
    )

    image = make_image(tmp_path / f"invalid-{invalid_curve}.jpg")
    image.image_motion = "zoom-in"
    curve = ImageMotionCurve(
        image.item_id,
        2.0,
        (ImageMotionPoint(0.0, 0.0), ImageMotionPoint(2.0, 1.0)),
    )
    timeline = Timeline(items=[image])
    curves = {image.item_id: curve}
    if invalid_curve == "unknown":
        curves = {"missing-item": curve}
    elif invalid_curve == "video":
        video = make_video(tmp_path / "curve-target.mp4")
        curves = {video.item_id: ImageMotionCurve(
            video.item_id, 2.0,
            (ImageMotionPoint(0.0, 0.0), ImageMotionPoint(2.0, 1.0)),
        )}
        timeline = Timeline(items=[video])
    elif invalid_curve == "static":
        image.image_motion = "static"
    elif invalid_curve == "duration":
        curves = {image.item_id: ImageMotionCurve(
            image.item_id, 1.0,
            (ImageMotionPoint(0.0, 0.0), ImageMotionPoint(1.0, 1.0)),
        )}
    elif invalid_curve == "coverage":
        curves = {image.item_id: ImageMotionCurve(
            image.item_id, 2.0,
            (ImageMotionPoint(0.25, 0.0), ImageMotionPoint(2.0, 1.0)),
        )}

    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")
    with pytest.raises(FFmpegRenderError):
        build_ffmpeg_command(
            timeline,
            tmp_path / "render.mp4",
            image_motion_curves=curves,
        )


def test_default_image_motion_filter_is_unchanged_without_curve(
    tmp_path: Path, monkeypatch
) -> None:
    image = make_image(tmp_path / "unchanged-zoom.jpg")
    image.image_motion = "zoom-in"
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")

    command = build_ffmpeg_command(Timeline(items=[image]), tmp_path / "render.mp4")

    assert "zoompan=z='1+0.22*min(on/59,1)'" in command.filter_complex


def test_applies_audio_reactive_visual_effect_to_image_and_video(
    tmp_path: Path, monkeypatch
) -> None:
    image = make_image(tmp_path / "still.jpg")
    image.item_id = "image"
    video = make_video(tmp_path / "clip.mp4", start=2)
    video.item_id = "video"
    image_curve = VisualEffectCurve(
        "image", 2.0, (VisualEffectPoint(0.0, 0.0), VisualEffectPoint(2.0, 1.0))
    )
    video_curve = VisualEffectCurve(
        "video", 2.0, (VisualEffectPoint(0.0, 1.0), VisualEffectPoint(2.0, 0.0))
    )
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")

    command = build_ffmpeg_command(
        Timeline(items=[image, video]),
        tmp_path / "render.mp4",
        visual_effect_curves={"image": image_curve, "video": video_curve},
    )

    assert command.filter_complex.count("eq=brightness=") == 2
    assert "saturation='1+0.2*" in command.filter_complex
    assert "eval=frame" in command.filter_complex
    assert "zoompan" not in command.filter_complex


def test_rejects_visual_effect_curves_with_incomplete_clip_coverage(
    tmp_path: Path, monkeypatch
) -> None:
    image = make_image(tmp_path / "still.jpg")
    image.item_id = "image"
    curve = VisualEffectCurve(
        "image", 1.0, (VisualEffectPoint(0.0, 0.0), VisualEffectPoint(1.0, 1.0))
    )
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")

    with pytest.raises(FFmpegRenderError, match="duration for 'image' must match"):
        build_ffmpeg_command(
            Timeline(items=[image]),
            tmp_path / "render.mp4",
            visual_effect_curves={"image": curve},
        )


def test_audio_reactive_color_amounts_are_configurable_and_validated(
    tmp_path: Path, monkeypatch
) -> None:
    image = make_image(tmp_path / "custom-color.jpg")
    image.item_id = "image"
    curve = VisualEffectCurve(
        "image", 2.0, (VisualEffectPoint(0.0, 0.0), VisualEffectPoint(2.0, 1.0))
    )
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")

    command = build_ffmpeg_command(
        Timeline(items=[image]),
        tmp_path / "render.mp4",
        visual_effect_curves={"image": curve},
        brightness_amount=0.12,
        saturation_amount=0.45,
    )

    assert "eq=brightness='0.12*" in command.filter_complex
    assert "saturation='1+0.45*" in command.filter_complex

    with pytest.raises(FFmpegRenderError, match="brightness_amount"):
        build_ffmpeg_command(
            Timeline(items=[image]),
            tmp_path / "invalid-brightness.mp4",
            brightness_amount=0.21,
        )
    with pytest.raises(FFmpegRenderError, match="saturation_amount"):
        build_ffmpeg_command(
            Timeline(items=[image]),
            tmp_path / "invalid-saturation.mp4",
            saturation_amount=1.01,
        )



def test_video_source_audio_is_not_mapped_when_project_has_a_soundtrack(
    tmp_path: Path, monkeypatch
) -> None:
    video = make_video(tmp_path / "clip-with-music.mp4", source_in=1.0)
    audio_path = tmp_path / "selected-soundtrack.mp3"
    audio_path.touch()
    soundtrack = AudioTrack(
        source_path=str(audio_path),
        start_seconds=0,
        duration_seconds=2,
    )
    monkeypatch.setattr(
        "aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg"
    )
    command = build_ffmpeg_command(
        Timeline(items=[video], audio_tracks=[soundtrack]),
        tmp_path / "render.mp4",
    )

    maps = [
        command.arguments[index + 1]
        for index, argument in enumerate(command.arguments[:-1])
        if argument == "-map"
    ]
    assert maps == ["[vout]", "[aout]"]
    assert not any(value.endswith(":a") or value == "0:a" for value in maps)
    assert "[1:a]atrim=duration=2" in command.filter_complex



def test_many_short_source_paths_use_direct_ffmpeg_inputs(
    tmp_path: Path, monkeypatch
) -> None:
    source_path = tmp_path / "still.jpg"
    items = []
    for index in range(40):
        item = make_image(source_path)
        item.start_seconds = index * 2
        items.append(item)
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")

    command = build_ffmpeg_command(
        Timeline(items=items), tmp_path / "render.mp4"
    )

    assert command.arguments.count("-i") == 40
    assert "movie=filename=" not in command.filter_complex


def test_very_long_aggregate_source_arguments_use_filter_inputs(
    tmp_path: Path, monkeypatch
) -> None:
    source_path = tmp_path / "still.jpg"
    items = []
    for index in range(200):
        item = make_image(source_path)
        item.start_seconds = index * 2
        items.append(item)
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")

    command = build_ffmpeg_command(
        Timeline(items=items), tmp_path / "render.mp4"
    )

    assert "-i" not in command.arguments
    assert "movie=filename=" in command.filter_complex
    assert str(source_path.resolve()) in command.filter_complex
    assert ":loop=0" not in command.filter_complex
    assert command.filter_complex.count("loop=loop=59:size=1:start=0") == 200
    assert command.filter_complex.count("settb=1/30,setpts=N[src") == 200


def test_filter_input_paths_are_escaped_when_command_length_requires_them(
    tmp_path: Path, monkeypatch
) -> None:
    source_path = tmp_path / "folder with spaces" / "still,one.jpg"
    source_path.parent.mkdir(parents=True, exist_ok=True)
    items = []
    for index in range(200):
        item = make_image(source_path)
        item.start_seconds = index * 2
        items.append(item)
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")

    command = build_ffmpeg_command(
        Timeline(items=items), tmp_path / "render.mp4"
    )

    assert "-i" not in command.arguments
    assert "movie=filename='" in command.filter_complex
    assert "folder with spaces" in command.filter_complex
    assert "\\," in command.filter_complex
    assert ":streams=v" in command.filter_complex

    from aesthetic_studio.rendering.ffmpeg import _escape_filter_path

    assert _escape_filter_path(
        r"C:\Users\Paul\Footage\clip,one.mp4"
    ) == r"C\:\\Users\\Paul\\Footage\\clip\,one.mp4"


def test_movie_hard_cuts_allocate_cumulative_frame_boundaries(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "aesthetic_studio.rendering.ffmpeg._MAX_DIRECT_INPUT_COMMAND_LENGTH", 0
    )
    source = tmp_path / "short.jpg"
    items = []
    for index in range(10):
        item = make_image(source)
        item.start_seconds = index * 0.08
        item.duration_seconds = 0.08
        items.append(item)
    command = build_ffmpeg_command(
        Timeline(items=items, frame_rate=30), tmp_path / "output.mp4"
    )
    # Ten 2.4-frame cuts need 24 frames, not ten independently rounded
    # two-frame cuts. No changes are made to the editable timeline.
    assert command.filter_complex.count("trim=end_frame=2") == 6
    assert command.filter_complex.count("trim=end_frame=3") == 4
    assert "[vout]settb=1/30,setpts=N[vclock]" in command.filter_complex
    assert all(item.duration_seconds == 0.08 for item in items)
