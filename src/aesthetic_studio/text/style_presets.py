"""Local, named text formatting presets, independent of content and timing."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, replace
from pathlib import Path

from aesthetic_studio.project.models import TextEffectLayer, TextOverlay

DEFAULT_STYLE_PRESETS = Path(".local/text-style-presets.json")
STYLE_FIELDS = frozenset(asdict(TextOverlay("", 0, 1))) - {
    "text", "overlay_id", "start_seconds", "duration_seconds",
}


def style_values(overlay: TextOverlay) -> dict:
    """Extract formatting only, never layer identity, words or timing."""
    return {name: getattr(overlay, name) for name in sorted(STYLE_FIELDS)}


def validate_style(values: dict) -> dict:
    if not isinstance(values, dict) or set(values) != STYLE_FIELDS:
        raise ValueError("Invalid text style preset fields.")
    # Validate independently of a target layer's duration or text.
    duration = max(
        1.0, values["fade_in_seconds"] + values["fade_out_seconds"],
        values["animation_in_seconds"], values["animation_out_seconds"],
    )
    return style_values(TextOverlay("", 0, duration, **values))


def apply_style(overlay: TextOverlay, values: dict) -> TextOverlay:
    """Keep the layer timing; fit fades and animations to shorter target layers."""
    values = validate_style(values)
    duration = overlay.duration_seconds
    fade_total = values["fade_in_seconds"] + values["fade_out_seconds"]
    if fade_total > duration:
        values["fade_in_seconds"] *= duration / fade_total
        values["fade_out_seconds"] = duration - values["fade_in_seconds"]
    for field in ("animation_in_seconds", "animation_out_seconds"):
        values[field] = min(values[field], duration)
    return replace(overlay, **values)


def validate_preset(preset: dict) -> dict:
    """Version 2 stores formatting and an optional ordered group effect stack."""
    if not isinstance(preset, dict) or set(preset) != {"style", "effects"}:
        raise ValueError("Invalid text preset.")
    effects = preset["effects"]
    if effects is not None:
        if not isinstance(effects, list):
            raise ValueError("Invalid text preset effects.")
        layers = [TextEffectLayer(**effect) for effect in effects]
        if len({layer.layer_id for layer in layers}) != len(layers):
            raise ValueError("Duplicate effect identifiers in text preset.")
        effects = [asdict(layer) for layer in layers]
    return {"style": validate_style(preset["style"]), "effects": effects}


def load_style_presets(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or payload.get("version") not in {1, 2}:
        raise ValueError("Unsupported text style presets version.")
    presets = payload.get("presets")
    if not isinstance(presets, dict):
        raise ValueError("Invalid text style presets.")
    # Old presets never stored effects, so applying one must leave them unchanged.
    if payload["version"] == 1:
        presets = {name: {"style": values, "effects": None} for name, values in presets.items()}
    return {name: validate_preset(values) for name, values in presets.items() if name.strip()}


def save_style_presets(path: Path, presets: dict[str, dict]) -> None:
    validated = {name: validate_preset(values) for name, values in presets.items()}
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False,
        ) as stream:
            temporary = Path(stream.name)
            json.dump({"version": 2, "presets": validated}, stream, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
