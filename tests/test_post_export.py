from __future__ import annotations

import csv
from datetime import date, time

import pytest

from aesthetic_studio.publishing import plan_campaign
from aesthetic_studio.text.hooks import Hook, HookLibrary
from aesthetic_studio.text.post_export import (
    FolderPostManifest,
    queued_output_path,
    read_post_manifest,
    write_post_manifest,
)


def test_matching_caption_variables_and_hashtag_limit(tmp_path):
    hook = Hook(
        "For fans of [similar artist]",
        caption="More music for [similar artist]. #Chill #chill",
        hashtags="#indie #music",
    )
    library = HookLibrary(
        [hook], [hook.hook_id], True,
        variables={"similar artist": ["Mac Miller", "Isaiah Rashad"]},
        general_hashtags="#Music #lofi #newmusic #beats",
        hashtag_limit=4,
    )
    path = tmp_path / "library.json"
    library.save(path)
    restored = HookLibrary.load(path)
    seeds = tuple(range(20))
    posts = restored.resolve_posts(seeds)
    assert posts == library.resolve_posts(seeds)
    for post in posts:
        artist = post.text.removeprefix("For fans of ")
        assert f"More music for {artist}." in post.caption
        assert post.hashtags[:3] == ("#Chill", "#indie", "#music")
        assert len(post.hashtags) == 4
        assert post.caption.count("#") == 4
    restored.hashtag_limit = 0
    assert all(not post.hashtags and "#" not in post.caption
               for post in restored.resolve_posts(seeds))
    assert restored.resolve_batch(seeds) == [post.text for post in posts]


def test_caption_only_variable_is_validated_and_legacy_hook_gets_caption():
    hook = Hook("A hook", caption="Listen to [song title]")
    library = HookLibrary([hook], [hook.hook_id], True)
    with pytest.raises(ValueError, match="song title"):
        library.resolve_posts((1,))
    legacy = Hook("Classic hook")
    library = HookLibrary([legacy], [legacy.hook_id], True)
    assert library.resolve_posts((1,))[0].caption.startswith("Classic hook")
    library.enabled = False
    assert library.resolve_posts((1, 2)) == [None, None]


def test_manifest_roundtrip_and_publishing_keeps_captions_attached(tmp_path):
    path = tmp_path / "song-hooks-captions.csv"
    rows = []
    for index, seed in enumerate((777, -123), 1):
        output = queued_output_path(tmp_path / "song.mp4", index, seed)
        output.touch()
        rows.append(dict(queue_number=index, filename=output.name, seed=seed,
                         hook=f"Hook {index}", caption=f"Caption {index}\n\n#music",
                         hashtags="#music"))
    write_post_manifest(path, rows[:1])
    assert len(read_post_manifest(path)) == 1
    write_post_manifest(path, rows)
    with path.open(encoding="utf-8-sig", newline="") as stream:
        assert [row["filename"] for row in csv.DictReader(stream)] == [
            "song-001-seed-777.mp4", "song-002-seed--123.mp4",
        ]
    pairs = read_post_manifest(path)
    videos = [video for video, _ in pairs]
    planned = plan_campaign(
        "Song", videos, ["Instagram", "TikTok"], date(2026, 12, 30),
        1, {2}, [time(12), time(18)], [], "Random", "Europe/Berlin",
        video_captions=dict(pairs),
    )
    assert [row[-1] for row in planned] == [rows[0]["caption"]] * 2 + [rows[1]["caption"]] * 2


def test_track_metadata_snapshot_overrides_checked_values_without_mutating_library():
    hook = Hook(
        "Try [song title]",
        caption="[song title] by [artist name] — for fans of [similar artist]."
    )
    library = HookLibrary(
        [hook], [hook.hook_id], True,
        variables={"song title": ["Old", "Other"], "artist name": ["Old Artist"],
                   "similar artist": ["Mac Miller"]},
        variable_selections={"song title": ["Old"], "artist name": []},
    )
    before = library.to_dict()
    snapshot = library.with_track_metadata(artist_name="  New Artist  ", song_title=" New Track ")
    assert len(snapshot.active_variables["song title"]) == 1
    assert snapshot.active_variables["artist name"] == ["New Artist"]
    posts = snapshot.resolve_posts(tuple(range(20)))
    assert all(post.text == "Try New Track" for post in posts)
    assert all(post.caption == "New Track by New Artist — for fans of Mac Miller."
               for post in posts)
    assert library.to_dict() == before
    assert library.active_variables["artist name"] == []
    assert library.with_track_metadata(song_title="   ").active_variables["song title"] == ["Old"]


def _caption_row(tmp_path, name, queue=1, seed=10, caption="Caption"):
    output = queued_output_path(tmp_path / f"{name}.mp4", queue, seed)
    output.touch()
    return dict(queue_number=queue, filename=output.name, seed=seed,
                hook="Hook", caption=caption, hashtags="#music")


