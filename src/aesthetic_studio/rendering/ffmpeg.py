"""Validated FFmpeg command construction for basic timeline exports."""

from __future__ import annotations

import math
import shutil
import sys
from bisect import bisect_right
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path

from aesthetic_studio.generation.image_motion_sync import ImageMotionCurve
from aesthetic_studio.generation.visual_effect_sync import VisualEffectCurve
from aesthetic_studio.project.models import (
    AudioTrack,
    TextOverlay,
    Timeline,
    TimelineItem,
    TimelineItemKind,
)
from aesthetic_studio.rendering.fonts import (
    prepare_fontconfig_environment,
    resolve_font_file,
)
from aesthetic_studio.text.hook_layout import hook_text_layout, is_hook_overlay
from aesthetic_studio.text.hooks import HOOK_OVERLAY_PREFIX


class FFmpegRenderError(ValueError):
    """Raised when a timeline cannot be represented by the initial FFmpeg renderer."""


class FFmpegRenderCancelled(FFmpegRenderError):
    """Raised when the user cancels an active FFmpeg render."""


class _FirstFrameStall(FFmpegRenderError):
    """The startup watchdog terminated a render before its first frame."""


_HOOK_STARTUP_SECONDS = 35.0
_HOOK_RETRY_STARTUP_SECONDS = 60.0


_MAX_DIRECT_INPUT_COMMAND_LENGTH = 24000


@dataclass(frozen=True, slots=True)
class FFmpegCommand:
    """An inspectable FFmpeg invocation ready to pass to subprocess.run."""

    arguments: tuple[str, ...]
    filter_complex: str
    output_path: str
    duration_seconds: float


def _escape_filter_path(value: str) -> str:
    """Escape a filesystem path for a quoted FFmpeg filtergraph option."""
    replacements = {
        "\\": "\\\\",
        "'": "\\'",
        ":": "\\:",
        ",": "\\,",
        "[": "\\[",
        "]": "\\]",
        ";": "\\;",
    }
    return "".join(replacements.get(character, character) for character in value)




def _is_unsupported_filter_file_option(stderr: str) -> bool:
    """Return whether FFmpeg rejected the modern option-file syntax itself."""
    diagnostic = stderr.lower()
    return "/filter_complex" in diagnostic and (
        "unrecognized option" in diagnostic or "option not found" in diagnostic
    )

def _number(value: float) -> str:
    """Format numeric filter arguments without unnecessary trailing zeroes."""
    return f"{value:.12g}"


def _motion_intensity_expression(
    curve: ImageMotionCurve | VisualEffectCurve,
    frame_rate: float,
    frame_count: int,
    *,
    frame_variable: str = "on",
) -> str:
    """Compile a clip-relative intensity curve into a bounded FFmpeg expression."""
    source_times = [point.time_seconds for point in curve.points]

    def intensity_at(timestamp: float) -> float:
        right = bisect_right(source_times, timestamp)
        if right == 0:
            return curve.points[0].intensity
        if right >= len(curve.points):
            return curve.points[-1].intensity
        left_point = curve.points[right - 1]
        right_point = curve.points[right]
        fraction = (
            (timestamp - left_point.time_seconds)
            / (right_point.time_seconds - left_point.time_seconds)
        )
        return left_point.intensity + fraction * (
            right_point.intensity - left_point.intensity
        )

    # Bound filter-graph size while retaining frame-level responsiveness for
    # the short visual segments used by sequence generation.
    stride = max(1, math.ceil(frame_count / 119))
    frames = list(range(0, frame_count + 1, stride))
    if frames[-1] != frame_count:
        frames.append(frame_count)
    values = [
        intensity_at(
            curve.duration_seconds * frame / frame_count if frame_count else 0.0
        )
        for frame in frames
    ]
    expression = _number(values[-1])
    for index in range(len(frames) - 2, -1, -1):
        first_frame, last_frame = frames[index], frames[index + 1]
        first_value, last_value = values[index], values[index + 1]
        segment = (
            f"({_number(first_value)}+"
            f"({_number(last_value - first_value)})*"
            f"({frame_variable}-{first_frame})/{last_frame - first_frame})"
        )
        expression = f"if(lte({frame_variable},{last_frame}),{segment},{expression})"
    return expression


def _validate_image_motion_curves(
    timeline: Timeline,
    curves: Mapping[str, ImageMotionCurve] | None,
) -> dict[str, ImageMotionCurve]:
    if curves is None:
        return {}
    if not isinstance(curves, Mapping):
        raise FFmpegRenderError("image_motion_curves must be a mapping of item IDs to curves.")
    items = {item.item_id: item for item in timeline.items}
    validated: dict[str, ImageMotionCurve] = {}
    for item_id, curve in curves.items():
        if not isinstance(item_id, str) or item_id not in items:
            raise FFmpegRenderError(f"Unknown image motion curve item ID: {item_id!r}.")
        item = items[item_id]
        if item.kind is not TimelineItemKind.IMAGE:
            raise FFmpegRenderError("Audio-driven motion curves can only target image items.")
        if item.image_motion == "static":
            raise FFmpegRenderError(
                f"Image item {item_id!r} must have a non-static image_motion setting."
            )
        if not isinstance(curve, ImageMotionCurve) or curve.item_id != item_id:
            raise FFmpegRenderError(
                f"Motion curve for {item_id!r} must be an ImageMotionCurve with a matching item ID."
            )
        if not math.isclose(curve.duration_seconds, item.duration_seconds, abs_tol=1e-6):
            raise FFmpegRenderError(
                f"Motion curve duration for {item_id!r} must match the image item duration."
            )
        if (
            not math.isclose(curve.points[0].time_seconds, 0.0, abs_tol=1e-6)
            or not math.isclose(
                curve.points[-1].time_seconds, item.duration_seconds, abs_tol=1e-6
            )
        ):
            raise FFmpegRenderError(
                f"Motion curve for {item_id!r} must cover the complete image duration."
            )
        validated[item_id] = curve
    return validated


def _validate_visual_effect_curves(
    timeline: Timeline,
    curves: Mapping[str, VisualEffectCurve] | None,
) -> dict[str, VisualEffectCurve]:
    if curves is None:
        return {}
    if not isinstance(curves, Mapping):
        raise FFmpegRenderError("visual_effect_curves must be a mapping of item IDs to curves.")
    items = {item.item_id: item for item in timeline.items}
    validated: dict[str, VisualEffectCurve] = {}
    for item_id, curve in curves.items():
        if not isinstance(item_id, str) or item_id not in items:
            raise FFmpegRenderError(f"Unknown visual effect curve item ID: {item_id!r}.")
        item = items[item_id]
        if not isinstance(curve, VisualEffectCurve) or curve.item_id != item_id:
            raise FFmpegRenderError(
                f"Visual effect curve for {item_id!r} must have a matching item ID."
            )
        if not math.isclose(curve.duration_seconds, item.duration_seconds, abs_tol=1e-6):
            raise FFmpegRenderError(
                f"Visual effect curve duration for {item_id!r} must match the visual item duration."
            )
        if (
            not math.isclose(curve.points[0].time_seconds, 0.0, abs_tol=1e-6)
            or not math.isclose(
                curve.points[-1].time_seconds, item.duration_seconds, abs_tol=1e-6
            )
        ):
            raise FFmpegRenderError(
                f"Visual effect curve for {item_id!r} must cover the complete visual item duration."
            )
        validated[item_id] = curve
    return validated


def _escape_drawtext(value: str) -> str:
    """Escape text and font values for FFmpeg's drawtext filter syntax."""
    replacements = {
        "\\": "\\\\",
        "'": "\\'",
        ":": "\\:",
        "%": "\\%",
        ",": "\\,",
        ";": "\\;",
        "[": "\\[",
        "]": "\\]",
        "\n": "\\n",
        "\r": "",
    }
    return "".join(replacements.get(character, character) for character in value)


def _escape_drawtext_path(value: str) -> str:
    """Escape a path for drawtext's colon-delimited file options."""
    escaped = _escape_drawtext(value.replace("\\", "/"))
    # The filter-complex script parser consumes one escaping layer before
    # drawtext parses its own colon-delimited options. Preserve a second
    # backslash so the drive-letter colon reaches drawtext as a literal.
    return escaped.replace(r"\:", r"\\:")


def _escape_drawtext_font_file(value: str) -> str:
    """Normalize and escape a font path for drawtext."""
    return _escape_drawtext_path(value)


def _static_full_length_text(
    overlay: TextOverlay, timeline: Timeline, duration: float,
) -> bool:
    """Only reuse pixels when no timing, animation or wobble changes the glyphs."""
    return (
        is_hook_overlay(overlay)
        and overlay.start_seconds == 0
        and overlay.end_seconds >= duration - 1e-9
        and overlay.animation_in == overlay.animation_out == "none"
        and not overlay.fade_in_seconds and not overlay.fade_out_seconds
        and not any(
            effect.enabled and effect.intensity > 0 and effect.effect == "wobble"
            for effect in timeline.text_effect_layers
        )
    )


def _hold_frame(duration: float) -> str:
    """Extend a computed first frame without rerunning its upstream filters."""
    return f"tpad=stop_mode=clone:stop_duration={_number(duration)}"


