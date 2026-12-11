"""Generate timed text overlays from corrected lyric word timestamps."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from aesthetic_studio.project.models import Timeline


GENERATED_LYRIC_OVERLAY_PREFIX = "lyric-word-"
GENERATED_LYRIC_LINE_PREFIX = "lyric-line-"


class LyricOverlayError(ValueError):
    """Raised when lyric timings cannot be represented on the active timeline."""


def create_lyric_word_overlays(
    timeline: Timeline,
    *,
    font_size: int = 200,
    color: str = "#FFFFFF",
    x: float = 0.5,
    y: float = 0.5,
    alignment: str = "center",
    display_mode: str = "line",
) -> Timeline:
    """Replace generated lyric overlays using available source-audio timings.

    ``line`` groups timed words into one overlay per lyric line; ``word`` creates
    one independently timed overlay per word. Source timestamps are translated
    to project time using the soundtrack's timeline start and source in-point.
    """
    from aesthetic_studio.project.models import TextOverlay

    if display_mode not in {"line", "word"}:
        raise LyricOverlayError("Lyric display mode must be 'line' or 'word'.")
    if timeline.lyrics is None:
        raise LyricOverlayError("Import lyrics before generating lyric overlays.")
    if len(timeline.audio_tracks) != 1:
        raise LyricOverlayError(
            "Lyric overlay generation requires exactly one soundtrack."
        )

    soundtrack = timeline.audio_tracks[0]
    visual_duration = max((item.end_seconds for item in timeline.items), default=0.0)
    if visual_duration <= 0:
        raise LyricOverlayError("The project must contain visual timeline items.")

    inherited_font = next(
        (
            overlay.font_family
            for overlay in timeline.text_overlays
            if not overlay.overlay_id.startswith(
                (GENERATED_LYRIC_OVERLAY_PREFIX, GENERATED_LYRIC_LINE_PREFIX)
            )
            and overlay.font_family
        ),
        "Arial",
    )
    generated: list[TextOverlay] = []
    for line_index, line in enumerate(timeline.lyrics.lines):
        timed_words = [
            word for word in line.words
            if word.start_seconds is not None and word.end_seconds is not None
        ]
        if display_mode == "line":
            if not timed_words:
                continue
            source_start = max(
                min(word.start_seconds for word in timed_words),
                soundtrack.source_in_seconds,
            )
            source_end = min(
                max(word.end_seconds for word in timed_words),
                soundtrack.source_in_seconds + soundtrack.duration_seconds,
            )
            if source_end <= source_start:
                continue
            start = soundtrack.start_seconds + source_start - soundtrack.source_in_seconds
            end = soundtrack.start_seconds + source_end - soundtrack.source_in_seconds
            start = max(0.0, start)
            end = min(visual_duration, end)
            if end <= start:
                continue
            generated.append(
                TextOverlay(
                    text=line.text,
                    start_seconds=start,
                    duration_seconds=end - start,
                    x=x,
                    y=y,
                    font_family=inherited_font,
                    font_size=font_size,
                    dynamic_font_size=True,
                    color=color,
                    alignment=alignment,
                    overlay_id=f"{GENERATED_LYRIC_LINE_PREFIX}{line_index}",
                )
            )
            continue
        for word in line.words:
            if word.start_seconds is None or word.end_seconds is None:
                continue
            # Lyrics are normally aligned against the complete source song, while a
            # project may use only a trimmed soundtrack segment. Keep the overlap
            # rather than failing the entire overlay-generation operation.
            source_start = max(word.start_seconds, soundtrack.source_in_seconds)
            source_end = min(
                word.end_seconds,
                soundtrack.source_in_seconds + soundtrack.duration_seconds,
            )
            if source_end <= source_start:
                continue

            start = (
                soundtrack.start_seconds
                + source_start
                - soundtrack.source_in_seconds
            )
            end = (
                soundtrack.start_seconds
                + source_end
                - soundtrack.source_in_seconds
            )
            start = max(0.0, start)
            end = min(visual_duration, end)
            if end <= start:
                continue
            generated.append(
                TextOverlay(
                    text=word.text,
                    start_seconds=start,
                    duration_seconds=end - start,
                    x=x,
                    y=y,
                    font_family=inherited_font,
                    font_size=font_size,
                    color=color,
                    alignment=alignment,
                    overlay_id=f"{GENERATED_LYRIC_OVERLAY_PREFIX}{word.word_id}",
                )
            )

    if not generated:
        raise LyricOverlayError(
            "No words have both start and end timestamps within the selected soundtrack "
            "segment and visual timeline. Align or correct word timings, or check the trim."
        )

    retained = [
        overlay
        for overlay in timeline.text_overlays
        if not overlay.overlay_id.startswith(
            (GENERATED_LYRIC_OVERLAY_PREFIX, GENERATED_LYRIC_LINE_PREFIX)
        )
    ]
    return replace(timeline, text_overlays=[*retained, *generated])
