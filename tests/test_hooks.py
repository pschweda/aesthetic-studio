"""Hook library persistence, selection, randomization and rendering boundaries."""

from __future__ import annotations

import json
import random
from dataclasses import replace
from pathlib import Path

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
    library.full_video = False
    library.style = replace(library.style, start_seconds=3)
    assert library.apply(timeline, "Not visible") is timeline


def test_starter_library_contains_editable_ready_and_variable_hooks():
    library = hooks_model.HookLibrary.starter()
    assert len(library.hooks) == 48
    assert len([hook for hook in library.hooks if not hook.references]) == 24
    assert len([hook for hook in library.hooks if hook.references]) == 24
    assert not library.selected
    assert not library.enabled
    assert all(not values for values in library.variables.values())
    assert all(
        name in hooks_model.DEFAULT_VARIABLE_NAMES
        for hook in library.hooks for name in hook.references
    )
    existing = hooks_model.Hook("My custom hook")
    personal = hooks_model.HookLibrary(
        [existing], [existing.hook_id], True, variables={"similar artist": ["Tyler, The Creator"]}
    )
    assert personal.add_starter_hooks() == 48
    assert personal.add_starter_hooks() == 0
    assert personal.selected == [existing]
    assert personal.enabled
    assert personal.variables["similar artist"] == ["Tyler, The Creator"]


def test_csv_import_preserves_quoted_punctuation_and_metadata(tmp_path):
    source = tmp_path / "hooks.csv"
    source.write_text(
        'template,category,mood,platform,tags\n'
        '"For fans of Tyler, The Creator and [similar artist]",Discovery,Calm,TikTok,'
        '"artist, discovery"\n'
        '"A ""quiet"" song\nfor [activity]",Activity,,,\n',
        encoding="utf-8-sig",
    )
    library = hooks_model.HookLibrary()
    assert library.import_hooks(source) == 2
    assert library.import_hooks(source) == 0
    assert library.hooks[0].template == "For fans of Tyler, The Creator and [similar artist]"
    assert library.hooks[0].category == "Discovery"
    assert library.hooks[0].mood == "Calm"
    assert library.hooks[0].platform == "TikTok"
    assert library.hooks[0].tags == "artist, discovery"
    assert library.hooks[1].template == 'A "quiet" song\nfor [activity]'
    assert library.variables["activity"] == []
    assert library.selected == []


def test_semicolon_csv_and_template_header_alias(tmp_path):
    source = tmp_path / "hooks.csv"
    source.write_text(
        'Hook;Category;Tags\n"Listen to AC/DC; then [custom pool]";Discovery;"a,b; c"\n',
        encoding="utf-8",
    )
    library = hooks_model.HookLibrary()
    assert library.import_hooks(source) == 1
    assert library.hooks[0].template == "Listen to AC/DC; then [custom pool]"
    assert library.hooks[0].tags == "a,b; c"
    assert library.variables["custom pool"] == []
    single = tmp_path / "single.csv"
    single.write_text('text\n"One, single hook"\n', encoding="utf-8")
    assert library.import_hooks(single) == 1
    assert library.hooks[-1].template == "One, single hook"


def test_rejected_csv_does_not_partially_import(tmp_path):
    source = tmp_path / "hooks.csv"
    source.write_text("template,category\nValid,Discovery\nInvalid,Extra,Value\n")
    library = hooks_model.HookLibrary()
    with pytest.raises(ValueError, match="CSV row 3"):
        library.import_hooks(source)
    assert not library.hooks
    source.write_text("category,mood\nDiscovery,Calm\n")
    with pytest.raises(ValueError, match="template column"):
        library.import_hooks(source)