def _text_overlay_filter(
    overlay,
    index: int,
    timeline: Timeline,
    input_label: str,
    *,
    text: str | None = None,
    text_file_path: str | None = None,
    enable_expression: str | None = None,
    output_label: str | None = None,
    include_glow: bool = True,
    include_soft_blur: bool = True,
    draw_sharp_text: bool = True,
    cache_static_hooks: bool = True,
) -> str:
    """Append one timed drawtext layer to the current video stream."""
    content_left = overlay.margin_left * timeline.width
    content_top = overlay.margin_top * timeline.height
    content_width = timeline.width * (1 - overlay.margin_left - overlay.margin_right)
    content_height = timeline.height * (1 - overlay.margin_top - overlay.margin_bottom)
    x = content_left + (overlay.x - 0.5) * content_width
    y = (
        content_top + (overlay.y - 0.5) * content_height
        if overlay.vertical_alignment == "offset"
        else content_top
    )
    x_expression = _number(x)
    y_expression = _number(y)
    start = _number(overlay.start_seconds)
    end = _number(overlay.end_seconds)
    distance = overlay.animation_distance

    def slide_expression(
        anchor: str, mode: str, *, entering: bool, duration: float
    ) -> str:
        direction = mode.removeprefix("slide-")
        if direction in {"left", "up"}:
            offset = distance if entering else -distance
        else:
            offset = -distance if entering else distance
        phase_start = start if entering else _number(overlay.end_seconds - duration)
        phase_end = _number(float(phase_start) + duration)
        progress = f"min(max((t-{phase_start})/{_number(duration)},0),1)"
        if entering:
            moving = f"({anchor}+{offset}*(1-{progress}))"
            return f"if(lt(t,{phase_end}),{moving},{anchor})"
        moving = f"({anchor}+{offset}*{progress})"
        return f"if(gt(t,{phase_start}),{moving},{anchor})"

    x_animation = x_expression
    y_animation = y_expression
    for mode, entering, duration in (
        (overlay.animation_in, True, overlay.animation_in_seconds),
        (overlay.animation_out, False, overlay.animation_out_seconds),
    ):
        if mode in {"drift-up", "drift-down"}:
            phase_start = start if entering else _number(overlay.end_seconds - duration)
            progress = f"min(max((t-{phase_start})/{_number(duration)},0),1)"
            direction = -1 if mode == "drift-up" else 1
            if entering:
                y_animation = (
                    f"({y_animation}+{direction}*{distance}*"
                    f"{_number(overlay.animation_strength)}*(1-{progress}))"
                )
            else:
                y_animation = (
                    f"({y_animation}+{direction}*{distance}*"
                    f"{_number(overlay.animation_strength)}*{progress})"
                )
        elif mode.startswith("slide-"):
            if mode.endswith(("left", "right")):
                x_animation = slide_expression(
                    x_animation, mode, entering=entering, duration=duration
                )
            else:
                y_animation = slide_expression(
                    y_animation, mode, entering=entering, duration=duration
                )

    scale_factors = []
    strength = _number(overlay.animation_strength)
    if overlay.animation_in in {"scale", "pop", "slam", "bounce", "focus"}:
        progress = f"min(max((t-{start})/{_number(overlay.animation_in_seconds)},0),1)"
        if overlay.animation_in == "pop":
            scale_factors.append(f"(min(1,0.55+0.45*{progress}*{strength}))")
        elif overlay.animation_in == "slam":
            scale_factors.append(f"(min(1,0.25+0.75*(1-pow(1-{progress},3))*{strength}))")
        elif overlay.animation_in == "bounce":
            scale_factors.append(f"(1+0.22*{strength}*sin({progress}*PI*3)*(1-{progress}))")
        elif overlay.animation_in == "focus":
            scale_factors.append(f"(1+0.35*{strength}*(1-{progress}))")
        else:
            scale_factors.append(f"(0.65+0.35*{progress})")
    if overlay.animation_out in {"scale", "pop", "slam", "bounce", "focus"}:
        phase_start = _number(overlay.end_seconds - overlay.animation_out_seconds)
        progress = f"min(max((t-{phase_start})/{_number(overlay.animation_out_seconds)},0),1)"
        if overlay.animation_out == "pop":
            scale_factors.append(f"(max(0.1,1-0.45*{progress}*{strength}))")
        elif overlay.animation_out == "slam":
            scale_factors.append(f"(max(0.1,1-0.65*{progress}*{strength}))")
        elif overlay.animation_out == "bounce":
            scale_factors.append(f"(1+0.18*{strength}*sin({progress}*PI*2))")
        elif overlay.animation_out == "focus":
            scale_factors.append(f"(1+0.25*{strength}*{progress})")
        else:
            scale_factors.append(f"(1-0.35*{progress})")
    if is_hook_overlay(overlay):
        base_font_size, text = hook_text_layout(
            overlay, timeline.width, timeline.height, text=text,
        )
    else:
        base_font_size = overlay.resolved_font_size(timeline.width, timeline.height)
    font_size_expression = str(base_font_size)
    if scale_factors:
        font_size_expression = f"round({base_font_size}*{'*'.join(scale_factors)})"
    font_size_option = (
        f"'{font_size_expression}'" if scale_factors else font_size_expression
    )
    x_option = f"'{x_animation}'" if x_animation != x_expression else x_animation
    y_option = f"'{y_animation}'" if y_animation != y_expression else y_animation

    text_option = (
        f"textfile={_escape_drawtext_path(text_file_path)}"
        if text_file_path is not None
        else f"text={_escape_drawtext(overlay.text if text is None else text)}"
    )
    active_text_effects = [
        effect for effect in timeline.text_effect_layers
        if effect.enabled and effect.intensity > 0
    ]
    wobble_strength = sum(
        effect.intensity for effect in active_text_effects if effect.effect == "wobble"
    )
    if wobble_strength:
        wobble_x = _number(min(36, 24 * wobble_strength))
        wobble_y = _number(min(14, 9 * wobble_strength))
        x_animation = f"({x_animation}+sin(t*2.7)*{wobble_x})"
        y_animation = f"({y_animation}+cos(t*2.1)*{wobble_y})"
        x_option = f"'{x_animation}'"
        y_option = f"'{y_animation}'"
    options = [
        text_option,
        "expansion=none",
        f"fontsize={font_size_option}",
        f"fontcolor={overlay.color}@{_number(overlay.opacity)}",
        f"x={x_option}",
        f"y={y_option}",
        f"boxw={max(1, round(content_width))}",
        f"boxh={max(1, round(content_height))}",
        "text_align="
        + (
            {"offset": "M", "top": "T", "middle": "M", "bottom": "B"}.get(
                overlay.vertical_alignment, "M"
            )
        )
        + "+"
        + (
            {"left": "L", "center": "C", "right": "R", "justify": "L"}.get(
                overlay.alignment, "C"
            )
        ),
        "fix_bounds=1",
        (
            f"enable='{enable_expression}'"
            if enable_expression is not None
            else (
                "enable='between(t,"
                f"{_number(overlay.start_seconds)},"
                f"{_number(overlay.end_seconds)})'"
            )
        ),
    ]
    if overlay.fade_in_seconds or overlay.fade_out_seconds:
        fade_in = overlay.fade_in_seconds
        fade_out = overlay.fade_out_seconds
        start = _number(overlay.start_seconds)
        end = _number(overlay.end_seconds)
        if fade_in and fade_out:
            alpha = (
                f"if(lt(t,{start}+{_number(fade_in)}),"
                f"max(0,(t-{start})/{_number(fade_in)}),"
                f"if(gt(t,{end}-{_number(fade_out)}),"
                f"max(0,({end}-t)/{_number(fade_out)}),1))"
            )
        elif fade_in:
            alpha = (
                f"if(lt(t,{start}+{_number(fade_in)}),"
                f"max(0,(t-{start})/{_number(fade_in)}),1)"
            )
        else:
            alpha = (
                f"if(gt(t,{end}-{_number(fade_out)}),"
                f"max(0,({end}-t)/{_number(fade_out)}),1)"
            )
        options.append(f"alpha='{alpha}'")
    font_file = resolve_font_file(overlay.font_family)
    if font_file:
        options.append(f"fontfile={_escape_drawtext_font_file(font_file)}")
    else:
        fallback_family = overlay.font_family or "Sans"
        options.append(f"font={_escape_drawtext(fallback_family)}")
    blur_effects = [
        effect for effect in active_text_effects if effect.effect == "soft-blur"
    ]
    blur_strength = min(1.0, sum(effect.intensity for effect in blur_effects))
    blur_radius = max((effect.radius for effect in blur_effects), default=0.0)
    border_width = overlay.outline_width
    if border_width:
        options.extend(
            [
                f"borderw={border_width}",
                (
                    f"bordercolor={overlay.outline_color}"
                ),
            ]
        )
    shadow_layers = [
        effect for effect in active_text_effects if effect.effect == "drop-shadow"
    ]
    shadow_effect = min(1.0, sum(effect.intensity for effect in shadow_layers))
    shadow_radius = max((effect.radius for effect in shadow_layers), default=0.0)
    shadow_x = max(overlay.shadow_x, round(5 * shadow_effect))
    shadow_y = max(overlay.shadow_y, round(5 * shadow_effect))
    if (shadow_x or shadow_y) and not (shadow_effect > 0 and shadow_radius > 0):
        shadow_opacity = max(
            0.65 if overlay.shadow_x or overlay.shadow_y else 0.0,
            0.7 * shadow_effect,
        )
        options.extend(
            [
                f"shadowx={shadow_x}",
                f"shadowy={shadow_y}",
                f"shadowcolor={overlay.shadow_color}@{_number(shadow_opacity)}",
            ]
        )
    if overlay.box_enabled:
        options.extend(
            [
                "box=1",
                f"boxcolor={overlay.box_color}@{_number(overlay.box_opacity)}",
                f"boxborderw={overlay.box_padding}",
            ]
        )
    output_label = output_label or (
        f"vtext{index}" if draw_sharp_text else f"tglowonly{index}"
    )
    source_label = input_label
    filters = []
    if include_glow and shadow_effect > 0 and shadow_radius > 0:
        shadow_suffix = output_label or str(index)
        shadow_base = f"tshadowbase{shadow_suffix}"
        shadow_text = f"tshadowtext{shadow_suffix}"
        shadow_blurred = f"tshadowblur{shadow_suffix}"
        shadow_output = f"tshadowoverlay{shadow_suffix}"
        shadow_color = overlay.shadow_color.strip()
        if shadow_color.startswith("#"):
            shadow_color = f"0x{shadow_color[1:]}"
        shadow_timeline = replace(
            timeline,
            text_effect_layers=[
                effect for effect in active_text_effects if effect.effect == "wobble"
            ],
        )
        shadow_overlay = replace(
            overlay,
            x=min(1.0, max(0.0, overlay.x + shadow_x / max(content_width, 1))),
            y=min(1.0, max(0.0, overlay.y + shadow_y / max(content_height, 1))),
            color=overlay.shadow_color,
            opacity=overlay.opacity * shadow_effect,
            shadow_x=0,
            shadow_y=0,
            outline_width=0,
            box_enabled=False,
            background_enabled=False,
        )
        static_shadow = cache_static_hooks and _static_full_length_text(
            overlay, timeline, timeline.duration_seconds,
        ) and enable_expression is None
        first_frame = ",trim=end_frame=1" if static_shadow else ""
        hold = f",{_hold_frame(timeline.duration_seconds)}" if static_shadow else ""
        filters.append(
            f"color=c={shadow_color}@0.0:s={timeline.width}x{timeline.height}:"
            f"r={_number(timeline.frame_rate)}:d={_number(timeline.duration_seconds)},"
            f"format=rgba{first_frame}[{shadow_base}]"
        )
        filters.append(
            _text_overlay_filter(
                shadow_overlay,
                index,
                shadow_timeline,
                shadow_base,
                text=text,
                text_file_path=text_file_path,
                enable_expression=enable_expression,
                output_label=shadow_text,
                include_glow=False,
            )
        )
        filters.append(
            f"[{shadow_text}]gblur=sigma={_number(shadow_radius)}:steps=2:planes=8{hold}"
            f"[{shadow_blurred}]"
        )
        filters.append(
            f"[{source_label}][{shadow_blurred}]"
            f"overlay=eof_action=pass:shortest=1[{shadow_output}]"
        )
        source_label = shadow_output
    if include_glow and include_soft_blur and blur_strength > 0 and blur_radius > 0:
        glow_suffix = output_label or str(index)
        glow_base = f"tglowbase{glow_suffix}"
        glow_text = f"tglowtext{glow_suffix}"
        glow_blurred = f"tglowblur{glow_suffix}"
        glow_output = (
            f"tglowoverlay{glow_suffix}" if draw_sharp_text else output_label
        )
        glow_color = overlay.color.strip()
        if glow_color.startswith("#"):
            glow_color = f"0x{glow_color[1:]}"
        glow_timeline = replace(
            timeline,
            text_effect_layers=[
                effect for effect in active_text_effects
                if effect.effect == "wobble"
            ],
        )
        glow_overlay = replace(
            overlay,
            opacity=overlay.opacity * blur_strength,
            outline_width=0,
            shadow_x=0,
            shadow_y=0,
            box_enabled=False,
            background_enabled=False,
        )
        filters.append(
            f"color=c={glow_color}@0.0:s={timeline.width}x{timeline.height}:"
            f"r={_number(timeline.frame_rate)}:d={_number(timeline.duration_seconds)},"
            f"format=rgba[{glow_base}]"
        )
        filters.append(
            _text_overlay_filter(
                glow_overlay,
                index,
                glow_timeline,
                glow_base,
                text=text,
                text_file_path=text_file_path,
                enable_expression=enable_expression,
                output_label=glow_text,
                include_glow=False,
            )
        )
        filters.append(
            f"[{glow_text}]gblur=sigma={_number(blur_radius)}:steps=2[{glow_blurred}]"
        )
        filters.append(
            f"[{source_label}][{glow_blurred}]"
            f"overlay=eof_action=pass:shortest=1[{glow_output}]"
        )
        source_label = glow_output
    if not draw_sharp_text:
        return ";".join(filters)
    if overlay.background_enabled:
        background_label = f"vbg{output_label}" if enable_expression else f"vbg{index}"
        background_color = overlay.background_color.strip()
        if background_color.startswith("#"):
            background_color = f"0x{background_color[1:]}"
        filters.append(
            f"[{source_label}]drawbox=x=0:y=0:w=iw:h=ih:"
            f"color={background_color}@{_number(overlay.background_opacity)}:"
            f"t=fill:enable='{enable_expression or f'between(t,{start},{end})'}'"
            f"[{background_label}]"
        )
        source_label = background_label
    filters.append(
        f"[{source_label}]drawtext={':'.join(options)}[{output_label}]"
    )
    return ";".join(filters)



