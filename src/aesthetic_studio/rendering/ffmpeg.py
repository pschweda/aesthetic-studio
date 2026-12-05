"""Validated FFmpeg command construction for basic timeline exports."""

from __future__ import annotations

import math
import shutil
from dataclasses import dataclass
from pathlib import Path

from aesthetic_studio.project.models import AudioTrack, Timeline, TimelineItem, TimelineItemKind


class FFmpegRenderError(ValueError):
    """Raised when a timeline cannot be represented by the initial FFmpeg renderer."""


@dataclass(frozen=True, slots=True)
class FFmpegCommand:
    """An inspectable FFmpeg invocation ready to pass to subprocess.run."""

    arguments: tuple[str, ...]
    filter_complex: str
    output_path: str
    duration_seconds: float


def _number(value: float) -> str:
    """Format numeric filter arguments without unnecessary trailing zeroes."""
    return f"{value:.12g}"


def _validate_timeline(timeline: Timeline) -> tuple[float, AudioTrack | None]:
    if not isinstance(timeline, Timeline):
        raise FFmpegRenderError("timeline must be a Timeline instance.")
    if not timeline.items:
        raise FFmpegRenderError("Cannot render a timeline without visual items.")
    if timeline.text_overlays:
        raise FFmpegRenderError(
            "Text overlays are not supported by this rendering stage."
        )
    if len(timeline.audio_tracks) > 1:
        raise FFmpegRenderError(
            "Only one soundtrack is supported by this rendering stage."
        )

    cursor = 0.0
    for item in timeline.items:
        if not math.isclose(item.start_seconds, cursor, abs_tol=1e-6):
            raise FFmpegRenderError(
                "Visual timeline items must be contiguous and start at zero."
            )
        if not Path(item.source_path).expanduser().is_file():
            raise FFmpegRenderError(f"Visual source file does not exist: {item.source_path}")
        cursor = item.end_seconds

    soundtrack = timeline.audio_tracks[0] if timeline.audio_tracks else None
    if soundtrack is not None:
        if not math.isclose(soundtrack.start_seconds, 0.0, abs_tol=1e-6):
            raise FFmpegRenderError("The soundtrack must start at zero.")
        if not math.isclose(soundtrack.duration_seconds, cursor, abs_tol=1e-3):
            raise FFmpegRenderError(
                "The soundtrack duration must match the visual timeline duration."
            )
        if not Path(soundtrack.source_path).expanduser().is_file():
            raise FFmpegRenderError(
                f"Soundtrack file does not exist: {soundtrack.source_path}"
            )
    return cursor, soundtrack


def _visual_filter(item: TimelineItem, index: int, timeline: Timeline) -> str:
    width = timeline.width
    height = timeline.height
    frame_rate = _number(timeline.frame_rate)
    if item.fit_mode == "cover":
        fit = (
            f"scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height}"
        )
    elif item.fit_mode == "contain":
        fit = (
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:black"
        )
    else:
        fit = f"scale={width}:{height}"
    return (
        f"[{index}:v]{fit},setsar=1,fps={frame_rate},"
        f"format=yuv420p,setpts=PTS-STARTPTS[v{index}]"
    )


def build_ffmpeg_command(
    timeline: Timeline,
    output_path: str | Path,
    *,
    ffmpeg_path: str | None = None,
) -> FFmpegCommand:
    """Build an FFmpeg command for contiguous image/video items and one soundtrack.

    This first renderer deliberately supports hard cuts only. Source-video audio
    is never mapped; an optional AudioTrack is the sole output audio stream.
    """
    duration, soundtrack = _validate_timeline(timeline)
    executable = ffmpeg_path or shutil.which("ffmpeg")
    if not executable:
        raise FFmpegRenderError(
            "FFmpeg was not found. Install FFmpeg and ensure ffmpeg is available on PATH."
        )

    destination = Path(output_path).expanduser().resolve()
    if destination.suffix.lower() != ".mp4":
        raise FFmpegRenderError("The output file must use the .mp4 extension.")
    if any(Path(item.source_path).expanduser().resolve() == destination for item in timeline.items):
        raise FFmpegRenderError("The output path must not overwrite a visual source file.")
    if soundtrack and Path(soundtrack.source_path).expanduser().resolve() == destination:
        raise FFmpegRenderError("The output path must not overwrite the soundtrack source.")

    arguments = [str(executable), "-hide_banner", "-y"]
    for item in timeline.items:
        source = str(Path(item.source_path).expanduser().resolve())
        if item.kind is TimelineItemKind.IMAGE:
            arguments.extend(
                [
                    "-loop",
                    "1",
                    "-framerate",
                    _number(timeline.frame_rate),
                    "-t",
                    _number(item.duration_seconds),
                    "-i",
                    source,
                ]
            )
        else:
            arguments.extend(
                [
                    "-ss",
                    _number(item.source_in_seconds),
                    "-t",
                    _number(item.duration_seconds),
                    "-i",
                    source,
                ]
            )

    audio_index = len(timeline.items)
    if soundtrack is not None:
        arguments.extend(
            [
                "-ss",
                _number(soundtrack.source_in_seconds),
                "-t",
                _number(soundtrack.duration_seconds),
                "-i",
                str(Path(soundtrack.source_path).expanduser().resolve()),
            ]
        )

    filters = [
        _visual_filter(item, index, timeline)
        for index, item in enumerate(timeline.items)
    ]
    video_inputs = "".join(f"[v{index}]" for index in range(len(timeline.items)))
    filters.append(
        f"{video_inputs}concat=n={len(timeline.items)}:v=1:a=0[vout]"
    )

    if soundtrack is not None:
        audio_filters = [
            f"[{audio_index}:a]atrim=duration={_number(soundtrack.duration_seconds)}",
            "asetpts=PTS-STARTPTS",
            f"volume={_number(soundtrack.volume)}",
        ]
        if soundtrack.fade_in_seconds > 0:
            audio_filters.append(
                f"afade=t=in:st=0:d={_number(soundtrack.fade_in_seconds)}"
            )
        if soundtrack.fade_out_seconds > 0:
            fade_start = soundtrack.duration_seconds - soundtrack.fade_out_seconds
            audio_filters.append(
                f"afade=t=out:st={_number(fade_start)}:"
                f"d={_number(soundtrack.fade_out_seconds)}"
            )
        filters.append(",".join(audio_filters) + "[aout]")

    filter_complex = ";".join(filters)
    arguments.extend(["-filter_complex", filter_complex, "-map", "[vout]"])
    if soundtrack is not None:
        arguments.extend(["-map", "[aout]", "-c:a", "aac", "-b:a", "192k"])
    else:
        arguments.append("-an")

    arguments.extend(
        [
            "-t",
            _number(duration),
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(destination),
        ]
    )
    return FFmpegCommand(
        arguments=tuple(arguments),
        filter_complex=filter_complex,
        output_path=str(destination),
        duration_seconds=duration,
    )
