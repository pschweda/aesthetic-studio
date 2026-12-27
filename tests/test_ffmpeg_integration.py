"""Optional end-to-end rendering test using a locally installed FFmpeg."""

from __future__ import annotations

import math
import shutil
import struct
import subprocess
import wave
from pathlib import Path

import pytest
from PIL import Image

from aesthetic_studio.generation.image_motion_sync import ImageMotionCurve, ImageMotionPoint
from aesthetic_studio.project.models import AudioTrack, Timeline, TimelineItem, TimelineItemKind
from aesthetic_studio.rendering import render_timeline

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")
pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(
        FFMPEG is None or FFPROBE is None,
        reason="FFmpeg and FFprobe are required for the rendering integration test.",
    ),
]


def _write_test_audio(path: Path, duration_seconds: float) -> None:
    sample_rate = 44100
    sample_count = int(sample_rate * duration_seconds)
    samples = (
        int(5000 * math.sin(2 * math.pi * 440 * index / sample_rate))
        for index in range(sample_count)
    )
    with wave.open(str(path), "wb") as audio_file:
        audio_file.setnchannels(1)
        audio_file.setsampwidth(2)
        audio_file.setframerate(sample_rate)
        audio_file.writeframes(
            b"".join(struct.pack("<h", sample) for sample in samples)
        )


def test_renders_mixed_video_image_and_soundtrack(tmp_path: Path) -> None:
    video_path = tmp_path / "source.mp4"
    image_path = tmp_path / "still.png"
    audio_path = tmp_path / "soundtrack.wav"
    output_path = tmp_path / "rendered.mp4"

    subprocess.run(
        [
            FFMPEG,
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:s=320x180:r=10:d=1",
            "-an",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(video_path),
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    Image.new("RGB", (320, 180), color=(220, 80, 40)).save(image_path)
    _write_test_audio(audio_path, 2)

    timeline = Timeline(
        name="FFmpeg integration test",
        width=320,
        height=180,
        frame_rate=10,
        transition_duration_seconds=0.2,
        items=[
            TimelineItem(
                source_path=str(video_path),
                kind=TimelineItemKind.VIDEO,
                start_seconds=0,
                duration_seconds=1,
                source_in_seconds=0,
                fit_mode="cover",
            ),
            TimelineItem(
                source_path=str(image_path),
                kind=TimelineItemKind.IMAGE,
                start_seconds=1,
                duration_seconds=1,
                fit_mode="contain",
                image_motion="zoom-in",
                item_id="still-image",
            ),
        ],
        audio_tracks=[
            AudioTrack(
                source_path=str(audio_path),
                start_seconds=0,
                duration_seconds=2,
                volume=0.7,
                fade_in_seconds=0.1,
                fade_out_seconds=0.1,
            )
        ],
    )

    result = render_timeline(
        timeline,
        output_path,
        ffmpeg_path=FFMPEG,
        ffprobe_path=FFPROBE,
        image_motion_curves={
            "still-image": ImageMotionCurve(
                "still-image",
                1.0,
                (ImageMotionPoint(0.0, 0.0), ImageMotionPoint(1.0, 1.0)),
            )
        },
    )

    assert output_path.is_file()
    assert result.file_size_bytes > 0
    assert result.width == 320
    assert result.height == 180
    assert result.duration_seconds == pytest.approx(2, abs=0.5)
    assert result.has_audio is True


def test_movie_stills_render_finite_frames_with_full_length_hook(
    tmp_path: Path, monkeypatch
) -> None:
    """The long-command fallback must never re-open a still indefinitely."""
    from aesthetic_studio.project.models import TextOverlay
    from aesthetic_studio.text.hooks import HOOK_OVERLAY_PREFIX

    # Short stills, including exactly one output frame, exercise the same
    # fallback as a dense beat-synced sequence on Windows.
    monkeypatch.setattr(
        "aesthetic_studio.rendering.ffmpeg._MAX_DIRECT_INPUT_COMMAND_LENGTH", 0
    )
    image = tmp_path / "still.jpg"
    Image.new("RGB", (160, 90), color=(220, 80, 40)).save(image)
    frame_rate = 30
    frame_counts = [1, 2, 3, 5] * 8
    video = tmp_path / "clip.mp4"
    subprocess.run(
        [
            FFMPEG, "-hide_banner", "-loglevel", "error", "-f", "lavfi",
            "-i", "color=c=blue:s=160x90:r=10:d=1",
            "-an", "-c:v", "libx264", str(video),
        ],
        check=True, capture_output=True, text=True, timeout=30,
    )
    items = []
    cursor = 0
    for index, frames in enumerate(frame_counts):
        is_video = index % 4 == 2
        items.append(
            TimelineItem(
                source_path=str(video if is_video else image),
                kind=TimelineItemKind.VIDEO if is_video else TimelineItemKind.IMAGE,
                start_seconds=cursor / frame_rate,
                duration_seconds=frames / frame_rate,
            )
        )
        cursor += frames
    duration = cursor / frame_rate
    timeline = Timeline(
        width=160,
        height=90,
        frame_rate=frame_rate,
        items=items,
        text_overlays=[
            TextOverlay(
                overlay_id=f"{HOOK_OVERLAY_PREFIX}integration",
                text="Hook",
                font_size=20,
                start_seconds=0,
                duration_seconds=duration,
            )
        ],
    )
    output = tmp_path / "movie-stills.mp4"
    result = render_timeline(
        timeline, output, ffmpeg_path=FFMPEG, ffprobe_path=FFPROBE,
        timeout_seconds=30,
    )
    assert result.duration_seconds == pytest.approx(duration, abs=1 / frame_rate)
    probe = subprocess.run(
        [
            FFPROBE, "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=nb_frames",
            "-of", "default=noprint_wrappers=1:nokey=1", str(output),
        ],
        check=True, capture_output=True, text=True, timeout=10,
    )
    assert int(probe.stdout.strip()) == cursor