def test_render_folder_appends_two_seven_video_batches(tmp_path):
    for batch, name in enumerate(("Verse", "Chorus"), 1):
        manifest = FolderPostManifest(tmp_path)
        assert manifest.batch_number == batch
        for index in range(1, 8):
            manifest.append(_caption_row(tmp_path, name, index, 100 + index,
                                         caption=f"{name} {index}\n\n#music"))
    assert [path.name for path in tmp_path.glob("*.csv")] == ["hooks-captions.csv"]
    with manifest.path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert [(int(row["batch_number"]), int(row["queue_number"])) for row in rows] == [
        (batch, index) for batch in (1, 2) for index in range(1, 8)
    ]
    assert [row["filename"] for row in rows] == [
        f"{name}-{index:03d}-seed-{100 + index}.mp4"
        for name in ("Verse", "Chorus") for index in range(1, 8)
    ]
    assert [caption for _, caption in read_post_manifest(manifest.path)] == [
        f"{name} {index}\n\n#music" for name in ("Verse", "Chorus") for index in range(1, 8)
    ]


def _write_legacy_manifest(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=(
            "queue_number", "filename", "seed", "hook", "caption", "hashtags",
        ))
        writer.writeheader()
        writer.writerows(rows)


def test_single_legacy_export_is_upgraded_in_place(tmp_path):
    previous = tmp_path / "song-hooks-captions.csv"
    first = _caption_row(tmp_path, "song", caption="old")
    _write_legacy_manifest(previous, [first])
    assert read_post_manifest(previous)[0][1] == "old"
    manifest = FolderPostManifest(tmp_path)
    assert manifest.path == previous and manifest.batch_number == 2
    manifest.append(_caption_row(tmp_path, "chorus", caption="new"))
    assert [path.name for path in tmp_path.glob("*.csv")] == [previous.name]
    assert [caption for _, caption in read_post_manifest(previous)] == ["old", "new"]


def test_multiple_legacy_exports_are_consolidated_after_success(tmp_path):
    import os

    first = tmp_path / "song-hooks-captions.csv"
    second = tmp_path / "song-hooks-captions (1).csv"
    _write_legacy_manifest(first, [_caption_row(tmp_path, "verse", caption="first")])
    _write_legacy_manifest(second, [_caption_row(tmp_path, "chorus", caption="second")])
    os.utime(first, (100, 100))
    os.utime(second, (200, 200))
    old_bytes = second.read_bytes()
    manifest = FolderPostManifest(tmp_path)
    assert manifest.batch_number == 3
    assert second.exists()  # No writes or moves until a video succeeds.
    manifest.append(_caption_row(tmp_path, "bridge", caption="third"))
    assert list(tmp_path.glob("*.csv")) == [first]
    assert (tmp_path / ".caption-manifest-backups" / second.name).read_bytes() == old_bytes
    assert [caption for _, caption in read_post_manifest(first)] == ["first", "second", "third"]
    assert FolderPostManifest(tmp_path).batch_number == 4


def test_overwritten_video_replaces_caption_but_other_rows_stay(tmp_path):
    manifest = FolderPostManifest(tmp_path)
    manifest.append(_caption_row(tmp_path, "song", 1, caption="old"))
    manifest.append(_caption_row(tmp_path, "song", 2, caption="keep"))
    next_batch = FolderPostManifest(tmp_path)
    next_batch.append(_caption_row(tmp_path, "song", 1, caption="replacement"))
    assert [caption for _, caption in read_post_manifest(next_batch.path)] == [
        "keep", "replacement",
    ]
    with next_batch.path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert [(row["batch_number"], row["queue_number"]) for row in rows] == [
        ("1", "2"), ("2", "1")
    ]


def test_folder_manifest_never_overwrites_an_unexpected_edit(tmp_path):
    manifest = FolderPostManifest(tmp_path)
    manifest.append(_caption_row(tmp_path, "verse"))
    manifest.path.write_text("Manually edited file", encoding="utf-8")
    with pytest.raises(ValueError, match="changed during rendering"):
        manifest.append(_caption_row(tmp_path, "chorus", 2))
    assert manifest.path.read_text() == "Manually edited file"
    with pytest.raises(ValueError, match="Not an Aesthetic Studio"):
        FolderPostManifest(tmp_path)


def test_retry_after_superseded_manifest_remains_preserves_batch_numbers(tmp_path):
    import os

    primary = tmp_path / "song-hooks-captions.csv"
    leftover = tmp_path / "song-hooks-captions (1).csv"
    first = _caption_row(tmp_path, "verse", caption="first")
    second = _caption_row(tmp_path, "chorus", caption="second")
    write_post_manifest(primary, [first, {**second, "batch_number": 2}])
    _write_legacy_manifest(leftover, [{**second, "caption": "stale caption"}])
    os.utime(primary, (200, 200))
    os.utime(leftover, (100, 100))
    manifest = FolderPostManifest(tmp_path)
    assert manifest.path == primary and manifest.batch_number == 3
    manifest.append(_caption_row(tmp_path, "bridge", caption="third"))
    assert [caption for _, caption in read_post_manifest(primary)] == [
        "first", "second", "third",
    ]


def test_partial_second_batch_does_not_remove_first_batch(tmp_path):
    first = FolderPostManifest(tmp_path)
    first.append(_caption_row(tmp_path, "verse", 1, caption="first"))
    first.append(_caption_row(tmp_path, "verse", 2, caption="second"))
    second = FolderPostManifest(tmp_path)
    second.append(_caption_row(tmp_path, "chorus", 1, caption="third"))
    # Cancellation stops appending rather than writing rows for failed renders.
    third = FolderPostManifest(tmp_path)
    assert third.batch_number == 3
    assert [caption for _, caption in read_post_manifest(third.path)] == [
        "first", "second", "third",
    ]