def _append_shared_text_glow(
    filters: list[str],
    timeline: Timeline,
    video_label: str,
    duration: float,
    text_file_paths: Mapping[tuple[int, int | None], str] | None,
    *, hook_scope: bool = False, cache_static_hooks: bool = True,
) -> tuple[list[str], str]:
    """Blur a combined glyph mask once per text color, not once per overlay."""
    prefix = "hook" if hook_scope else ""
    blur_effects = [
        effect for effect in timeline.text_effect_layers
        if effect.enabled and effect.intensity > 0
        and effect.effect == "soft-blur" and effect.radius > 0
    ]
    overlays = [
        (index, overlay)
        for index, overlay in enumerate(timeline.text_overlays)
        if overlay.text and overlay.overlay_id.startswith(HOOK_OVERLAY_PREFIX) == hook_scope
    ]
    if not blur_effects or not overlays:
        return filters, video_label

    strength = min(1.0, sum(effect.intensity for effect in blur_effects))
    radius = max(effect.radius for effect in blur_effects)
    grouped: dict[str, list[tuple[int, TextOverlay]]] = {}
    for index, overlay in overlays:
        grouped.setdefault(overlay.color, []).append((index, overlay))

    mask_timeline = replace(
        timeline,
        text_effect_layers=[
            effect for effect in timeline.text_effect_layers
            if effect.enabled and effect.intensity > 0 and effect.effect == "wobble"
        ],
    )

    for group_index, (text_color, group_overlays) in enumerate(grouped.items()):
        current_mask = f"{prefix}tglowmaskbase{group_index}"
        static_mask = cache_static_hooks and len(group_overlays) == 1 and _static_full_length_text(
            group_overlays[0][1], timeline, duration,
        )
        first_frame = ",trim=end_frame=1" if static_mask else ""
        filters.append(
            f"color=c=black@0.0:s={timeline.width}x{timeline.height}:"
            f"r={_number(timeline.frame_rate)}:d={_number(duration)},"
            f"format=rgba{first_frame}[{current_mask}]"
        )

        for index, overlay in group_overlays:
            mask_overlay = replace(
                overlay,
                color="#FFFFFF",
                outline_width=0,
                shadow_x=0,
                shadow_y=0,
                box_enabled=False,
                background_enabled=False,
            )
            if overlay.animation_in == "typewriter":
                character_count = len(overlay.text)
                reveal_duration = overlay.animation_in_seconds
                for character_index in range(character_count):
                    step_start = (
                        overlay.start_seconds
                        + reveal_duration * character_index / character_count
                    )
                    step_end = (
                        overlay.start_seconds
                        + reveal_duration * (character_index + 1) / character_count
                        if character_index < character_count - 1
                        else overlay.end_seconds
                    )
                    enable = (
                        f"gte(t,{_number(step_start)})*"
                        f"lt(t,{_number(step_end)})"
                        if character_index < character_count - 1
                        else (
                            f"gte(t,{_number(step_start)})*"
                            f"lte(t,{_number(overlay.end_seconds)})"
                        )
                    )
                    text_path = (text_file_paths or {}).get((index, character_index))
                    next_mask = f"{prefix}tglowmasktype{group_index}_{index}_{character_index}"
                    filters.append(
                        _text_overlay_filter(
                            mask_overlay,
                            index,
                            mask_timeline,
                            current_mask,
                            text=overlay.text[: character_index + 1],
                            text_file_path=text_path,
                            enable_expression=enable,
                            output_label=next_mask,
                            include_glow=False,
                        )
                    )
                    current_mask = next_mask
            else:
                text_path = (text_file_paths or {}).get((index, None))
                next_mask = f"{prefix}tglowmasktext{group_index}_{index}"
                filters.append(
                    _text_overlay_filter(
                        mask_overlay,
                        index,
                        mask_timeline,
                        current_mask,
                        text_file_path=text_path,
                        output_label=next_mask,
                        include_glow=False,
                    )
                )
                current_mask = next_mask

        blurred_mask = f"{prefix}tglowmaskblur{group_index}"
        has_inversion = any(
            effect.enabled and effect.intensity > 0
            and effect.effect in {"invert-colors", "invert-brightness"}
            for effect in timeline.text_effect_layers
        )
        if has_inversion:
            # Keep the glow outside the sharp glyphs so its color cannot
            # obscure the sampled inverted footage.
            sharp_mask = f"{prefix}tglowsharp{group_index}"
            blur_input = f"{prefix}tglowblurinput{group_index}"
            blur_raw = f"{prefix}tglowblurraw{group_index}"
            filters.append(
                f"[{current_mask}]alphaextract,split=2"
                f"[{sharp_mask}][{blur_input}]"
            )
            filters.append(
                f"[{blur_input}]gblur=sigma={_number(radius)}:steps=2,"
                f"lut=y='val*{_number(strength)}'[{blur_raw}]"
            )
            if static_mask:
                filters.append(
                    f"[{blur_raw}][{sharp_mask}]"
                    f"blend=all_expr='A*(255-B)/255'[{blurred_mask}]"
                )
            else:
                inverse_mask = f"{prefix}tglowinverse{group_index}"
                # The expression A*(255-B)/255 was interpreted for every pixel
                # of every frame. Invert the mask with a lookup table and use the
                # native integer multiply blend instead (the same mask operation).
                filters.append(f"[{sharp_mask}]lut=y='255-val'[{inverse_mask}]")
                filters.append(
                    f"[{blur_raw}][{inverse_mask}]"
                    f"blend=all_mode=multiply[{blurred_mask}]"
                )
        else:
            filters.append(
                f"[{current_mask}]alphaextract,"
                f"gblur=sigma={_number(radius)}:steps=2,"
                f"lut=y='val*{_number(strength)}'[{blurred_mask}]"
            )

        if static_mask:
            held_mask = f"{prefix}tglowheld{group_index}"
            filters.append(f"[{blurred_mask}]{_hold_frame(duration)}[{held_mask}]")
            blurred_mask = held_mask

        color = text_color.strip()
        if color.startswith("#"):
            color = f"0x{color[1:]}"
        color_source = f"{prefix}tglowcolor{group_index}"
        glow_rgba = f"{prefix}tglowrgba{group_index}"
        glow_output = f"{prefix}tglowoutput{group_index}"
        filters.append(
            f"color=c={color}:s={timeline.width}x{timeline.height}:"
            f"r={_number(timeline.frame_rate)}:d={_number(duration)},"
            f"format=rgba[{color_source}]"
        )
        filters.append(
            f"[{color_source}][{blurred_mask}]alphamerge[{glow_rgba}]"
        )
        filters.append(
            f"[{video_label}][{glow_rgba}]"
            f"overlay=eof_action=pass:shortest=1[{glow_output}]"
        )
        video_label = glow_output

    return filters, video_label


