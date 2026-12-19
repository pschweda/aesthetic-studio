"""Hook library persistence, selection, randomization and rendering boundaries."""

from __future__ import annotations

import json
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


def test_shared_variables_repeat_consistently_and_preserve_punctuation():
    first = hooks_model.Hook(
        "If you like [similar artist], this is for [Similar Artist] fans who like [genre]"
    )
    second = hooks_model.Hook("Music for fans of [similar artist]")
    library = hooks_model.HookLibrary(
        [first, second], variables={
            "similar artist": ["Tyler, The Creator", "Earth, Wind & Fire"],
            "genre": ["chill rap"],
        },
    )
    text = library.resolve_hook(first, random.Random(4))
    assert text in (
        "If you like Tyler, The Creator, this is for Tyler, The Creator fans who like chill rap",
        "If you like Earth, Wind & Fire, this is for Earth, Wind & Fire fans who like chill rap",
    )
    library.variables["similar artist"] = ["Anderson .Paak", "Artist [live] feat. X/Y"]
    assert library.resolve_hook(second, random.Random(0)) == (
        "Music for fans of Artist [live] feat. X/Y"
    )
    assert "[live]" in library.resolve_hook(second, random.Random(0))


def test_library_round_trip_and_import(tmp_path):
    hook = hooks_model.Hook("For [similar artist] fans", category="Discovery", mood="Chill",
                            platform="TikTok", tags="lofi")
    library = hooks_model.HookLibrary(
        [hook], [hook.hook_id], True, variables={"similar artist": ["artist A", "artist B"]}
    )
    library.style = replace(library.style, font_size=72)
    path = tmp_path / "hooks.json"
    library.save(path)
    restored = hooks_model.HookLibrary.load(path)
    assert restored.to_dict() == library.to_dict()
    assert restored.import_hooks(path) == 0
    text_file = tmp_path / "plain.txt"
    text_file.write_text("New hook\nMusic while [activity]\nNew hook\n", encoding="utf-8")
    assert restored.import_hooks(text_file) == 2
    assert restored.import_hooks(text_file) == 0
    assert restored.selected == [hook]
    assert restored.variables["activity"] == []
    other_path = tmp_path / "other.json"
    hooks_model.HookLibrary(
        [hook, hooks_model.Hook("A [new custom] hook")],
        variables={"similar artist": ["artist B", "artist C, feat. D"],
                   "new custom": ["value with / and &"]},
    ).save(other_path)
    assert restored.import_hooks(other_path) == 1
    assert restored.variables["similar artist"] == ["artist A", "artist B", "artist C, feat. D"]
    assert restored.variables["new custom"] == ["value with / and &"]
    assert restored.selected == [hook]


def test_v1_migration_merges_old_slots_and_preserves_selection(tmp_path):
    path = tmp_path / "legacy.json"
    path.write_text(json.dumps({
        "version": 1, "enabled": True, "selected_ids": ["one"],
        "hooks": [
            {"hook_id": "one", "template": "Like {artist}?",
             "slots": {"artist": ["Tyler, The Creator"]}},
            {"hook_id": "two", "template": "Try {artist} and {time_of_day}",
             "slots": {"artist": ["Tyler, The Creator", "Anderson .Paak"],
                       "time_of_day": ["night"]}},
            {"hook_id": "three", "template": "Plain hook", "slots": {}},
        ],
    }), encoding="utf-8")
    library = hooks_model.HookLibrary.load(path)
    assert [hook.template for hook in library.hooks] == [
        "Like [similar artist]?", "Try [similar artist] and [time of day]", "Plain hook",
    ]
    assert library.variables["similar artist"] == ["Tyler, The Creator", "Anderson .Paak"]
    assert library.variables["time of day"] == ["night"]
    assert library.selected_ids == ["one"]
    assert library.enabled
    assert json.loads(path.read_text(encoding="utf-8"))["version"] == 1
    library.save(path)
    assert hooks_model.HookLibrary.load(path).to_dict() == library.to_dict()


def test_missing_values_are_reported_before_any_output_and_only_for_selected_hooks():
    ready = hooks_model.Hook("Plain hook")
    incomplete = hooks_model.Hook("For [activity] and [custom pool]")
    library = hooks_model.HookLibrary([ready, incomplete], [ready.hook_id], True)
    assert library.variables["custom pool"] == []
    assert library.resolve_batch((1,)) == ["Plain hook"]
    library.selected_ids.append(incomplete.hook_id)
    with pytest.raises(ValueError, match=r"\[activity\].*\[custom pool\]"):
        library.resolve_batch((1,))
    library.variables["activity"] = ["late-night studying"]
    library.variables["custom pool"] = ["chill"]
    assert set(library.resolve_batch((1, 2))) == {"Plain hook", "For late-night studying and chill"}
    library.variables["activity"] = []
    library.enabled = False
    assert library.resolve_batch((1,)) == [None]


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