def test_lightweight_json_import_and_values_are_atomic(tmp_path):
    path = tmp_path / "hooks.json"
    library = hooks_model.HookLibrary()
    path.write_text(json.dumps(["Plain hook", {"template": "Fans of [similar artist]"}]))
    assert library.import_hooks(path) == 2
    path.write_text(json.dumps({
        "hooks": [{"template": "For [activity]"}],
        "variables": {"activity": ["driving, windows down"], "similar artist": ["AC/DC"]},
    }))
    assert library.import_hooks(path) == 1
    assert library.variables["activity"] == ["driving, windows down"]
    assert library.variables["similar artist"] == ["AC/DC"]
    path.write_text(json.dumps({
        "hooks": ["Should not be added"],
        "variables": {"activity": ["new value"], "bad": "not a list"},
    }))
    with pytest.raises(ValueError):
        library.import_hooks(path)
    assert len(library.hooks) == 3
    assert library.variables["activity"] == ["driving, windows down"]


def test_checked_values_lock_single_hook_and_filter_randomization(tmp_path):
    one = hooks_model.Hook("For [similar artist] fans who are [activity]")
    two = hooks_model.Hook("Other [similar artist] hook")
    library = hooks_model.HookLibrary(
        [one, two], [one.hook_id], True,
        variables={"similar artist": ["Mac Miller", "Tyler, The Creator", "MF DOOM"],
                   "activity": ["studying", "driving"]},
        variable_selections={"similar artist": ["Tyler, The Creator"], "activity": ["driving"]},
    )
    seeds = tuple(range(30))
    assert set(library.resolve_batch(seeds)) == {"For Tyler, The Creator fans who are driving"}
    assert library.variables["similar artist"] == ["Mac Miller", "Tyler, The Creator", "MF DOOM"]
    path = tmp_path / "hooks.json"
    library.save(path)
    restored = hooks_model.HookLibrary.load(path)
    assert restored.to_dict() == library.to_dict()
    assert restored.resolve_batch(seeds) == library.resolve_batch(seeds)

    restored.variable_selections["similar artist"].append("MF DOOM")
    assert set(restored.resolve_batch(seeds)) == {
        "For Tyler, The Creator fans who are driving", "For MF DOOM fans who are driving",
    }
    restored.variable_selections["activity"] = []
    with pytest.raises(ValueError, match=r"checked values.*\[activity\]"):
        restored.resolve_batch(seeds)
    restored.selected_ids = [two.hook_id]  # Unrelated empty pool does not block this hook.
    assert set(restored.resolve_batch(seeds)) == {
        "Other Tyler, The Creator hook", "Other MF DOOM hook",
    }
    restored.variable_selections["similar artist"] = []
    restored.save(path)
    assert hooks_model.HookLibrary.load(path).active_variables["similar artist"] == []


def test_v2_library_enables_all_existing_values_and_import_preserves_explicit_choices(tmp_path):
    original = {
        "version": 2, "hooks": [], "variables": {"similar artist": ["One", "Two"]},
    }
    path = tmp_path / "old.json"
    path.write_text(json.dumps(original), encoding="utf-8")
    library = hooks_model.HookLibrary.load(path)
    assert library.active_variables["similar artist"] == ["One", "Two"]
    library.variable_selections["similar artist"] = ["Two"]
    imported = tmp_path / "new.json"
    imported.write_text(json.dumps({
        "hooks": ["For [similar artist] fans"],
        "variables": {"similar artist": ["Three", "One"], "activity": ["studying"]},
    }), encoding="utf-8")
    assert library.import_hooks(imported) == 1
    assert library.variables["similar artist"] == ["One", "Two", "Three"]
    assert library.active_variables["similar artist"] == ["Two"]
    assert library.active_variables["activity"] == ["studying"]
    assert library.to_dict()["version"] == 3
    with pytest.raises(ValueError, match="confirmed values"):
        hooks_model.HookLibrary(
            variables={"activity": ["studying"]}, variable_selections={"activity": ["driving"]},
        )


