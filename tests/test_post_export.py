from __future__ import annotations

import csv
from datetime import date, time

import pytest

from aesthetic_studio.publishing import plan_campaign
from aesthetic_studio.text.hooks import Hook, HookLibrary
from aesthetic_studio.text.post_export import (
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
