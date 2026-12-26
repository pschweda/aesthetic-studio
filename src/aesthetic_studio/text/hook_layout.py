"""Shared line layout for the hook editor and FFmpeg exports."""

from __future__ import annotations

from functools import lru_cache

from PIL import ImageFont

from aesthetic_studio.project.models import TextOverlay
from aesthetic_studio.text.hooks import HOOK_OVERLAY_PREFIX, HOOK_STYLE_ROW_ID
from aesthetic_studio.text.lyric_overlays import _fit_lyric_text


def is_hook_overlay(overlay: TextOverlay) -> bool:
    return overlay.overlay_id == HOOK_STYLE_ROW_ID or overlay.overlay_id.startswith(
        HOOK_OVERLAY_PREFIX
    )


def _wrap(
    text: str, width: int, size: int, left: float, right: float,
    alignment: str, font_file: str | None,
) -> str:
    # Preserve user-entered breaks, including empty lines.
    return "\n".join(
        _fit_lyric_text(
            line, frame_width=width, font_size=size, margin_left=left,
            margin_right=right, alignment=alignment, font_file=font_file,
        )
        for line in text.split("\n")
    )


@lru_cache(maxsize=256)
def _fit_size(
    text: str, width: int, height: int, max_size: int,
    left: float, right: float, top: float, bottom: float,
    alignment: str, font_file: str | None,
) -> int:
    """Prefer the selected font size and wrap; shrink only to fit the box height."""
    available_height = height * (1 - top - bottom)
    available_width = width * (1 - left - right)
    lo, hi = 1, max_size
    while lo < hi:
        size = (lo + hi + 1) // 2
        try:
            font = (
                ImageFont.truetype(font_file, size)
                if font_file else ImageFont.load_default(size=size)
            )
        except OSError:
            font = ImageFont.load_default(size=size)
        wrapped = _wrap(text, width, size, left, right, alignment, font_file)
        ascent, descent = font.getmetrics()
        fits = (
            (ascent + descent) * len(wrapped.split("\n")) <= available_height
            and all(font.getlength(line) <= available_width for line in wrapped.split("\n"))
        )
        if fits:
            lo = size
        else:
            hi = size - 1
    return lo


def hook_text_layout(
    overlay: TextOverlay, width: int, height: int, *, text: str | None = None,
) -> tuple[int, str]:
    """Return one base size and wrapped text; prefixes retain the full hook's size."""
    from aesthetic_studio.rendering.fonts import resolve_font_file

    font_file = resolve_font_file(overlay.font_family)
    size = overlay.font_size
    if overlay.dynamic_font_size:
        size = _fit_size(
            overlay.text, width, height, size, overlay.margin_left, overlay.margin_right,
            overlay.margin_top, overlay.margin_bottom, overlay.alignment, font_file,
        )
    return size, _wrap(
        overlay.text if text is None else text, width, size,
        overlay.margin_left, overlay.margin_right, overlay.alignment, font_file,
    )