def test_hook_effect_stack_is_persisted_and_rendered_in_its_own_scope(tmp_path, monkeypatch):
    image = tmp_path / "background.jpg"
    image.touch()
    timeline = Timeline(
        items=[TimelineItem(str(image), TimelineItemKind.IMAGE, 0, 2)],
        text_overlays=[TextOverlay("Lyric", 0, 1)],
        text_effect_layers=[
            TextEffectLayer("soft-blur", 0.5),
            TextEffectLayer("invert-brightness", 1),
        ],
    )
    library = hooks_model.HookLibrary()
    library.text_effect_layers = [
        TextEffectLayer("soft-blur", 0.7),
        TextEffectLayer("invert-colors", 1),
    ]
    path = tmp_path / "hooks.json"
    library.save(path)
    restored = hooks_model.HookLibrary.load(path)
    assert restored.text_effect_layers == library.text_effect_layers
    rendered = restored.apply(timeline, "Hook")
    assert not timeline.hook_text_effect_layers
    assert rendered.hook_text_effect_layers == library.text_effect_layers
    assert rendered.text_effect_layers == timeline.text_effect_layers
    paths = _create_text_overlay_files(rendered, tmp_path)
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.shutil.which", lambda _: "ffmpeg")
    graph = build_ffmpeg_command(
        rendered, tmp_path / "out.mp4", text_file_paths=paths
    ).filter_complex
    assert "[tinvertmaskbase]" in graph
    assert "[hooktinvertmaskbase]" in graph
    assert "[tglowmaskbase0]" in graph
    assert "[hooktglowmaskbase0]" in graph
    assert graph.count("maskedmerge") == 2


@pytest.mark.parametrize("alignment", ["left", "center", "right", "justify"])
def test_hooks_wrap_at_current_margins_and_keep_manual_breaks(tmp_path, alignment):
    from PIL import ImageFont

    from aesthetic_studio.rendering.fonts import resolve_font_file
    from aesthetic_studio.text.hook_layout import hook_text_layout

    timeline = Timeline(
        width=400, height=800,
        items=[TimelineItem(str(tmp_path / "image.png"), TimelineItemKind.IMAGE, 0, 3)],
    )
    library = hooks_model.HookLibrary()
    library.style = replace(
        library.style, font_size=64, dynamic_font_size=False, alignment=alignment,
        margin_left=0.15, margin_right=0.15, vertical_alignment="top",
    )
    text = "Some words need wrapping\n\nAnother verylongunbrokenword"
    rendered = library.apply(timeline, text)
    overlay = rendered.text_overlays[0]
    size, wrapped = hook_text_layout(overlay, timeline.width, timeline.height)
    assert size == 64
    assert "\n\n" in wrapped
    assert len(wrapped.splitlines()) > 3
    assert "".join(wrapped.split()) == "".join(text.split())
    font_file = resolve_font_file(overlay.font_family)
    font = (
        ImageFont.truetype(font_file, size) if font_file else ImageFont.load_default(size=size)
    )
    assert all(font.getlength(line) <= 280.1 for line in wrapped.splitlines())
    paths = _create_text_overlay_files(rendered, tmp_path)
    assert Path(paths[(0, None)]).read_text(encoding="utf-8") == wrapped
    assert overlay.text == text


def test_dynamic_hook_prefers_wrapping_to_shrinking_and_prefix_matches(tmp_path):
    from aesthetic_studio.text.hook_layout import hook_text_layout

    timeline = Timeline(
        width=400, height=1000,
        items=[TimelineItem(str(tmp_path / "image.png"), TimelineItemKind.IMAGE, 0, 3)],
    )
    library = hooks_model.HookLibrary()
    library.style = replace(
        library.style, font_size=72, dynamic_font_size=True, animation_in="typewriter",
    )
    rendered = library.apply(timeline, "A long hook with many words to wrap")
    overlay = rendered.text_overlays[0]
    size, wrapped = hook_text_layout(overlay, timeline.width, timeline.height)
    assert size == 72
    assert "\n" in wrapped
    prefix_size, prefix = hook_text_layout(
        overlay, timeline.width, timeline.height, text=overlay.text[:15],
    )
    assert prefix_size == size
    paths = _create_text_overlay_files(rendered, tmp_path)
    assert Path(paths[(0, 14)]).read_text(encoding="utf-8") == prefix
    assert Path(paths[(0, len(overlay.text) - 1)]).read_text(encoding="utf-8") == wrapped


