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


def _fit_lyric_text(
    text: str,
    *,
    frame_width: int,
    font_size: int,
    margin_left: float,
    margin_right: float,
    alignment: str,
    font_file: str | None = None,
) -> str:
    """Wrap and justify lyric text using the same font metrics as the renderer."""
    from PIL import ImageFont

    available_width = frame_width * (1 - margin_left - margin_right)
    try:
        font = (
            ImageFont.truetype(font_file, font_size)
            if font_file
            else ImageFont.load_default(size=font_size)
        )
    except OSError:
        font = ImageFont.load_default(size=font_size)

    words = text.split()
    lines: list[list[str]] = []
    current: list[str] = []
    for word in words:
        if font.getlength(word) > available_width:
            if current:
                lines.append(current)
                current = []
            fragment = ""
            for character in word:
                if fragment and font.getlength(fragment + character) > available_width:
                    lines.append([fragment])
                    fragment = character
                else:
                    fragment += character
            if fragment:
                current = [fragment]
            continue
        candidate = " ".join([*current, word])
        if current and font.getlength(candidate) > available_width:
            lines.append(current)
            current = [word]
        else:
            current.append(word)
    if current:
        lines.append(current)

    if alignment == "justify":
        justified: list[str] = []
        space_width = max(font.getlength(" "), 0.01)
        for line in lines:
            words_width = sum(font.getlength(word) for word in line)
            if len(line) == 1:
                padding_spaces = max(
                    0, int((available_width - words_width) / (2 * space_width))
                )
                justified.append((" " * padding_spaces) + line[0])
                continue
            gap_count = len(line) - 1
            spaces_per_gap = max(
                1, int((available_width - words_width) / (space_width * gap_count))
            )
            justified.append((" " * spaces_per_gap).join(line))
        return "\n".join(justified)
    return "\n".join(" ".join(line) for line in lines)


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
    font_file = None
    try:
        from aesthetic_studio.rendering.fonts import resolve_font_file

        font_file = resolve_font_file(inherited_font)
    except Exception:
        pass

    generated: list[TextOverlay] = []
    for line_index, line in enumerate(timeline.lyrics.lines):
        timed_words = [
            word for word in line.words
            if word.start_seconds is not None and word.end_seconds is not None
        ]
        if display_mode == "line":
            if not timed_words:
                continue
            # A line is represented as successive cumulative states. Each state
            # replaces the previous one at the next word's timestamp, so words
            # appear in sync while earlier words remain visible.
            for word_index, word in enumerate(timed_words):
                source_start = max(word.start_seconds, soundtrack.source_in_seconds)
                source_end = min(
                    (
                        timed_words[word_index + 1].start_seconds
                        if word_index + 1 < len(timed_words)
                        else max(item.end_seconds for item in timed_words)
                    ),
                    soundtrack.source_in_seconds + soundtrack.duration_seconds,
                )
                if source_end <= source_start:
                    continue
                start = max(
                    0.0,
                    soundtrack.start_seconds + source_start - soundtrack.source_in_seconds,
                )
                end = min(
                    visual_duration,
                    soundtrack.start_seconds + source_end - soundtrack.source_in_seconds,
                )
                if end <= start:
                    continue
                visible_words = timed_words[: word_index + 1]
                phrase = " ".join(item.text for item in visible_words)
                phrase = _fit_lyric_text(
                    phrase,
                    frame_width=timeline.width,
                    font_size=font_size,
                    margin_left=0.05,
                    margin_right=0.05,
                    alignment=alignment,
                    font_file=font_file,
                )
                generated.append(
                    TextOverlay(
                        text=phrase,
                        start_seconds=start,
                        duration_seconds=end - start,
                        x=0.0 if alignment == "justify" else x,
                        y=y,
                        font_family=inherited_font,
                        font_size=font_size,
                        dynamic_font_size=True,
                        color=color,
                        alignment=alignment,
                        overlay_id=f"{GENERATED_LYRIC_LINE_PREFIX}{line_index}-{word_index}",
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