def _validate_timeline(timeline: Timeline) -> tuple[float, AudioTrack | None]:
    if not isinstance(timeline, Timeline):
        raise FFmpegRenderError("timeline must be a Timeline instance.")
    transition = timeline.transition_duration_seconds
    if (
        isinstance(transition, bool)
        or not isinstance(transition, (int, float))
        or not math.isfinite(transition)
        or transition < 0
    ):
        raise FFmpegRenderError(
            "transition_duration_seconds must be finite and non-negative."
        )
    for name, value, minimum, maximum in (
        ("color_brightness", timeline.color_brightness, -1.0, 1.0),
        ("color_contrast", timeline.color_contrast, 0.0, 2.0),
        ("color_saturation", timeline.color_saturation, 0.0, 3.0),
        ("color_gamma", timeline.color_gamma, 0.1, 10.0),
        ("blur_sigma", timeline.blur_sigma, 0.0, 10.0),
        ("grain_strength", timeline.grain_strength, 0.0, 100.0),
    ):
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or not minimum <= value <= maximum
        ):
            raise FFmpegRenderError(
                f"{name} must be finite and between {minimum:g} and {maximum:g}."
            )
    if not timeline.items:
        raise FFmpegRenderError("Cannot render a timeline without visual items.")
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

    for overlay in timeline.text_overlays:
        if overlay.end_seconds > cursor + 1e-6:
            raise FFmpegRenderError(
                "Text overlays must end within the visual timeline duration."
            )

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


def _visual_filter(
    item: TimelineItem,
    index: int,
    timeline: Timeline,
    motion_curve: ImageMotionCurve | None = None,
    effect_curve: VisualEffectCurve | None = None,
    brightness_amount: float = 0.08,
    saturation_amount: float = 0.20,
    render_duration_seconds: float | None = None,
    source_label: str | None = None,
    output_frame_count: int | None = None,
) -> str:
    width = timeline.width
    height = timeline.height
    render_duration = (
        item.duration_seconds
        if render_duration_seconds is None
        else render_duration_seconds
    )
    frame_rate = _number(timeline.frame_rate)
    source_label = source_label or f"src{index}"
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
    if item.kind is TimelineItemKind.IMAGE and item.image_motion != "static":
        # Interpolate across this image's actual output frame count so the
        # motion reaches its full scale regardless of segment duration.
        frame_count = max(1, round(render_duration * timeline.frame_rate) - 1)
        progress = f"min(on/{frame_count},1)"
        intensity = (
            f"({_motion_intensity_expression(motion_curve, timeline.frame_rate, frame_count)})"
            if motion_curve is not None
            else "1"
        )
        motion_progress = (
            f"({progress}*{intensity})" if motion_curve is not None else progress
        )
        if item.image_motion == "zoom-in":
            zoom = f"1+0.22*{motion_progress}"
            x_position = "iw/2-(iw/zoom/2)"
            y_position = "ih/2-(ih/zoom/2)"
        elif item.image_motion == "zoom-out":
            zoom = f"1.22-0.22*{motion_progress}"
            x_position = "iw/2-(iw/zoom/2)"
            y_position = "ih/2-(ih/zoom/2)"
        else:
            # Pan across a 22% zoomed frame so the viewport has room to move
            # while retaining the same output dimensions throughout the clip.
            zoom = "1.22"
            horizontal_travel = "(iw-iw/zoom)"
            vertical_travel = "(ih-ih/zoom)"
            if item.image_motion == "pan-left":
                x_position = f"{horizontal_travel}*(1-{motion_progress})"
                y_position = "ih/2-(ih/zoom/2)"
            elif item.image_motion == "pan-right":
                x_position = f"{horizontal_travel}*{motion_progress}"
                y_position = "ih/2-(ih/zoom/2)"
            elif item.image_motion == "pan-up":
                x_position = "iw/2-(iw/zoom/2)"
                y_position = f"{vertical_travel}*(1-{motion_progress})"
            else:
                x_position = "iw/2-(iw/zoom/2)"
                y_position = f"{vertical_travel}*{motion_progress}"
        motion = (
            f"zoompan=z='{zoom}':"
            f"x='{x_position}':y='{y_position}':"
            f"d=1:s={width}x{height}:fps={frame_rate}"
        )
        filters = [
            f"[{source_label}]{fit},setsar=1,{motion},"
            "format=yuv420p,setpts=PTS-STARTPTS"
        ]
    else:
        filters = [
            f"[{source_label}]{fit},setsar=1,fps={frame_rate},"
            "format=yuv420p,setpts=PTS-STARTPTS"
        ]
    if effect_curve is not None:
        frame_count = max(1, round(render_duration * timeline.frame_rate) - 1)
        intensity = _motion_intensity_expression(
            effect_curve,
            timeline.frame_rate,
            frame_count,
            frame_variable="n",
        )
        filters[0] = filters[0].replace(
            ",setpts=PTS-STARTPTS",
            (
                ",eq=brightness='"
                + _number(brightness_amount)
                + "*("
                + intensity
                + ")':saturation='1+"
                + _number(saturation_amount)
                + "*("
                + intensity
                + ")':eval=frame,setpts=PTS-STARTPTS"
            ),
        )
    if item.fade_in_seconds > 0:
        filters.append(f"fade=t=in:st=0:d={_number(item.fade_in_seconds)}")
    if item.fade_out_seconds > 0:
        fade_start = render_duration - item.fade_out_seconds
        filters.append(
            f"fade=t=out:st={_number(fade_start)}:"
            f"d={_number(item.fade_out_seconds)}"
        )
    if output_frame_count is not None:
        # A video may end between output frames. Keep the allocated frame count
        # exact so that short cuts cannot shift subsequent lyrics and hooks.
        filters.append(f"trim=end_frame={output_frame_count}")
    return ",".join(filters) + ",settb=AVTB" + f"[v{index}]"

def _visual_effect_filter(layer) -> str:
    """Compile one validated effect layer into a lightweight FFmpeg filter."""
    strength = layer.intensity
    if layer.effect == "grain":
        amount = 40.0 * strength
        return (
            f"noise=alls={_number(amount)}:allf=t+u:all_seed={layer.seed}"
        )
    if layer.effect == "vignette":
        angle = 0.25 + (math.pi / 4.0) * strength
        return f"vignette=angle={_number(angle)}"
    if layer.effect == "scanlines":
        opacity = 0.24 * strength
        return f"drawgrid=w=iw:h=4:t=1:c=black@{_number(opacity)}"
    if layer.effect == "chromatic-aberration":
        offset = max(1, round(8 * strength))
        return f"rgbashift=rh={offset}:bh=-{offset}"
    if layer.effect == "glitch":
        offset = max(1, round(18 * strength))
        noise = _number(28 * strength)
        return (
            f"rgbashift=rh={offset}:bh=-{offset},"
            f"noise=alls={noise}:allf=t+u:all_seed={layer.seed}"
        )
    if layer.effect == "lens-flare":
        opacity = _number(0.55 * strength)
        beam_opacity = _number(0.22 * strength)
        return (
            f"drawbox=x=iw*0.08:y=ih/2-1:w=iw*0.84:h=2:"
            f"color=white@{beam_opacity}:t=fill,"
            f"drawbox=x=iw/2-1:y=ih*0.2:w=2:h=ih*0.6:"
            f"color=white@{beam_opacity}:t=fill,"
            f"drawbox=x=iw/2-8:y=ih/2-8:w=16:h=16:"
            f"color=white@{opacity}:t=fill"
        )
    raise FFmpegRenderError(f"Unsupported visual effect layer: {layer.effect!r}.")


def _apply_visual_effect_scope(
    filters: list[str], timeline: Timeline, video_label: str, scope: str
) -> tuple[list[str], str]:
    """Append enabled effects for one composition scope in their saved order."""
    layers = [
        layer for layer in timeline.visual_effect_layers
        if layer.enabled and layer.scope == scope and layer.intensity > 0
    ]
    if not layers:
        return filters, video_label
    output_label = "veffects_footage" if scope == "footage" else "veffects_composition"
    chain = ",".join(_visual_effect_filter(layer) for layer in layers)
    filters.append(f"[{video_label}]{chain}[{output_label}]")
    return filters, output_label


def _create_text_overlay_files(
    timeline: Timeline, directory: Path
) -> dict[tuple[int, int | None], str]:
    """Write renderer-ready UTF-8 text files, including real justified layout."""
    from aesthetic_studio.text.lyric_overlays import _fit_lyric_text

    paths: dict[tuple[int, int | None], str] = {}
    for index, overlay in enumerate(timeline.text_overlays):
        if not overlay.text:
            continue

        def render_text(value: str, *, current_overlay=overlay) -> str:
            if is_hook_overlay(current_overlay):
                return hook_text_layout(
                    current_overlay, timeline.width, timeline.height, text=value,
                )[1]
            if current_overlay.alignment != "justify" or not value.strip():
                return value
            font_file = resolve_font_file(current_overlay.font_family)
            paragraphs = value.splitlines() or [value]
            return "\n".join(
                _fit_lyric_text(
                    paragraph,
                    frame_width=timeline.width,
                    font_size=current_overlay.resolved_font_size(
                        timeline.width, timeline.height
                    ),
                    margin_left=current_overlay.margin_left,
                    margin_right=current_overlay.margin_right,
                    alignment="justify",
                    font_file=font_file,
                )
                for paragraph in paragraphs
            )

        if overlay.animation_in == "typewriter":
            for character_index in range(len(overlay.text)):
                value = render_text(overlay.text[: character_index + 1])
                path = directory / f"overlay-{index:04d}-prefix-{character_index:04d}.txt"
                path.write_bytes(value.encode("utf-8"))
                paths[(index, character_index)] = str(path)
        else:
            path = directory / f"overlay-{index:04d}.txt"
            path.write_bytes(render_text(overlay.text).encode("utf-8"))
            paths[(index, None)] = str(path)
    return paths


def _typewriter_steps(overlay: TextOverlay):
    """Yield the exclusive reveal intervals, with the final prefix held to the end."""
    count = len(overlay.text)
    for index in range(count):
        start = overlay.start_seconds + overlay.animation_in_seconds * index / count
        if index < count - 1:
            end = overlay.start_seconds + overlay.animation_in_seconds * (index + 1) / count
            enable = f"gte(t,{_number(start)})*lt(t,{_number(end)})"
        else:
            enable = f"gte(t,{_number(start)})*lte(t,{_number(overlay.end_seconds)})"
        yield index, enable