def test_rendered_hook_stays_at_top_margin(tmp_path):
    import shutil
    import subprocess

    from PIL import Image

    from aesthetic_studio.rendering.ffmpeg import render_timeline

    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg and FFprobe required")
    source = tmp_path / "black.png"
    Image.new("RGB", (400, 720), "black").save(source)
    timeline = Timeline(
        width=400, height=720, frame_rate=5,
        items=[TimelineItem(str(source), TimelineItemKind.IMAGE, 0, 4)],
    )
    library = hooks_model.HookLibrary()
    library.style = replace(
        library.style, font_size=60, dynamic_font_size=False,
        margin_left=0.15, margin_right=0.15, margin_top=0.15,
        vertical_alignment="top", outline_width=0,
    )
    rendered = library.apply(timeline, "A hook that wraps at the margins")
    output = tmp_path / "out.mp4"
    render_timeline(rendered, output, timeout_seconds=30)
    frame = tmp_path / "frame.png"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", "3.5", "-i", str(output), "-frames:v", "1", str(frame)],
        check=True, timeout=15,
    )
    with Image.open(frame) as image:
        bounds = image.convert("L").point(lambda value: 255 if value > 100 else 0).getbbox()
    assert bounds is not None
    left, top, right, bottom = bounds
    assert 105 <= top <= 115
    assert left >= 58 and right <= 342
    assert bottom - top > 60  # Multiple visible lines, not merely a centered single line.


def test_full_video_default_ignores_saved_fixed_timing_and_round_trips(tmp_path):
    timeline = Timeline(
        items=[TimelineItem("clip.png", TimelineItemKind.IMAGE, 0, 15)],
    )
    library = hooks_model.HookLibrary()
    library.style = replace(library.style, start_seconds=20)
    # Legacy files without a timing mode become full-video by default.
    payload = library.to_dict()
    del payload["full_video"]
    library = hooks_model.HookLibrary.from_dict(payload)
    assert library.full_video
    rendered = library.apply(timeline, "A hook")
    overlay = rendered.text_overlays[0]
    assert overlay.start_seconds == 0
    assert overlay.end_seconds == 15
    assert library.style.start_seconds == 20
    assert library.style.duration_seconds == 3
    assert not timeline.text_overlays
    shorter = replace(timeline, items=[replace(timeline.items[0], duration_seconds=1)])
    assert library.apply(shorter, "Hook").text_overlays[0].duration_seconds == 1
    library.full_video = False
    library.style = replace(library.style, start_seconds=4)
    path = tmp_path / "hooks.json"
    library.save(path)
    restored = hooks_model.HookLibrary.load(path)
    assert restored.full_video is False
    fixed = restored.apply(timeline, "A hook").text_overlays[0]
    assert (fixed.start_seconds, fixed.duration_seconds) == (4, 3)


def test_hook_default_library_path_is_persisted_and_missing_file_falls_back(
    tmp_path, monkeypatch,
):
    monkeypatch.setattr(hooks_model, "HOOK_LIBRARY_SETTINGS_PATH", tmp_path / "settings.json")
    monkeypatch.setattr(hooks_model, "DEFAULT_HOOK_LIBRARY", tmp_path / "fallback.json")
    library_path = tmp_path / "custom.json"
    hooks_model.HookLibrary().save(library_path)
    hooks_model.set_default_hook_library_path(library_path)
    assert hooks_model.get_default_hook_library_path() == library_path
    invalid = tmp_path / "invalid.json"
    invalid.write_text("{}")
    with pytest.raises(ValueError):
        hooks_model.set_default_hook_library_path(invalid)
    assert hooks_model.get_default_hook_library_path() == library_path
    library_path.unlink()
    assert hooks_model.get_default_hook_library_path() == tmp_path / "fallback.json"


