"""Hook library persistence, selection, randomization and rendering boundaries."""

from __future__ import annotations

import random
from dataclasses import replace

import pytest

import aesthetic_studio.text.hooks as hooks_model
from aesthetic_studio.project.models import (
    TextEffectLayer,
    TextOverlay,
    Timeline,
    TimelineItem,
    TimelineItemKind,
)
from aesthetic_studio.rendering import build_ffmpeg_command
from aesthetic_studio.rendering.ffmpeg import _create_text_overlay_files


def test_hook_slots_are_named_and_repeated_values_match():
    hook = hooks_model.Hook(
        "If you like {artist}, this is for {artist} fans who like {genre}",
        slots={"artist": ["Mac Miller", "Isaiah Rashad"], "genre": ["chill rap"]},
    )
    text = hook.resolve(random.Random(4))
    assert text in (
        "If you like Mac Miller, this is for Mac Miller fans who like chill rap",
        "If you like Isaiah Rashad, this is for Isaiah Rashad fans who like chill rap",
    )
    with pytest.raises(ValueError):
        hooks_model.Hook("{artist}")
    with pytest.raises(ValueError):
        hooks_model.Hook("{artist}", slots={"artist": []})


def test_library_round_trip_and_import(tmp_path):
    hook = hooks_model.Hook("For {artist} fans", category="Discovery", mood="Chill",
                platform="TikTok", tags="lofi", slots={"artist": ["artist A", "artist B"]})
    library = hooks_model.HookLibrary([hook], [hook.hook_id], True)
    library.style = replace(library.style, font_size=72)
    path = tmp_path / "hooks.json"
    library.save(path)
    restored = hooks_model.HookLibrary.load(path)
    assert restored.to_dict() == library.to_dict()
    assert restored.import_hooks(path) == 0
    text_file = tmp_path / "plain.txt"
    text_file.write_text("New hook\nAnother hook\nNew hook\n", encoding="utf-8")
    assert restored.import_hooks(text_file) == 2
    assert restored.import_hooks(text_file) == 0
    assert restored.selected == [hook]


def test_batch_randomizes_selected_hooks_without_repeating_until_pool_exhausted():
    one, two, three = (hooks_model.Hook(name) for name in ("One", "Two", "Three"))
    library = hooks_model.HookLibrary([one, two, three], [one.hook_id, two.hook_id], True)
    seeds = (1, 2, 3, 4, 5)
    result = library.resolve_batch(seeds)
    assert result == library.resolve_batch(seeds)
    assert set(result[:2]) == {"One", "Two"}
    assert set(result[2:4]) == {"One", "Two"}
    assert "Three" not in result
    library.enabled = False
    assert library.resolve_batch(seeds) == [None] * 5


def test_render_only_hook_is_bounded_and_independent(tmp_path, monkeypatch):
    image = tmp_path / "background.jpg"
    image.touch()
    timeline = Timeline(
        items=[TimelineItem(str(image), TimelineItemKind.IMAGE, 0, 2)],
        text_overlays=[TextOverlay("Original lyric", 0, 1)],
        text_effect_layers=[TextEffectLayer(effect="invert-brightness", intensity=1)],
    )
    library = hooks_model.HookLibrary()
    rendered = library.apply(timeline, "It's for you")
    assert len(timeline.text_overlays) == 1
    assert rendered.text_overlays[0] == timeline.text_overlays[0]
    hook = rendered.text_overlays[1]
    assert hook.duration_seconds == 2
    assert hook.overlay_id.startswith(hooks_model.HOOK_OVERLAY_PREFIX)
    paths = _create_text_overlay_files(rendered, tmp_path)
    assert (1, None) in paths
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")
    graph = build_ffmpeg_command(
        rendered, tmp_path / "out.mp4", text_file_paths=paths
    ).filter_complex
    assert "maskedmerge" in graph
    assert graph.count("overlay-0001.txt") == 1  # Not part of the inversion mask.
    assert "vtext1" in graph
    library.style = replace(library.style, start_seconds=3)
    assert library.apply(timeline, "Not visible") is timeline