def _append_typewriter_shadow(
    filters: list[str], overlay: TextOverlay, index: int, timeline: Timeline,
    video_label: str, duration: float,
    text_file_paths: Mapping[tuple[int, int | None], str] | None,
) -> tuple[str, Timeline]:
    """Draw all prefixes onto one shadow stream and blur that stream once."""
    shadows = [
        effect for effect in timeline.text_effect_layers
        if effect.enabled and effect.intensity > 0 and effect.effect == "drop-shadow"
    ]
    strength = min(1.0, sum(effect.intensity for effect in shadows))
    radius = max((effect.radius for effect in shadows), default=0.0)
    if not strength or not radius:
        return video_label, timeline

    width = timeline.width * (1 - overlay.margin_left - overlay.margin_right)
    height = timeline.height * (1 - overlay.margin_top - overlay.margin_bottom)
    shadow = replace(
        overlay,
        x=min(1.0, max(0.0, overlay.x + max(overlay.shadow_x, round(5 * strength)) / width)),
        y=min(1.0, max(0.0, overlay.y + max(overlay.shadow_y, round(5 * strength)) / height)),
        color=overlay.shadow_color, opacity=overlay.opacity * strength,
        shadow_x=0, shadow_y=0, outline_width=0, box_enabled=False, background_enabled=False,
    )
    shadow_timeline = replace(
        timeline, text_effect_layers=[
            effect for effect in timeline.text_effect_layers if effect.effect == "wobble"
        ],
    )
    current = f"twshadowbase{index}"
    color = overlay.shadow_color
    if color.startswith("#"):
        color = f"0x{color[1:]}"
    filters.append(
        f"color=c={color}@0.0:s={timeline.width}x{timeline.height}:"
        f"r={_number(timeline.frame_rate)}:d={_number(duration)},format=rgba[{current}]"
    )
    for character, enable in _typewriter_steps(overlay):
        label = f"twshadowtext{index}_{character}"
        filters.append(_text_overlay_filter(
            shadow, index, shadow_timeline, current,
            text=overlay.text[:character + 1],
            text_file_path=(text_file_paths or {}).get((index, character)),
            enable_expression=enable, output_label=label, include_glow=False,
        ))
        current = label
    blurred = f"twshadowblur{index}"
    output = f"twshadowout{index}"
    filters.extend([
        f"[{current}]gblur=sigma={_number(radius)}:steps=2:planes=8[{blurred}]",
        f"[{video_label}][{blurred}]overlay=eof_action=pass:shortest=1[{output}]",
    ])
    sharp_timeline = replace(
        timeline, text_effect_layers=[
            effect for effect in timeline.text_effect_layers if effect.effect != "drop-shadow"
        ],
    )
    return output, sharp_timeline


def _append_text_scope(
    filters: list[str], timeline: Timeline, video_label: str, duration: float,
    text_file_paths: Mapping[tuple[int, int | None], str] | None,
    *, hook_scope: bool = False, cache_static_hooks: bool = True,
) -> tuple[list[str], str]:
    """Compose one text group, isolating masks and effect settings from the other."""
    prefix = "hook" if hook_scope else ""
    inversion_effects = [
        effect for effect in timeline.text_effect_layers
        if effect.enabled and effect.intensity > 0
        and effect.effect in {"invert-colors", "invert-brightness"}
    ]
    has_inversion = bool(inversion_effects and any(
        overlay.text and overlay.overlay_id.startswith(HOOK_OVERLAY_PREFIX) == hook_scope
        for overlay in timeline.text_overlays
    ))

    if has_inversion:
        # Accumulate all timed glyphs into one mask before touching the footage.
        # This keeps inversion cost independent of the number of lyric overlays.
        mask_timeline = replace(
            timeline,
            text_effect_layers=[
                effect for effect in timeline.text_effect_layers
                if effect.enabled and effect.intensity > 0 and effect.effect == "wobble"
            ],
        )
        current_mask = f"{prefix}tinvertmaskbase"
        scoped_overlays = [
            overlay for overlay in timeline.text_overlays
            if overlay.text and is_hook_overlay(overlay) == hook_scope
        ]
        static_mask = cache_static_hooks and len(scoped_overlays) == 1 and _static_full_length_text(
            scoped_overlays[0], timeline, duration,
        )
        first_frame = ",trim=end_frame=1" if static_mask else ""
        filters.append(
            f"color=c=black:s={timeline.width}x{timeline.height}:"
            f"r={_number(timeline.frame_rate)}:d={_number(duration)},"
            f"format=yuv420p{first_frame}[{current_mask}]"
        )
        for index, overlay in enumerate(timeline.text_overlays):
            if not overlay.text or overlay.overlay_id.startswith(HOOK_OVERLAY_PREFIX) != hook_scope:
                continue
            mask_overlay = replace(
                overlay,
                color="#FFFFFF",
                opacity=1.0,
                outline_width=0,
                shadow_x=0,
                shadow_y=0,
                box_enabled=False,
                background_enabled=False,
            )
            if overlay.animation_in == "typewriter":
                character_count = len(overlay.text)
                reveal_duration = overlay.animation_in_seconds
                for character_index in range(character_count):
                    step_start = (
                        overlay.start_seconds
                        + reveal_duration * character_index / character_count
                    )
                    step_end = (
                        overlay.start_seconds
                        + reveal_duration * (character_index + 1) / character_count
                        if character_index < character_count - 1
                        else overlay.end_seconds
                    )
                    enable = (
                        f"gte(t,{_number(step_start)})*"
                        f"lt(t,{_number(step_end)})"
                        if character_index < character_count - 1
                        else (
                            f"gte(t,{_number(step_start)})*"
                            f"lte(t,{_number(overlay.end_seconds)})"
                        )
                    )
                    text_path = (text_file_paths or {}).get((index, character_index))
                    next_mask = f"{prefix}tinvertmasktype{index}_{character_index}"
                    filters.append(
                        _text_overlay_filter(
                            mask_overlay, index, mask_timeline, current_mask,
                            text=overlay.text[: character_index + 1],
                            text_file_path=text_path,
                            enable_expression=enable,
                            output_label=next_mask,
                            include_glow=False,
                        )
                    )
                    current_mask = next_mask
            else:
                text_path = (text_file_paths or {}).get((index, None))
                next_mask = f"{prefix}tinvertmasktext{index}"
                filters.append(
                    _text_overlay_filter(
                        mask_overlay, index, mask_timeline, current_mask,
                        text_file_path=text_path,
                        output_label=next_mask,
                        include_glow=False,
                    )
                )
                current_mask = next_mask

        if static_mask:
            held_mask = f"{prefix}tinvertheld"
            filters.append(f"[{current_mask}]{_hold_frame(duration)}[{held_mask}]")
            current_mask = held_mask
        mask_inputs = [current_mask]
        if len(inversion_effects) > 1:
            mask_inputs = [
                f"{prefix}tinvertmask{effect_index}"
                for effect_index in range(len(inversion_effects))
            ]
            split_outputs = "".join(f"[{label}]" for label in mask_inputs)
            filters.append(f"[{current_mask}]split={len(mask_inputs)}{split_outputs}")

        for effect_index, effect in enumerate(inversion_effects):
            base_label = f"{prefix}tinvertbase{effect_index}"
            inverted_label = f"{prefix}tinverted{effect_index}"
            mask_label = f"{prefix}tinvertmasklut{effect_index}"
            output_label = f"{prefix}vtextinvert{effect_index}"
            filters.append(
                f"[{video_label}]split=2[{base_label}][{inverted_label}]"
            )
            negate_options = (
                "format=yuv420p,lutyuv=y='maxval-val'"
                if effect.effect == "invert-brightness" else "negate"
            )
            filters.append(f"[{inverted_label}]{negate_options}[{inverted_label}n]")
            filters.append(
                f"[{mask_inputs[effect_index]}]format=yuv420p,"
                f"lut=y='val*{_number(effect.intensity)}'[{mask_label}]"
            )
            filters.append(
                f"[{base_label}][{inverted_label}n][{mask_label}]"
                f"maskedmerge[{output_label}]"
            )
            video_label = output_label

    filters, video_label = _append_shared_text_glow(
        filters, timeline, video_label, duration, text_file_paths, hook_scope=hook_scope,
        cache_static_hooks=cache_static_hooks,
    )

    if has_inversion:
        # Inversion replaces the glyph color with the sampled inverted footage;
        # do not draw a second, normally colored copy of the text.
        shadow_layers = [
            effect for effect in timeline.text_effect_layers
            if effect.enabled and effect.intensity > 0
            and effect.effect == "drop-shadow" and effect.radius > 0
        ]
        if shadow_layers:
            for index, overlay in enumerate(timeline.text_overlays):
                if (not overlay.text
                        or overlay.overlay_id.startswith(HOOK_OVERLAY_PREFIX) != hook_scope):
                    continue
                text_path = (text_file_paths or {}).get((index, None))
                if overlay.animation_in == "typewriter":
                    video_label, _ = _append_typewriter_shadow(
                        filters, overlay, index, timeline, video_label, duration, text_file_paths,
                    )
                else:
                    shadow_label = f"vtextshadow{index}"
                    shadow_graph = _text_overlay_filter(
                        overlay,
                        index,
                        timeline,
                        video_label,
                        text_file_path=text_path,
                        output_label=shadow_label,
                        include_soft_blur=False,
                        draw_sharp_text=False,
                        cache_static_hooks=cache_static_hooks,
                    )
                    if shadow_graph:
                        filters.append(shadow_graph)
                        video_label = f"tshadowoverlay{shadow_label}"
    else:
        for index, overlay in enumerate(timeline.text_overlays):
            if not overlay.text or overlay.overlay_id.startswith(HOOK_OVERLAY_PREFIX) != hook_scope:
                continue
            if overlay.animation_in != "typewriter":
                text_path = (text_file_paths or {}).get((index, None))
                filters.append(
                    _text_overlay_filter(
                        overlay,
                        index,
                        timeline,
                        video_label,
                        text_file_path=text_path,
                        include_soft_blur=False,
                        cache_static_hooks=cache_static_hooks,
                    )
                )
                video_label = f"vtext{index}"
                continue

            video_label, sharp_timeline = _append_typewriter_shadow(
                filters, overlay, index, timeline, video_label, duration, text_file_paths,
            )
            # One canvas per layer, rather than one frame-sized branch per character.
            # Only one timed prefix is active for each frame.
            current = f"twbase{index}"
            filters.append(
                f"color=c=black@0.0:s={timeline.width}x{timeline.height}:"
                f"r={_number(timeline.frame_rate)}:d={_number(duration)},format=rgba[{current}]"
            )
            sharp = overlay
            if sharp_timeline is not timeline:
                sharp = replace(overlay, shadow_x=0, shadow_y=0)
            for character_index, enable in _typewriter_steps(overlay):
                text_label = f"twtext{index}_{character_index}"
                filters.append(
                    _text_overlay_filter(
                        sharp, index, sharp_timeline, current,
                        text=overlay.text[:character_index + 1],
                        text_file_path=(text_file_paths or {}).get((index, character_index)),
                        enable_expression=enable, output_label=text_label,
                        include_soft_blur=False,
                    )
                )
                current = text_label
            next_label = f"vtype{index}"
            filters.append(
                f"[{video_label}][{current}]"
                f"overlay=eof_action=pass:shortest=1[{next_label}]"
            )
            video_label = next_label

    return filters, video_label