def test_static_full_video_hook_effects_hold_cached_frame(tmp_path):
    (tmp_path / "image.png").touch()
    timeline = Timeline(
        width=320, height=640, frame_rate=10,
        items=[TimelineItem(str(tmp_path / "image.png"), TimelineItemKind.IMAGE, 0, 10)],
    )
    library = hooks_model.HookLibrary()
    library.text_effect_layers = [
        TextEffectLayer("soft-blur", 0.7),
        TextEffectLayer("drop-shadow", 0.6),
        TextEffectLayer("invert-brightness", 1),
    ]
    rendered = library.apply(timeline, "A static hook")
    graph = build_ffmpeg_command(rendered, tmp_path / "out.mp4", ffmpeg_path="ffmpeg")
    assert graph.filter_complex.count("tpad=stop_mode=clone") == 3
    assert graph.filter_complex.count("trim=end_frame=1") == 3
    library.style = replace(library.style, fade_in_seconds=0.2)
    animated = library.apply(timeline, "A fading hook")
    graph = build_ffmpeg_command(animated, tmp_path / "out.mp4", ffmpeg_path="ffmpeg")
    assert "tpad=stop_mode=clone" not in graph.filter_complex


@pytest.mark.parametrize("inverted", [False, True])
def test_typewriter_hook_with_shadow_uses_one_blur_and_renders_to_end(tmp_path, inverted):
    import shutil
    import subprocess

    from PIL import Image

    from aesthetic_studio.rendering.ffmpeg import render_timeline

    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg and FFprobe required")
    source = tmp_path / "black.png"
    Image.new("RGB", (240, 400), "black").save(source)
    timeline = Timeline(
        width=240, height=400, frame_rate=10,
        items=[TimelineItem(str(source), TimelineItemKind.IMAGE, 0, 4)],
    )
    library = hooks_model.HookLibrary()
    library.style = replace(
        library.style, font_size=32, animation_in="typewriter", animation_in_seconds=1,
    )
    library.text_effect_layers = [TextEffectLayer("drop-shadow", 0.6, radius=8)]
    if inverted:
        library.text_effect_layers.append(TextEffectLayer("invert-brightness", 1))
    rendered = library.apply(timeline, "Music for late nights")
    graph = build_ffmpeg_command(rendered, tmp_path / "out.mp4", ffmpeg_path="ffmpeg")
    assert graph.filter_complex.count("gblur=sigma=8:steps=2") == 1
    assert graph.filter_complex.count("overlay=eof_action=pass:shortest=1") == (
        1 if inverted else 2
    )
    output = tmp_path / "out.mp4"
    render_timeline(rendered, output, timeout_seconds=30)
    for position in ("0.1", "3.5"):
        frame = tmp_path / f"frame-{position}.png"
        subprocess.run(
            ["ffmpeg", "-v", "error", "-ss", position, "-i", str(output),
             "-frames:v", "1", str(frame)], check=True, timeout=15,
        )
        with Image.open(frame) as image:
            mask = image.convert("L").point(lambda value: 255 if value > 100 else 0)
            assert mask.getbbox() is not None
            if position == "0.1":
                early_pixels = mask.histogram()[255]
            else:
                assert mask.histogram()[255] > early_pixels


def test_real_compatibility_render_keeps_full_video_hook_and_effects(tmp_path):
    import shutil
    import subprocess

    from PIL import Image

    from aesthetic_studio.rendering.ffmpeg import render_timeline

    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg and FFprobe required")
    source = tmp_path / "black.png"
    Image.new("RGB", (240, 400), "black").save(source)
    timeline = Timeline(
        width=240, height=400, frame_rate=10,
        items=[TimelineItem(str(source), TimelineItemKind.IMAGE, 0, 4)],
    )
    library = hooks_model.HookLibrary()
    library.style = replace(
        library.style, font_size=36, vertical_alignment="top",
    )
    library.text_effect_layers = [
        TextEffectLayer("soft-blur", 0.6, radius=8),
        TextEffectLayer("drop-shadow", 0.6, radius=8),
        TextEffectLayer("invert-brightness", 1),
    ]
    rendered = library.apply(timeline, "Full video hook")
    output = tmp_path / "compat.mp4"
    updates = []
    result = render_timeline(
        rendered, output, timeout_seconds=30, hook_compatibility=True,
        progress_callback=updates.append,
    )
    assert result.duration_seconds == pytest.approx(4, abs=0.2)
    assert result.command[result.command.index("-filter_complex_threads") + 1] == "1"
    assert not result.startup_recovered
    assert any("frame " in update for update in updates)
    frame = tmp_path / "late.png"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", "3.5", "-i", str(output),
         "-frames:v", "1", str(frame)], check=True, timeout=15,
    )
    with Image.open(frame) as image:
        assert image.convert("L").point(lambda value: 255 if value > 100 else 0).getbbox()


def test_saved_library_import_restores_checks_without_replacing_active_selection(tmp_path):
    existing = hooks_model.Hook("Already checked", hook_id="checked")
    duplicate = hooks_model.Hook("Identical hook", hook_id="local-duplicate")
    collision = hooks_model.Hook("Local text", hook_id="collision")
    library = hooks_model.HookLibrary(
        [existing, duplicate, collision], [existing.hook_id], enabled=False
    )
    source_duplicate = replace(duplicate, hook_id="imported-duplicate")
    source_collision = replace(collision, template="Imported text")
    unchecked = hooks_model.Hook("Not selected")
    source_path = tmp_path / "source.json"
    hooks_model.HookLibrary(
        [source_duplicate, source_collision, unchecked],
        [source_duplicate.hook_id, source_collision.hook_id], enabled=True,
    ).save(source_path)

    assert library.import_hooks(source_path) == 2
    assert [hook.template for hook in library.selected] == [
        "Already checked", "Identical hook", "Imported text",
    ]
    assert collision.hook_id not in library.selected_ids
    assert not library.enabled  # Import does not enable rendering or replace current settings.
    assert library.import_hooks(source_path) == 0
    assert len(library.selected) == 3

    path = tmp_path / "merged.json"
    library.save(path)
    restored = hooks_model.HookLibrary.load(path)
    assert restored.selected_ids == library.selected_ids
    assert restored.selected == library.selected


def test_hook_outline_and_shadow_can_be_disabled_in_render_graph(tmp_path):
    (tmp_path / "image.png").touch()
    timeline = Timeline(
        width=320, height=640, frame_rate=10,
        items=[TimelineItem(str(tmp_path / "image.png"), TimelineItemKind.IMAGE, 0, 4)],
    )
    library = hooks_model.HookLibrary()
    library.style = replace(library.style, shadow_x=3, shadow_y=4)
    library.text_effect_layers = [TextEffectLayer("drop-shadow", 0.6, radius=0)]
    styled = build_ffmpeg_command(
        library.apply(timeline, "A hook"), tmp_path / "styled.mp4", ffmpeg_path="ffmpeg"
    ).filter_complex
    assert "borderw=2" in styled
    assert "shadowx=3" in styled and "shadowy=4" in styled
    library.style = replace(library.style, outline_width=0, shadow_x=0, shadow_y=0)
    library.text_effect_layers = [
        replace(layer, enabled=False) for layer in library.text_effect_layers
    ]
    plain = build_ffmpeg_command(
        library.apply(timeline, "A hook"), tmp_path / "plain.mp4", ffmpeg_path="ffmpeg"
    ).filter_complex
    assert "borderw=" not in plain
    assert "shadowx=" not in plain and "shadowy=" not in plain
    assert "tshadow" not in plain