def build_ffmpeg_command(
    timeline: Timeline,
    output_path: str | Path,
    *,
    ffmpeg_path: str | None = None,
    image_motion_curves: Mapping[str, ImageMotionCurve] | None = None,
    visual_effect_curves: Mapping[str, VisualEffectCurve] | None = None,
    brightness_amount: float = 0.08,
    saturation_amount: float = 0.20,
    text_file_paths: Mapping[tuple[int, int | None], str] | None = None,
    thread_budget: int | None = None,
    cache_static_hooks: bool = True,
) -> FFmpegCommand:
    """Build an FFmpeg command for contiguous image/video items and one soundtrack.

    Visual items may fade from/to black or crossfade without changing timeline duration.
    Incoming items receive a transition-length source handle; project duration and
    soundtrack timing remain unchanged. Source-video audio is never mapped.
    """
    duration, soundtrack = _validate_timeline(timeline)
    for name, value, maximum in (
        ("brightness_amount", brightness_amount, 0.2),
        ("saturation_amount", saturation_amount, 1.0),
    ):
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or not 0 <= value <= maximum
        ):
            raise FFmpegRenderError(
                f"{name} must be finite and between 0 and {maximum:g}."
            )
    motion_curves = _validate_image_motion_curves(timeline, image_motion_curves)
    effect_curves = _validate_visual_effect_curves(timeline, visual_effect_curves)
    executable = ffmpeg_path or shutil.which("ffmpeg")
    if not executable:
        raise FFmpegRenderError(
            "FFmpeg was not found. Install FFmpeg and ensure ffmpeg is available on PATH."
        )

    destination = Path(output_path).expanduser().resolve()
    if any(Path(item.source_path).expanduser().resolve() == destination for item in timeline.items):
        raise FFmpegRenderError("The output path must not overwrite a visual source file.")
    if soundtrack and Path(soundtrack.source_path).expanduser().resolve() == destination:
        raise FFmpegRenderError("The output path must not overwrite the soundtrack source.")
    if destination.suffix.lower() != ".mp4":
        raise FFmpegRenderError("The output file must use the .mp4 extension.")

    arguments = [str(executable), "-hide_banner", "-y"]
    if thread_budget is not None:
        if (
            isinstance(thread_budget, bool) or not isinstance(thread_budget, int)
            or thread_budget < 1
        ):
            raise FFmpegRenderError("thread_budget must be a positive integer.")
        arguments.extend(["-filter_complex_threads", str(thread_budget)])
    decoder_threads = min(thread_budget, 2) if thread_budget is not None else None
    decoder_args = ["-threads", str(decoder_threads)] if decoder_threads is not None else []
    transition_durations = [0.0]
    for index in range(1, len(timeline.items)):
        transition_durations.append(
            min(
                timeline.transition_duration_seconds,
                timeline.items[index - 1].duration_seconds / 2,
                timeline.items[index].duration_seconds / 2,
            )
        )
    render_durations = [
        item.duration_seconds + transition_durations[index]
        for index, item in enumerate(timeline.items)
    ]

    # Keep the efficient demuxer-level input path for ordinary projects. Use
    # movie/amovie filters only when many sources or long paths could approach
    # Windows' CreateProcess command-line limit.
    source_paths = [
        str(Path(item.source_path).expanduser().resolve())
        for item in timeline.items
    ]
    if soundtrack is not None:
        source_paths.append(
            str(Path(soundtrack.source_path).expanduser().resolve())
        )
    estimated_input_command_length = (
        len(str(executable))
        + len(str(destination))
        + 512
        + sum(len(path) + 96 for path in source_paths)
    )
    use_movie_sources = (
        estimated_input_command_length >= _MAX_DIRECT_INPUT_COMMAND_LENGTH
    )

    visual_items = timeline.items
    frame_counts: list[int] | None = None
    if use_movie_sources and timeline.transition_duration_seconds == 0:
        # Quantize cumulative cut boundaries, not independent clip lengths:
        # otherwise rounding hundreds of sub-second clips accumulates drift.
        # When possible reserve at least one output frame for every cut.
        total_frames = max(1, round(duration * timeline.frame_rate))
        minimum = int(total_frames >= len(timeline.items))
        visual_items = []
        frame_counts = []
        render_durations = []
        previous = 0
        for index, item in enumerate(timeline.items):
            remaining = len(timeline.items) - index - 1
            boundary = min(
                total_frames - remaining * minimum,
                max(previous + minimum, round(item.end_seconds * timeline.frame_rate)),
            )
            frames = boundary - previous
            previous = boundary
            if frames == 0:
                continue
            seconds = frames / timeline.frame_rate
            fade_scale = min(1.0, seconds / item.duration_seconds)
            visual_items.append(replace(
                item,
                duration_seconds=seconds,
                fade_in_seconds=item.fade_in_seconds * fade_scale,
                fade_out_seconds=item.fade_out_seconds * fade_scale,
            ))
            frame_counts.append(frames)
            render_durations.append(seconds)
        source_paths = [
            str(Path(item.source_path).expanduser().resolve()) for item in visual_items
        ] + (source_paths[-1:] if soundtrack is not None else [])

    source_filters: list[str] = []
    source_labels: list[str] = []
    audio_input_label: str | None = None
    if use_movie_sources:
        for index, (item, render_duration, source_path) in enumerate(
            zip(visual_items, render_durations, source_paths, strict=False)
        ):
            source = _escape_filter_path(source_path)
            source_options = f"filename='{source}':streams=v"
            if decoder_threads is not None:
                source_options += f":dec_threads={decoder_threads}"
            if item.kind is TimelineItemKind.IMAGE:
                # The movie demuxer's infinite loop can repeat a still image
                # with the same PTS forever. A duration-based trim downstream
                # then never reaches EOF (and concat cannot finish startup).
                # Decode once and repeat a finite number of frames on the
                # project's frame clock instead.
                frame_count = (
                    frame_counts[index] if frame_counts is not None
                    else max(1, round(render_duration * timeline.frame_rate))
                )
                repeat = (
                    f",loop=loop={frame_count - 1}:size=1:start=0"
                    if frame_count > 1 else ""
                )
                source_filters.append(
                    f"movie={source_options}{repeat},"
                    f"settb=1/{_number(timeline.frame_rate)},setpts=N[src{index}]"
                )
            else:
                if item.source_in_seconds > 0:
                    source_options += f":seek_point={_number(item.source_in_seconds)}"
                pad = (
                    f",tpad=stop_mode=clone:stop_duration={_number(render_duration)}"
                    if frame_counts is not None else ""
                )
                source_filters.append(
                    f"movie={source_options},"
                    f"trim=duration={_number(render_duration)},"
                    f"setpts=PTS-STARTPTS{pad}[src{index}]"
                )
            source_labels.append(f"src{index}")

        if soundtrack is not None:
            audio_source = _escape_filter_path(source_paths[-1])
            audio_seek = (
                f":seek_point={_number(soundtrack.source_in_seconds)}"
                if soundtrack.source_in_seconds > 0
                else ""
            )
            audio_threads = f":dec_threads={decoder_threads}" if decoder_threads else ""
            source_filters.append(
                f"amovie=filename='{audio_source}'{audio_seek}{audio_threads}[audio]"
            )
            audio_input_label = "audio"
    else:
        for index, (item, render_duration, source_path) in enumerate(
            zip(timeline.items, render_durations, source_paths[:len(timeline.items)], strict=True)
        ):
            if item.kind is TimelineItemKind.IMAGE:
                arguments.extend(
                    [
                        "-loop", "1",
                        "-framerate", _number(timeline.frame_rate),
                        "-t", _number(render_duration),
                        *decoder_args, "-i", source_path,
                    ]
                )
            else:
                arguments.extend(
                    [
                        "-ss", _number(item.source_in_seconds),
                        "-t", _number(render_duration),
                        *decoder_args, "-i", source_path,
                    ]
                )
            source_labels.append(f"{index}:v")

        if soundtrack is not None:
            arguments.extend(
                [
                    "-ss", _number(soundtrack.source_in_seconds),
                    "-t", _number(soundtrack.duration_seconds),
                    *decoder_args, "-i", source_paths[-1],
                ]
            )
            audio_input_label = f"{len(timeline.items)}:a"

    filters = source_filters + [
        _visual_filter(
            item,
            index,
            timeline,
            motion_curves.get(item.item_id),
            effect_curves.get(item.item_id),
            brightness_amount,
            saturation_amount,
            render_durations[index],
            source_labels[index],
            frame_counts[index] if frame_counts is not None else None,
        )
        for index, item in enumerate(visual_items)
    ]
    if timeline.transition_duration_seconds > 0 and len(timeline.items) > 1:
        video_label = "v0"
        elapsed = 0.0
        for index in range(1, len(timeline.items)):
            elapsed += timeline.items[index - 1].duration_seconds
            transition = transition_durations[index]
            next_label = f"vx{index}"
            offset = elapsed - transition
            filters.append(
                f"[{video_label}][v{index}]"
                f"xfade=transition=fade:duration={_number(transition)}:"
                f"offset={_number(offset)}[{next_label}]"
            )
            video_label = next_label
    else:
        video_inputs = "".join(f"[v{index}]" for index in range(len(visual_items)))
        filters.append(
            f"{video_inputs}concat=n={len(visual_items)}:v=1:a=0[vout]"
        )
        video_label = "vout"
        if frame_counts is not None:
            # concat can assign zero elapsed time to single-frame segments
            # (there is no second PTS from which to infer their duration).
            # Rebuild a strictly increasing project clock before text/effects.
            filters.append(
                f"[vout]settb=1/{_number(timeline.frame_rate)},setpts=N[vclock]"
            )
            video_label = "vclock"
    # Project-wide treatments belong after clip assembly. Applying them to
    # every source chain duplicates expensive filters (especially blur and
    # temporal grain) for every visual item in dense timelines.
    global_filters = []
    if any((
        timeline.color_brightness != 0.0,
        timeline.color_contrast != 1.0,
        timeline.color_saturation != 1.0,
        timeline.color_gamma != 1.0,
    )):
        global_filters.append(
            "eq="
            f"brightness={_number(timeline.color_brightness)}:"
            f"contrast={_number(timeline.color_contrast)}:"
            f"saturation={_number(timeline.color_saturation)}:"
            f"gamma={_number(timeline.color_gamma)}"
        )
    if timeline.blur_sigma > 0:
        global_filters.append(f"gblur=sigma={_number(timeline.blur_sigma)}")
    if timeline.grain_strength > 0:
        global_filters.append(
            f"noise=alls={_number(timeline.grain_strength)}:allf=t+u"
        )
    if global_filters:
        global_label = "vglobal"
        filters.append(
            f"[{video_label}]{','.join(global_filters)}[{global_label}]"
        )
        video_label = global_label
    filters, video_label = _apply_visual_effect_scope(
        filters, timeline, video_label, "footage"
    )

    filters, video_label = _append_text_scope(
        filters, timeline, video_label, duration, text_file_paths
    )
    if any(
        overlay.overlay_id.startswith(HOOK_OVERLAY_PREFIX) for overlay in timeline.text_overlays
    ):
        hook_timeline = replace(timeline, text_effect_layers=timeline.hook_text_effect_layers)
        filters, video_label = _append_text_scope(
            filters, hook_timeline, video_label, duration, text_file_paths, hook_scope=True,
            cache_static_hooks=cache_static_hooks,
        )

    filters, video_label = _apply_visual_effect_scope(
        filters, timeline, video_label, "composition"
    )

    if soundtrack is not None:
        audio_filters = [
            f"[{audio_input_label}]atrim=duration={_number(soundtrack.duration_seconds)}",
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
    arguments.extend(["-filter_complex", filter_complex, "-map", f"[{video_label}]"])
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
            *(["-r", _number(timeline.frame_rate)] if frame_counts is not None else []),
            *(["-threads", str(thread_budget)] if thread_budget is not None else []),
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


@dataclass(frozen=True, slots=True)
class FFmpegRenderResult:
    """Verified metadata for a successfully rendered MP4 file."""

    output_path: str
    duration_seconds: float
    file_size_bytes: int
    width: int
    height: int
    has_audio: bool
    command: tuple[str, ...]
    startup_recovered: bool = False



def _progress_record(path: Path) -> dict[str, str]:
    """Read only the latest completed FFmpeg progress record, even while it writes."""
    try:
        with path.open("rb") as stream:
            stream.seek(0, 2)
            stream.seek(max(0, stream.tell() - 8192))
            lines = stream.read().decode("utf-8", errors="replace").splitlines()
    except OSError:
        lines = []
    latest: dict[str, str] = {}
    pending: dict[str, str] = {}
    for line in lines:
        key, separator, value = line.partition("=")
        if separator:
            pending[key] = value.strip()
        if key == "progress" and value in {"continue", "end"}:
            latest = pending
            pending = {}
    return latest


def _progress_frame(path: Path) -> int:
    try:
        return max(0, int(_progress_record(path).get("frame", "0")))
    except ValueError:
        return 0


def _awaiting_first_frame(progress_path: Path, output_path: Path) -> bool:
    """Avoid a false retry if the monitor is unavailable but output is growing."""
    record = _progress_record(progress_path)
    if record:
        try:
            return int(record.get("frame", "0")) == 0
        except ValueError:
            pass
    try:
        return output_path.stat().st_size < 262144
    except OSError:
        return True


def _render_progress_text(path: Path, elapsed: float, duration: float) -> str:
    latest = _progress_record(path)
    try:
        frame = max(0, int(latest.get("frame", "0")))
    except ValueError:
        frame = 0
    try:
        rendered_seconds = max(0.0, int(latest.get("out_time_us", "0")) / 1e6)
    except ValueError:
        rendered_seconds = 0.0
    if not frame:
        return f"FFmpeg initializing / waiting for first frame · {elapsed:.0f} s elapsed"
    return (
        f"FFmpeg frame {frame} · {min(rendered_seconds, duration):.1f}/{duration:.1f} s "
        f"video · speed {latest.get('speed', '?')} · {elapsed:.0f} s elapsed"
    )


def _read_log_tail(path: Path, maximum: int = 65536) -> str:
    """Read bounded diagnostics from stderr, even while FFmpeg is writing."""
    try:
        with path.open("rb") as stream:
            stream.seek(0, 2)
            stream.seek(max(0, stream.tell() - maximum))
            return stream.read().decode("utf-8", errors="replace")
    except OSError:
        return ""


def render_timeline(
    timeline: Timeline,
    output_path: str | Path,
    *,
    ffmpeg_path: str | None = None,
    ffprobe_path: str | None = None,
    timeout_seconds: float | None = None,
    overwrite: bool = False,
    image_motion_curves: Mapping[str, ImageMotionCurve] | None = None,
    visual_effect_curves: Mapping[str, VisualEffectCurve] | None = None,
    brightness_amount: float = 0.08,
    saturation_amount: float = 0.20,
    cancel_check: Callable[[], bool] | None = None,
    progress_callback: Callable[[str], None] | None = None,
    hook_compatibility: bool = False,
) -> FFmpegRenderResult:
    """Execute FFmpeg and verify the resulting MP4 with FFprobe.

    Rendering occurs in a temporary sibling file. The final destination is only
    replaced after the temporary output passes validation.
    """
    import os
    import subprocess
    import tempfile
    import time

    from aesthetic_studio.media.models import MediaKind
    from aesthetic_studio.media.probe import MediaProbeError, probe_media

    if timeout_seconds is not None and (
        isinstance(timeout_seconds, bool)
        or not isinstance(timeout_seconds, (int, float))
        or not math.isfinite(timeout_seconds)
        or timeout_seconds <= 0
    ):
        raise FFmpegRenderError("timeout_seconds must be a positive finite number.")

    destination = Path(output_path).expanduser().resolve()
    if destination.exists() and destination.is_dir():
        raise FFmpegRenderError(f"Output path is a directory: {destination}")
    if destination.exists() and not overwrite:
        raise FFmpegRenderError(
            f"Output file already exists: {destination}. "
            "Choose another path or enable overwrite."
        )

    base_command: FFmpegCommand
    temporary_path: Path | None = None
    filter_script_path: Path | None = None
    fontconfig_directory: Path | None = None
    text_file_directory: str | None = None
    progress_path: Path | None = None
    stderr_path: Path | None = None
    preserve_text_file_directory = False
    process_environment: dict[str, str] | None = None
    has_hook = any(
        overlay.text and is_hook_overlay(overlay) for overlay in timeline.text_overlays
    )
    compatibility_requested = hook_compatibility and has_hook
    guarded_hook = has_hook and (sys.platform == "win32" or compatibility_requested)
    monitor = progress_callback is not None or guarded_hook
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        if progress_callback is not None:
            progress_callback("Preparing text layout and FFmpeg filter graph…")
        text_file_paths: dict[tuple[int, int | None], str] = {}
        if any(overlay.text for overlay in timeline.text_overlays):
            text_file_directory = tempfile.mkdtemp(prefix="as_text_")
            text_file_paths = _create_text_overlay_files(
                timeline, Path(text_file_directory)
            )
        def build_attempt(*, compatibility: bool = False) -> FFmpegCommand:
            return build_ffmpeg_command(
                timeline, destination, ffmpeg_path=ffmpeg_path,
                image_motion_curves=image_motion_curves,
                visual_effect_curves=visual_effect_curves,
                brightness_amount=brightness_amount,
                saturation_amount=saturation_amount,
                text_file_paths=text_file_paths,
                thread_budget=(1 if compatibility else 4) if guarded_hook else None,
                cache_static_hooks=not compatibility,
            )

        base_command = build_attempt(compatibility=compatibility_requested)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{destination.stem}.",
            suffix=".mp4",
            dir=destination.parent,
        )
        os.close(descriptor)
        temporary_path = Path(temporary_name)
        temporary_path.unlink()

        # Keep the potentially very large filter graph out of the process
        # command line. On Windows, CreateProcess has a 32,767-character
        # command-line limit; complex timelines can exceed it even when the
        # input and output paths themselves are valid.
        filter_descriptor, filter_name = tempfile.mkstemp(
            prefix="as_ff_", suffix=".filter"
        )
        filter_script_path = Path(filter_name)
        if sys.platform == "win32":
            fontconfig_directory = Path(tempfile.mkdtemp(prefix="as_fontconfig_"))
            process_environment = prepare_fontconfig_environment(fontconfig_directory)
        with os.fdopen(
            filter_descriptor, "w", encoding="utf-8"
        ) as filter_file:
            filter_file.write(base_command.filter_complex)

        if monitor:
            progress_descriptor, progress_name = tempfile.mkstemp(
                prefix="as_progress_", suffix=".txt",
            )
            os.close(progress_descriptor)
            progress_path = Path(progress_name)
            stderr_descriptor, stderr_name = tempfile.mkstemp(
                prefix="as_stderr_", suffix=".txt",
            )
            os.close(stderr_descriptor)
            stderr_path = Path(stderr_name)

        def make_arguments(command: FFmpegCommand) -> tuple[str, ...]:
            command_arguments = list(command.arguments)
            filter_index = command_arguments.index("-filter_complex")
            command_arguments[filter_index : filter_index + 2] = [
                "-/filter_complex", str(filter_script_path),
            ]
            command_arguments[-1] = str(temporary_path)
            if monitor:
                # The OS passes the stdout handle to FFmpeg. Avoid opening a
                # second path/protocol from FFmpeg on Windows.
                command_arguments[1:1] = [
                    "-nostdin", "-nostats", "-stats_period", "1", "-progress", "pipe:1",
                ]
                if guarded_hook:
                    command_arguments[1:1] = ["-loglevel", "verbose"]
            return tuple(command_arguments)

        arguments = make_arguments(base_command)
        render_started = time.monotonic()
        startup_recovered = False

        def retain_diagnostics(command: tuple[str, ...], reason: str) -> str:
            """Keep bounded local startup evidence even on cancellation/timeout."""
            if not monitor or stderr_path is None or progress_path is None:
                return ""
            try:
                folder = Path(".local/render-diagnostics").resolve()
                folder.mkdir(parents=True, exist_ok=True)
                descriptor, name = tempfile.mkstemp(
                    prefix="hook-startup-", suffix=".txt", dir=folder,
                )
                path = Path(name)
                with os.fdopen(descriptor, "w", encoding="utf-8") as report:
                    report.write(f"{reason}\n")
                    report.write(f"Platform: {sys.platform}; threads: {os.cpu_count()}\n")
                    report.write(f"Command: {command!r}\n\n")
                    report.write(f"Progress:\n{_read_log_tail(progress_path)}\n")
                    report.write(f"FFmpeg stderr:\n{_read_log_tail(stderr_path)}\n")
                    report.write(f"Filter graph:\n{base_command.filter_complex}\n")
                return f" Diagnostic: {path}"
            except OSError:
                return " Could not save startup diagnostics."

        def execute(
            command: tuple[str, ...], startup_limit: float | None = None,
        ) -> subprocess.CompletedProcess:
            if cancel_check is None and not monitor:
                try:
                    return subprocess.run(
                        command,
                        check=False,
                        capture_output=True,
                        text=True,
                        timeout=timeout_seconds,
                        env=process_environment,
                    )
                except subprocess.TimeoutExpired as exc:
                    detail = (
                        f" after {timeout_seconds} seconds"
                        if timeout_seconds is not None
                        else ""
                    )
                    raise FFmpegRenderError(
                        f"FFmpeg render timed out{detail}."
                    ) from exc
                except OSError as exc:
                    raise FFmpegRenderError(
                        f"Could not start FFmpeg: {exc}"
                    ) from exc

            if cancel_check is not None and cancel_check():
                raise FFmpegRenderCancelled("FFmpeg render was cancelled.")
            import contextlib

            with contextlib.ExitStack() as stack:
                stdout_handle = (
                    stack.enter_context(progress_path.open("wb"))
                    if progress_path is not None else subprocess.PIPE
                )
                stderr_handle = (
                    stack.enter_context(stderr_path.open("wb"))
                    if stderr_path is not None else subprocess.PIPE
                )
                try:
                    process = subprocess.Popen(
                        command, stdout=stdout_handle, stderr=stderr_handle,
                        text=True, env=process_environment,
                    )
                except OSError as exc:
                    raise FFmpegRenderError(f"Could not start FFmpeg: {exc}") from exc
                started_at = time.monotonic()
                last_report = -1.0

                def finish_process(*, force: bool = False) -> None:
                    if force:
                        process.kill()
                    else:
                        process.terminate()
                    try:
                        process.communicate(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.communicate()

                def status(elapsed: float) -> str:
                    if progress_path is None:
                        return f"{elapsed:.0f} s elapsed"
                    message = _render_progress_text(
                        progress_path, elapsed, base_command.duration_seconds,
                    )
                    if _progress_frame(progress_path) == 0 and stderr_path is not None:
                        recent = _read_log_tail(stderr_path, 4096).strip().splitlines()
                        if recent:
                            message += f" · FFmpeg: {recent[-1][:240]}"
                    return message

                while True:
                    elapsed = time.monotonic() - started_at
                    if cancel_check is not None and cancel_check():
                        finish_process()
                        detail = retain_diagnostics(command, "Cancelled by user")
                        if progress_callback is not None:
                            progress_callback(status(elapsed) + detail)
                        raise FFmpegRenderCancelled("FFmpeg render was cancelled.")
                    if progress_callback is not None and elapsed - last_report >= 1:
                        progress_callback(status(elapsed))
                        last_report = elapsed
                    if (
                        timeout_seconds is not None
                        and time.monotonic() - render_started >= timeout_seconds
                    ):
                        finish_process(force=True)
                        detail = retain_diagnostics(command, "Render timeout")
                        raise FFmpegRenderError(
                            f"FFmpeg render timed out after {timeout_seconds} seconds. "
                            f"{status(elapsed)}{detail}"
                        )
                    try:
                        stdout, stderr = process.communicate(timeout=0.1)
                        if progress_callback is not None:
                            progress_callback(status(time.monotonic() - started_at))
                        break
                    except subprocess.TimeoutExpired:
                        pass
                    if (
                        startup_limit is not None and elapsed >= startup_limit
                        and progress_path is not None
                        and _awaiting_first_frame(progress_path, temporary_path)
                    ):
                        finish_process(force=True)
                        detail = retain_diagnostics(command, "First-frame startup watchdog")
                        raise _FirstFrameStall(
                            f"No encoded frame after {startup_limit:g} seconds. "
                            f"{status(elapsed)}{detail}"
                        )
                if stderr_path is not None:
                    stderr = _read_log_tail(stderr_path)
                return subprocess.CompletedProcess(
                    command, process.returncode, stdout=stdout or "", stderr=stderr or "",
                )

        def run_attempt(command: tuple[str, ...], startup_limit: float | None):
            completed = execute(command, startup_limit)
            if completed.returncode != 0 and _is_unsupported_filter_file_option(
                completed.stderr or ""
            ):
                legacy_arguments = list(command)
                legacy_arguments[legacy_arguments.index("-/filter_complex")] = (
                    "-filter_complex_script"
                )
                command = tuple(legacy_arguments)
                completed = execute(command, startup_limit)
            return completed, command

        try:
            completed, arguments = run_attempt(
                arguments,
                (_HOOK_RETRY_STARTUP_SECONDS if compatibility_requested else _HOOK_STARTUP_SECONDS)
                if guarded_hook else None,
            )
        except _FirstFrameStall as exc:
            if compatibility_requested:
                raise
            # Retry exactly once, abandoning only the incomplete temporary output.
            # The same hook, layout, effects and quality settings are retained.
            temporary_path.unlink(missing_ok=True)
            if progress_callback is not None:
                progress_callback(f"{exc} Retrying with a single filter worker and uncached masks…")
            base_command = build_attempt(compatibility=True)
            filter_script_path.write_text(base_command.filter_complex, encoding="utf-8")
            arguments = make_arguments(base_command)
            completed, arguments = run_attempt(arguments, _HOOK_RETRY_STARTUP_SECONDS)
            startup_recovered = completed.returncode == 0

        if completed.returncode != 0:
            detail = (completed.stderr or "").strip()
            if len(detail) > 4000:
                detail = detail[-4000:]
            message = detail or "FFmpeg returned no diagnostic output."
            diagnostic_path: Path | None = None
            try:
                diagnostic_descriptor, diagnostic_name = tempfile.mkstemp(
                    prefix=f"{destination.stem}.ffmpeg-filtergraph-",
                    suffix=".txt",
                    dir=destination.parent,
                )
                os.close(diagnostic_descriptor)
                diagnostic_path = Path(diagnostic_name)
                diagnostic_path.write_text(
                    base_command.filter_complex, encoding="utf-8"
                )
            except OSError:
                diagnostic_path = None
            diagnostic_note = (
                f" Exact filtergraph saved to: {diagnostic_path}"
                if diagnostic_path is not None
                else " Could not save the exact filtergraph diagnostic."
            )
            if text_file_directory is not None:
                preserve_text_file_directory = True
                diagnostic_note += (
                    f" Text overlay files retained at: {text_file_directory}"
                )
            diagnostic_note += retain_diagnostics(arguments, "FFmpeg process failed")
            raise FFmpegRenderError(
                f"FFmpeg exited with code {completed.returncode}: "
                f"{message}{diagnostic_note}"
            )

        if not temporary_path.is_file():
            raise FFmpegRenderError(
                "FFmpeg reported success but did not create the output file."
            )
        file_size = temporary_path.stat().st_size
        if file_size <= 0:
            raise FFmpegRenderError(
                "FFmpeg reported success but created an empty output file."
            )

        if progress_callback is not None:
            progress_callback("FFmpeg finished encoding · verifying output with FFprobe…")
        try:
            asset = probe_media(temporary_path, ffprobe_path=ffprobe_path)
        except MediaProbeError as exc:
            raise FFmpegRenderError(
                f"FFmpeg output could not be validated with FFprobe: {exc}"
            ) from exc

        if asset.kind is not MediaKind.VIDEO:
            raise FFmpegRenderError("Rendered output does not contain a video stream.")
        if asset.width != timeline.width or asset.height != timeline.height:
            raise FFmpegRenderError(
                "Rendered dimensions do not match the timeline "
                f"({asset.width}x{asset.height}, expected "
                f"{timeline.width}x{timeline.height})."
            )
        if asset.duration_seconds is None:
            raise FFmpegRenderError("FFprobe could not determine the rendered duration.")
        duration_tolerance = max(0.5, 2 / timeline.frame_rate)
        if abs(asset.duration_seconds - base_command.duration_seconds) > duration_tolerance:
            raise FFmpegRenderError(
                "Rendered duration differs from the timeline "
                f"({asset.duration_seconds:.3f}s vs "
                f"{base_command.duration_seconds:.3f}s)."
            )
        expected_audio = bool(timeline.audio_tracks)
        if asset.has_audio != expected_audio:
            raise FFmpegRenderError(
                "Rendered audio stream does not match the timeline soundtrack settings."
            )

        os.replace(temporary_path, destination)
        return FFmpegRenderResult(
            output_path=str(destination),
            duration_seconds=asset.duration_seconds,
            file_size_bytes=file_size,
            width=asset.width,
            height=asset.height,
            has_audio=asset.has_audio,
            command=arguments,
            startup_recovered=startup_recovered,
        )
    except Exception:
        if temporary_path is not None:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                pass
        raise
    finally:
        for path in (progress_path, stderr_path):
            if path is not None:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
        if filter_script_path is not None:
            try:
                filter_script_path.unlink(missing_ok=True)
            except OSError:
                pass
        if fontconfig_directory is not None:
            shutil.rmtree(fontconfig_directory, ignore_errors=True)
        if text_file_directory is not None and not preserve_text_file_directory:
            shutil.rmtree(text_file_directory, ignore_errors=True)

