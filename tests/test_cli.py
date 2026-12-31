"""Tests for the Aesthetic Studio command-line interface."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PIL import Image

from aesthetic_studio.audio.analysis import AudioAnalysis, SyncEvent, SyncEventType
from aesthetic_studio.cli import main
from aesthetic_studio.media.library import MediaLibrary
from aesthetic_studio.media.models import MediaAsset, MediaKind


def test_scan_command_emits_json_and_persists_library(tmp_path: Path, capsys) -> None:
    Image.new("RGB", (64, 36)).save(tmp_path / "cover.png")
    library_path = tmp_path / "library.json"

    exit_code = main(["scan", str(tmp_path), "--json", "--library", str(library_path)])

    output = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    assert output["summary"]["scanned_count"] == 1
    assert output["summary"]["newly_added_count"] == 1
    assert output["assets"][0]["kind"] == "image"
    assert output["assets"][0]["width"] == 64
    assert len(MediaLibrary.load(library_path).assets) == 1


def test_scan_command_reports_missing_path(tmp_path: Path, capsys) -> None:
    library_path = tmp_path / "library.json"
    exit_code = main(
        ["scan", str(tmp_path / "missing"), "--library", str(library_path)]
    )

    output = capsys.readouterr().out
    assert exit_code == 1
    assert "Path does not exist" in output


def test_validate_command_reports_missing_asset_as_json(tmp_path: Path, capsys) -> None:
    library = MediaLibrary(
        {
            "missing": MediaAsset(
                asset_id="missing",
                path=str(tmp_path / "missing.png"),
                kind=MediaKind.IMAGE,
                file_size_bytes=100,
            )
        }
    )
    library_path = tmp_path / "library.json"
    library.save(library_path)

    exit_code = main(["validate", "--library", str(library_path), "--json"])

    output = json.loads(capsys.readouterr().out)
    assert exit_code == 1
    assert output["summary"]["error_count"] == 1
    assert output["issues"][0]["code"] == "missing_file"


def test_thumbnails_command_generates_image_preview(tmp_path: Path, capsys) -> None:
    source = tmp_path / "cover.png"
    Image.new("RGB", (64, 36)).save(source)
    from aesthetic_studio.media.probe import probe_media

    library = MediaLibrary({probe_media(source).asset_id: probe_media(source)})
    library_path = tmp_path / "library.json"
    output_dir = tmp_path / "thumbnails"
    library.save(library_path)

    exit_code = main(
        [
            "thumbnails",
            "--library",
            str(library_path),
            "--output-dir",
            str(output_dir),
            "--json",
        ]
    )

    output = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    assert output["summary"]["generated_count"] == 1
    assert Path(output["thumbnails"][0]["thumbnail"]).is_file()


def test_thumbnails_command_rejects_invalid_size(tmp_path: Path, capsys) -> None:
    library_path = tmp_path / "library.json"
    MediaLibrary().save(library_path)

    exit_code = main(["thumbnails", "--library", str(library_path), "--size", "wide"])

    assert exit_code == 2
    assert "--size must be two positive integers" in capsys.readouterr().out


def test_generate_command_uses_music_duration_and_attaches_soundtrack(
    tmp_path: Path, capsys, monkeypatch
) -> None:
    from aesthetic_studio.media.models import MediaAsset, MediaKind
    from aesthetic_studio.project.models import Timeline

    image_path = tmp_path / "cover.png"
    Image.new("RGB", (64, 36)).save(image_path)
    from aesthetic_studio.media.probe import probe_media

    image = probe_media(image_path)
    library_path = tmp_path / "library.json"
    MediaLibrary({image.asset_id: image}).save(library_path)

    music_path = tmp_path / "track.mp3"
    music_path.write_bytes(b"fake audio")
    music = MediaAsset(
        asset_id="music",
        path=str(music_path.resolve()),
        kind=MediaKind.AUDIO,
        file_size_bytes=100,
        duration_seconds=12.5,
        audio_codec="mp3",
        has_audio=True,
    )
    monkeypatch.setattr("aesthetic_studio.cli.load_music_asset", lambda path: music)
    output_path = tmp_path / "project.json"

    exit_code = main(
        [
            "generate",
            "--audio",
            str(music_path),
            "--library",
            str(library_path),
            "--output",
            str(output_path),
            "--color-brightness",
            "0.1",
            "--color-contrast",
            "1.2",
            "--color-saturation",
            "0.8",
            "--color-gamma",
            "1.1",
            "--blur",
            "2.5",
            "--grain",
            "24",
            "--json",
        ]
    )

    summary = json.loads(capsys.readouterr().out)
    timeline = Timeline.load(output_path)
    assert exit_code == 0
    assert summary["duration_seconds"] == 12.5
    assert summary["soundtrack"] == music.path
    assert summary["soundtrack_duration_seconds"] == 12.5
    assert len(timeline.audio_tracks) == 1
    assert timeline.audio_tracks[0].source_path == music.path
    assert timeline.duration_seconds == 12.5
    assert timeline.color_brightness == pytest.approx(0.1)
    assert timeline.color_contrast == pytest.approx(1.2)
    assert timeline.color_saturation == pytest.approx(0.8)
    assert timeline.color_gamma == pytest.approx(1.1)
    assert timeline.blur_sigma == pytest.approx(2.5)
    assert timeline.grain_strength == pytest.approx(24)
    assert summary["grain_strength"] == pytest.approx(24)


def test_generate_command_can_trim_music_with_explicit_duration(
    tmp_path: Path, capsys, monkeypatch
) -> None:
    from aesthetic_studio.media.models import MediaAsset, MediaKind
    from aesthetic_studio.project.models import Timeline

    image_path = tmp_path / "cover.png"
    Image.new("RGB", (64, 36)).save(image_path)
    from aesthetic_studio.media.probe import probe_media

    image = probe_media(image_path)
    library_path = tmp_path / "library.json"
    MediaLibrary({image.asset_id: image}).save(library_path)

    music_path = tmp_path / "track.mp3"
    music_path.write_bytes(b"fake audio")
    music = MediaAsset(
        asset_id="music",
        path=str(music_path.resolve()),
        kind=MediaKind.AUDIO,
        file_size_bytes=100,
        duration_seconds=20,
        audio_codec="mp3",
        has_audio=True,
    )
    monkeypatch.setattr("aesthetic_studio.cli.load_music_asset", lambda path: music)
    output_path = tmp_path / "trimmed.json"

    exit_code = main(
        [
            "generate",
            "--audio",
            str(music_path),
            "--duration",
            "10",
            "--audio-volume",
            "0.8",
            "--audio-fade-in",
            "1",
            "--audio-fade-out",
            "2",
            "--library",
            str(library_path),
            "--output",
            str(output_path),
        ]
    )

    timeline = Timeline.load(output_path)
    output = capsys.readouterr().out
    assert exit_code == 0
    assert "Duration: 10.00s" in output
    assert timeline.audio_tracks[0].duration_seconds == 10
    assert timeline.audio_tracks[0].volume == 0.8
    assert timeline.audio_tracks[0].fade_in_seconds == 1
    assert timeline.audio_tracks[0].fade_out_seconds == 2


def test_generate_command_applies_visual_fades_to_generated_items(
    tmp_path: Path, capsys
) -> None:
    from aesthetic_studio.project.models import Timeline

    image_path = tmp_path / "cover.png"
    Image.new("RGB", (64, 36)).save(image_path)
    from aesthetic_studio.media.probe import probe_media

    image = probe_media(image_path)
    library_path = tmp_path / "library.json"
    MediaLibrary({image.asset_id: image}).save(library_path)
    output_path = tmp_path / "faded.json"

    exit_code = main(
        [
            "generate", "--duration", "5", "--image-min", "5", "--image-max", "5",
            "--library", str(library_path), "--output", str(output_path),
            "--visual-fade-in", "0.25",
            "--visual-fade-out", "0.5",
        ]
    )

    timeline = Timeline.load(output_path)
    assert exit_code == 0
    assert timeline.items
    assert all(item.fade_in_seconds == 0.25 for item in timeline.items)
    assert all(item.fade_out_seconds == 0.5 for item in timeline.items)


def test_generate_command_rejects_visual_fades_longer_than_item(tmp_path: Path, capsys) -> None:
    image_path = tmp_path / "cover.png"
    Image.new("RGB", (64, 36)).save(image_path)
    from aesthetic_studio.media.probe import probe_media

    image = probe_media(image_path)
    library_path = tmp_path / "library.json"
    MediaLibrary({image.asset_id: image}).save(library_path)

    exit_code = main([
        "generate", "--duration", "2", "--image-min", "2", "--image-max", "2",
        "--library", str(library_path), "--visual-fade-in", "1.5",
        "--visual-fade-out", "1",
    ])

    assert exit_code == 1
    assert "Visual fades cannot exceed the item duration" in capsys.readouterr().out


def test_generate_command_requires_duration_or_audio(
    tmp_path: Path, capsys
) -> None:
    image_path = tmp_path / "cover.png"
    Image.new("RGB", (64, 36)).save(image_path)
    from aesthetic_studio.media.probe import probe_media

    image = probe_media(image_path)
    library_path = tmp_path / "library.json"
    MediaLibrary({image.asset_id: image}).save(library_path)

    exit_code = main(["generate", "--library", str(library_path)])

    assert exit_code == 1
    assert "Provide --audio" in capsys.readouterr().out


def test_replace_command_preserves_timing_and_saves_separate_project(
    tmp_path: Path, capsys
) -> None:
    from aesthetic_studio.project.models import Timeline, TimelineItem, TimelineItemKind

    original = tmp_path / "original.jpg"
    replacement = tmp_path / "replacement.jpg"
    original.touch()
    replacement.touch()
    library_path = tmp_path / "library.json"
    replacement_asset = MediaAsset(
        asset_id="replacement-image",
        path=str(replacement),
        kind=MediaKind.IMAGE,
        file_size_bytes=100,
    )
    MediaLibrary({"replacement-image": replacement_asset}).save(library_path)
    project_path = tmp_path / "project.json"
    Timeline(
        items=[
            TimelineItem(
                source_path=str(original),
                kind=TimelineItemKind.IMAGE,
                start_seconds=4,
                duration_seconds=6,
                fade_in_seconds=1,
                fade_out_seconds=2,
                image_motion="zoom-in",
                locked=True,
            )
        ]
    ).save(project_path)
    output_path = tmp_path / "replaced.json"

    exit_code = main([
        "replace", str(project_path), "--item", "1",
        "--asset-id", "replacement-image", "--library", str(library_path),
        "--output", str(output_path), "--json",
    ])

    report = json.loads(capsys.readouterr().out)
    saved = Timeline.load(output_path).items[0]
    unchanged = Timeline.load(project_path).items[0]
    assert exit_code == 0
    assert report["asset_id"] == "replacement-image"
    assert saved.source_path == str(replacement)
    assert saved.start_seconds == 4
    assert saved.duration_seconds == 6
    assert saved.fade_in_seconds == 1
    assert saved.fade_out_seconds == 2
    assert saved.image_motion == "zoom-in"
    assert saved.locked is True
    assert unchanged.source_path == str(original)


def test_replace_command_rejects_kind_mismatch(tmp_path: Path, capsys) -> None:
    from aesthetic_studio.project.models import Timeline, TimelineItem, TimelineItemKind

    source = tmp_path / "source.jpg"
    source.touch()
    video = tmp_path / "replacement.mp4"
    video.touch()
    library_path = tmp_path / "library.json"
    MediaLibrary({
        "video": MediaAsset(
            asset_id="video",
            path=str(video),
            kind=MediaKind.VIDEO,
            file_size_bytes=100,
            duration_seconds=20,
        )
    }).save(library_path)
    project = tmp_path / "project.json"
    Timeline(items=[
        TimelineItem(
            source_path=str(source),
            kind=TimelineItemKind.IMAGE,
            start_seconds=0,
            duration_seconds=3,
        )
    ]).save(project)

    exit_code = main([
        "replace", str(project), "--item", "1", "--asset-id", "video",
        "--library", str(library_path),
    ])

    assert exit_code == 1
    assert "does not match timeline item kind" in capsys.readouterr().out


def test_replace_command_validates_video_source_range(tmp_path: Path, capsys) -> None:
    from aesthetic_studio.project.models import Timeline, TimelineItem, TimelineItemKind

    original = tmp_path / "original.mp4"
    replacement = tmp_path / "replacement.mp4"
    original.touch()
    replacement.touch()
    library_path = tmp_path / "library.json"
    MediaLibrary({
        "short-video": MediaAsset(
            asset_id="short-video",
            path=str(replacement),
            kind=MediaKind.VIDEO,
            file_size_bytes=100,
            duration_seconds=5,
        )
    }).save(library_path)
    project = tmp_path / "project.json"
    Timeline(items=[
        TimelineItem(
            source_path=str(original),
            kind=TimelineItemKind.VIDEO,
            start_seconds=0,
            duration_seconds=4,
            source_in_seconds=0,
        )
    ]).save(project)

    exit_code = main([
        "replace", str(project), "--item", "1", "--asset-id", "short-video",
        "--library", str(library_path), "--source-in", "2",
    ])

    assert exit_code == 1
    assert "does not contain the requested timeline duration" in capsys.readouterr().out


def test_replace_command_rejects_existing_output_without_overwrite(
    tmp_path: Path, capsys
) -> None:
    source = tmp_path / "source.jpg"
    replacement = tmp_path / "replacement.jpg"
    source.touch()
    replacement.touch()
    library_path = tmp_path / "library.json"
    MediaLibrary({
        "replacement": MediaAsset(
            asset_id="replacement",
            path=str(replacement),
            kind=MediaKind.IMAGE,
            file_size_bytes=100,
        )
    }).save(library_path)
    project = tmp_path / "project.json"
    from aesthetic_studio.project.models import Timeline, TimelineItem, TimelineItemKind
    Timeline(items=[
        TimelineItem(source_path=str(source), kind=TimelineItemKind.IMAGE,
                     start_seconds=0, duration_seconds=1)
    ]).save(project)
    output = tmp_path / "existing.json"
    output.write_text("keep me", encoding="utf-8")

    exit_code = main([
        "replace", str(project), "--item", "1", "--asset-id", "replacement",
        "--library", str(library_path), "--output", str(output),
    ])

    assert exit_code == 1
    assert output.read_text(encoding="utf-8") == "keep me"
    assert "pass --overwrite" in capsys.readouterr().out


def test_lock_command_sets_locked_flag_and_preserves_original(
    tmp_path: Path, capsys
) -> None:
    from aesthetic_studio.project.models import Timeline, TimelineItem, TimelineItemKind

    source = tmp_path / "source.jpg"
    source.touch()
    project = tmp_path / "project.json"
    Timeline(items=[
        TimelineItem(
            source_path=str(source),
            kind=TimelineItemKind.IMAGE,
            start_seconds=2,
            duration_seconds=3,
        )
    ]).save(project)
    output = tmp_path / "locked.json"

    exit_code = main(
        ["lock", str(project), "--item", "1", "--output", str(output), "--json"]
    )

    report = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    assert report["locked"] is True
    assert Timeline.load(output).items[0].locked is True
    assert Timeline.load(project).items[0].locked is False


def test_unlock_command_clears_locked_flag(tmp_path: Path, capsys) -> None:
    from aesthetic_studio.project.models import Timeline, TimelineItem, TimelineItemKind

    source = tmp_path / "source.jpg"
    source.touch()
    project = tmp_path / "project.json"
    Timeline(items=[
        TimelineItem(
            source_path=str(source),
            kind=TimelineItemKind.IMAGE,
            start_seconds=0,
            duration_seconds=2,
            locked=True,
        )
    ]).save(project)
    output = tmp_path / "unlocked.json"

    exit_code = main(["unlock", str(project), "--item", "1", "--output", str(output)])

    assert exit_code == 0
    assert Timeline.load(output).items[0].locked is False
    assert Timeline.load(project).items[0].locked is True
    assert "now unlocked" in capsys.readouterr().out


def test_lock_command_rejects_out_of_range_item(tmp_path: Path, capsys) -> None:
    from aesthetic_studio.project.models import Timeline

    project = tmp_path / "empty.json"
    Timeline().save(project)

    exit_code = main(["lock", str(project), "--item", "1"])

    assert exit_code == 1
    assert "does not exist" in capsys.readouterr().out


def test_lock_command_protects_existing_output(tmp_path: Path, capsys) -> None:
    from aesthetic_studio.project.models import Timeline, TimelineItem, TimelineItemKind

    source = tmp_path / "source.jpg"
    source.touch()
    project = tmp_path / "project.json"
    Timeline(items=[
        TimelineItem(
            source_path=str(source),
            kind=TimelineItemKind.IMAGE,
            start_seconds=0,
            duration_seconds=1,
        )
    ]).save(project)
    output = tmp_path / "existing.json"
    output.write_text("keep me", encoding="utf-8")

    exit_code = main([
        "lock", str(project), "--item", "1", "--output", str(output)
    ])

    assert exit_code == 1
    assert output.read_text(encoding="utf-8") == "keep me"
    assert "pass --overwrite" in capsys.readouterr().out


def test_lock_command_rejects_redundant_state_change(tmp_path: Path, capsys) -> None:
    from aesthetic_studio.project.models import Timeline, TimelineItem, TimelineItemKind

    source = tmp_path / "source.jpg"
    source.touch()
    project = tmp_path / "project.json"
    Timeline(items=[
        TimelineItem(
            source_path=str(source),
            kind=TimelineItemKind.IMAGE,
            start_seconds=0,
            duration_seconds=1,
            locked=True,
        )
    ]).save(project)

    exit_code = main(["lock", str(project), "--item", "1"])

    assert exit_code == 1
    assert "already locked" in capsys.readouterr().out


def test_inspect_command_reports_timeline_as_json(tmp_path: Path, capsys) -> None:
    from aesthetic_studio.project.models import (
        AudioTrack,
        TextOverlay,
        Timeline,
        TimelineItem,
        TimelineItemKind,
    )

    image = tmp_path / "still.jpg"
    video = tmp_path / "clip.mp4"
    image.touch()
    video.touch()
    project = tmp_path / "inspect-me.json"
    Timeline(
        name="Inspection example",
        width=1280,
        height=720,
        frame_rate=25,
        items=[
            TimelineItem(
                source_path=str(image),
                kind=TimelineItemKind.IMAGE,
                start_seconds=0,
                duration_seconds=3,
                image_motion="zoom-in",
            ),
            TimelineItem(
                source_path=str(video),
                kind=TimelineItemKind.VIDEO,
                start_seconds=3,
                duration_seconds=7,
                source_in_seconds=2,
            ),
        ],
        audio_tracks=[
            AudioTrack(
                source_path=str(tmp_path / "song.mp3"),
                start_seconds=0,
                duration_seconds=10,
                volume=0.8,
            )
        ],
        text_overlays=[
            TextOverlay(text="Artist - Track", start_seconds=1, duration_seconds=3)
        ],
    ).save(project)

    exit_code = main(["inspect", str(project), "--json"])

    report = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    assert report["project_name"] == "Inspection example"
    assert report["duration_seconds"] == 10
    assert report["resolution"] == {"width": 1280, "height": 720}
    assert report["summary"]["item_count"] == 2
    assert report["summary"]["image_ratio"] == 0.3
    assert report["summary"]["video_ratio"] == 0.7
    assert report["summary"]["audio_track_count"] == 1
    assert report["summary"]["text_overlay_count"] == 1
    assert report["items"][0]["image_motion"] == "zoom-in"
    assert report["items"][1]["source_in_seconds"] == 2
    assert report["audio_tracks"][0]["volume"] == 0.8


def test_inspect_command_prints_readable_timeline(tmp_path: Path, capsys) -> None:
    from aesthetic_studio.project.models import Timeline, TimelineItem, TimelineItemKind

    source = tmp_path / "cover.jpg"
    source.touch()
    project = tmp_path / "readable.json"
    Timeline(
        name="Readable",
        items=[
            TimelineItem(
                source_path=str(source),
                kind=TimelineItemKind.IMAGE,
                start_seconds=0,
                duration_seconds=4,
                image_motion="pan-left",
            )
        ],
    ).save(project)

    exit_code = main(["inspect", str(project)])

    output = capsys.readouterr().out
    assert exit_code == 0
    assert "Project: Readable" in output
    assert "Image share: 100.0%" in output
    assert "cover.jpg" in output
    assert "motion: pan-left" in output


def test_inspect_command_reports_invalid_project(tmp_path: Path, capsys) -> None:
    project = tmp_path / "broken.json"
    project.write_text("{invalid", encoding="utf-8")

    exit_code = main(["inspect", str(project)])

    assert exit_code == 1
    assert "ERROR:" in capsys.readouterr().out


def test_render_command_loads_project_and_emits_json_summary(
    tmp_path: Path, capsys, monkeypatch
) -> None:
    from aesthetic_studio.project.models import Timeline, TimelineItem, TimelineItemKind
    from aesthetic_studio.rendering import FFmpegRenderResult

    source = tmp_path / "source.jpg"
    source.touch()
    project_path = tmp_path / "project.json"
    Timeline(
        width=640,
        height=360,
        items=[
            TimelineItem(
                source_path=str(source),
                kind=TimelineItemKind.IMAGE,
                start_seconds=0,
                duration_seconds=3,
            )
        ],
    ).save(project_path)
    expected = FFmpegRenderResult(
        output_path=str((tmp_path / "render.mp4").resolve()),
        duration_seconds=3,
        file_size_bytes=2048,
        width=640,
        height=360,
        has_audio=False,
        command=("ffmpeg",),
    )
    calls = {}

    def fake_render(timeline, output_path, **kwargs):
        calls["timeline"] = timeline
        calls["output_path"] = output_path
        calls["kwargs"] = kwargs
        return expected

    monkeypatch.setattr("aesthetic_studio.cli.render_timeline", fake_render)

    exit_code = main(
        [
            "render",
            str(project_path),
            "--output",
            str(tmp_path / "render.mp4"),
            "--ffmpeg",
            "ffmpeg.exe",
            "--ffprobe",
            "ffprobe.exe",
            "--timeout",
            "60",
            "--json",
        ]
    )

    summary = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    assert summary["output"] == expected.output_path
    assert summary["duration_seconds"] == 3
    assert summary["file_size_bytes"] == 2048
    assert summary["has_audio"] is False
    assert calls["timeline"].width == 640
    assert calls["output_path"] == str(tmp_path / "render.mp4")
    assert calls["kwargs"] == {
        "ffmpeg_path": "ffmpeg.exe",
        "ffprobe_path": "ffprobe.exe",
        "timeout_seconds": 60,
        "overwrite": False,
    }


def test_render_command_uses_default_output_path(
    tmp_path: Path, capsys, monkeypatch
) -> None:
    from aesthetic_studio.project.models import Timeline, TimelineItem, TimelineItemKind
    from aesthetic_studio.rendering import FFmpegRenderResult

    source = tmp_path / "source.jpg"
    source.touch()
    project_path = tmp_path / "my-project.json"
    Timeline(
        items=[
            TimelineItem(
                source_path=str(source),
                kind=TimelineItemKind.IMAGE,
                start_seconds=0,
                duration_seconds=1,
            )
        ]
    ).save(project_path)
    monkeypatch.setattr(
        "aesthetic_studio.cli.render_timeline",
        lambda timeline, output_path, **kwargs: FFmpegRenderResult(
            output_path=str(Path(output_path).resolve()),
            duration_seconds=1,
            file_size_bytes=100,
            width=1920,
            height=1080,
            has_audio=False,
            command=("ffmpeg",),
        ),
    )

    exit_code = main(["render", str(project_path)])

    assert exit_code == 0
    assert ".local/renders/my-project.mp4" in capsys.readouterr().out


def test_render_command_reports_invalid_project(tmp_path: Path, capsys) -> None:
    project_path = tmp_path / "invalid.json"
    project_path.write_text("{invalid json", encoding="utf-8")

    exit_code = main(["render", str(project_path)])

    assert exit_code == 1
    assert "Could not load timeline" in capsys.readouterr().out


def test_render_command_reports_renderer_error(tmp_path: Path, capsys, monkeypatch) -> None:
    from aesthetic_studio.project.models import Timeline, TimelineItem, TimelineItemKind
    from aesthetic_studio.rendering import FFmpegRenderError

    source = tmp_path / "source.jpg"
    source.touch()
    project_path = tmp_path / "project.json"
    Timeline(
        items=[
            TimelineItem(
                source_path=str(source),
                kind=TimelineItemKind.IMAGE,
                start_seconds=0,
                duration_seconds=1,
            )
        ]
    ).save(project_path)
    monkeypatch.setattr(
        "aesthetic_studio.cli.render_timeline",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            FFmpegRenderError("synthetic render failure")
        ),
    )

    exit_code = main(["render", str(project_path)])

    assert exit_code == 1
    assert "synthetic render failure" in capsys.readouterr().out


def test_generate_command_syncs_to_detected_soundtrack_events(
    tmp_path: Path, capsys, monkeypatch
) -> None:
    from aesthetic_studio.media.probe import probe_media
    from aesthetic_studio.project.models import Timeline

    image_path = tmp_path / "cover.png"
    Image.new("RGB", (64, 36)).save(image_path)
    image = probe_media(image_path)
    library_path = tmp_path / "library.json"
    MediaLibrary({image.asset_id: image}).save(library_path)

    music_path = tmp_path / "track.mp3"
    music_path.write_bytes(b"fake audio")
    music = MediaAsset(
        asset_id="music",
        path=str(music_path.resolve()),
        kind=MediaKind.AUDIO,
        file_size_bytes=100,
        duration_seconds=6,
        audio_codec="mp3",
        has_audio=True,
    )
    analysis = AudioAnalysis(
        source_path=str(music_path),
        duration_seconds=6,
        events=[
            SyncEvent(1.9, SyncEventType.BEAT, event_id="beat-one"),
            SyncEvent(4.1, SyncEventType.ONSET, event_id="onset-two"),
        ],
        tempo_bpm=120,
        analysis_method="test",
    )
    monkeypatch.setattr("aesthetic_studio.cli.load_music_asset", lambda path: music)
    calls = {}
    def fake_analyze(path):
        calls["path"] = path
        return analysis
    monkeypatch.setattr("aesthetic_studio.cli.analyze_audio_file", fake_analyze)
    output_path = tmp_path / "synced.json"

    exit_code = main([
        "generate", "--audio", str(music_path), "--sync-to-audio",
        "--sync-interval", "2", "--sync-tolerance", "0.2",
        "--sync-min-gap", "0.5", "--video-ratio", "0",
        "--visual-coherence-weight", "0.65",
        "--library", str(library_path), "--output", str(output_path), "--json",
    ])

    report = json.loads(capsys.readouterr().out)
    timeline = Timeline.load(output_path)
    assert exit_code == 0
    assert calls["path"] == str(music_path)
    assert report["audio_sync_enabled"] is True
    assert report["audio_sync_tempo_bpm"] == 120
    assert report["audio_sync_event_count"] == 2
    assert report["visual_coherence_weight"] == pytest.approx(0.65)
    assert [item.duration_seconds for item in timeline.items] == pytest.approx(
        [1.9, 2.2, 1.9]
    )
    assert len(timeline.audio_tracks) == 1


def test_generate_command_requires_audio_for_sync_mode(tmp_path: Path, capsys) -> None:
    exit_code = main([
        "generate", "--duration", "6", "--sync-to-audio",
        "--library", str(tmp_path / "missing-library.json"),
    ])

    assert exit_code == 1
    assert "--sync-to-audio requires --audio" in capsys.readouterr().out


def test_generate_command_reports_missing_audio_analysis_extra(
    tmp_path: Path, capsys, monkeypatch
) -> None:
    from aesthetic_studio.audio.detection import AudioAnalysisDependencyError

    image_path = tmp_path / "cover.png"
    Image.new("RGB", (64, 36)).save(image_path)
    from aesthetic_studio.media.probe import probe_media
    image = probe_media(image_path)
    library_path = tmp_path / "library.json"
    MediaLibrary({image.asset_id: image}).save(library_path)
    music_path = tmp_path / "track.mp3"
    music_path.write_bytes(b"fake audio")
    music = MediaAsset(
        asset_id="music",
        path=str(music_path.resolve()),
        kind=MediaKind.AUDIO,
        file_size_bytes=100,
        duration_seconds=6,
        audio_codec="mp3",
        has_audio=True,
    )
    monkeypatch.setattr("aesthetic_studio.cli.load_music_asset", lambda path: music)
    monkeypatch.setattr(
        "aesthetic_studio.cli.analyze_audio_file",
        lambda path: (_ for _ in ()).throw(
            AudioAnalysisDependencyError("install audio-analysis extra")
        ),
    )

    exit_code = main([
        "generate", "--audio", str(music_path), "--sync-to-audio",
        "--library", str(library_path), "--output", str(tmp_path / "project.json"),
    ])

    assert exit_code == 1
    assert "install audio-analysis extra" in capsys.readouterr().out


def test_analyze_visuals_command_persists_descriptors_and_skips_cached_assets(
    tmp_path: Path, capsys
) -> None:
    from aesthetic_studio.media.probe import probe_media

    source = tmp_path / "cover.png"
    Image.new("RGB", (80, 40), "navy").save(source)
    asset = probe_media(source)
    library_path = tmp_path / "library.json"
    MediaLibrary({asset.asset_id: asset}).save(library_path)

    first_exit = main(["analyze-visuals", "--library", str(library_path), "--json"])
    first = json.loads(capsys.readouterr().out)
    restored = MediaLibrary.load(library_path).assets[asset.asset_id]

    second_exit = main(["analyze-visuals", "--library", str(library_path), "--json"])
    second = json.loads(capsys.readouterr().out)

    assert first_exit == 0
    assert first["summary"]["analyzed_count"] == 1
    assert first["analyzed"][0]["brightness"] == pytest.approx(0.06, abs=0.03)
    assert restored.visual_analysis_version == 1
    assert len(restored.visual_dominant_colors) > 0
    assert len(restored.visual_color_distribution) == 9
    assert second_exit == 0
    assert second["summary"]["analyzed_count"] == 0
    assert second["summary"]["skipped_count"] == 1
    assert second["skipped"][0]["reason"] == "already_analyzed"


def test_analyze_visuals_command_force_recomputes_cached_descriptors(
    tmp_path: Path, capsys
) -> None:
    from aesthetic_studio.media.probe import probe_media

    source = tmp_path / "cover.png"
    Image.new("RGB", (80, 40), "navy").save(source)
    asset = probe_media(source)
    asset.visual_analysis_version = 1
    asset.visual_brightness = 0.1
    library_path = tmp_path / "library.json"
    MediaLibrary({asset.asset_id: asset}).save(library_path)

    exit_code = main(["analyze-visuals", "--library", str(library_path), "--force", "--json"])
    output = json.loads(capsys.readouterr().out)

    assert exit_code == 0
    assert output["summary"]["analyzed_count"] == 1
    assert output["summary"]["skipped_count"] == 0


def test_generate_command_filters_sources_by_collection_and_tag_expression(
    tmp_path: Path, capsys
) -> None:
    from aesthetic_studio.media.models import MediaAsset, MediaKind
    from aesthetic_studio.project.models import Timeline

    forest_path = tmp_path / "forest.jpg"
    ocean_path = tmp_path / "ocean.jpg"
    city_path = tmp_path / "city.jpg"
    for path in (forest_path, ocean_path, city_path):
        Image.new("RGB", (64, 36)).save(path)

    forest = MediaAsset(
        asset_id="forest", path=str(forest_path), kind=MediaKind.IMAGE,
        file_size_bytes=100, tags=["Nature", "Green"],
    )
    ocean = MediaAsset(
        asset_id="ocean", path=str(ocean_path), kind=MediaKind.IMAGE,
        file_size_bytes=100, tags=["nature", "Blue"],
    )
    city = MediaAsset(
        asset_id="city", path=str(city_path), kind=MediaKind.IMAGE,
        file_size_bytes=100, tags=["Urban", "Green"],
    )
    library = MediaLibrary(
        assets={asset.asset_id: asset for asset in (forest, ocean, city)}
    )
    collection = library.create_collection("Dreamy Nature", collection_id="dreamy")
    library.add_assets_to_collection(collection.collection_id, ["forest", "ocean"])
    library_path = tmp_path / "library.json"
    library.save(library_path)
    output_path = tmp_path / "filtered.json"

    exit_code = main([
        "generate", "--duration", "3", "--image-min", "3", "--image-max", "3",
        "--library", str(library_path), "--output", str(output_path), "--json",
        "--collection", "dreamy nature", "--tag", "NATURE", "--tag", "green",
        "--tag-mode", "all",
    ])

    report = json.loads(capsys.readouterr().out)
    timeline = Timeline.load(output_path)
    assert exit_code == 0
    assert report["source_collection"] == "dreamy nature"
    assert report["source_tags"] == ["NATURE", "green"]
    assert report["source_tag_mode"] == "all"
    assert report["eligible_source_asset_count"] == 1
    assert {item.asset_id for item in timeline.items} == {"forest"}


def test_generate_command_supports_any_tag_matching_and_rejects_empty_filter(
    tmp_path: Path, capsys
) -> None:
    from aesthetic_studio.media.models import MediaAsset, MediaKind
    from aesthetic_studio.project.models import Timeline

    first_path = tmp_path / "first.jpg"
    second_path = tmp_path / "second.jpg"
    Image.new("RGB", (64, 36)).save(first_path)
    Image.new("RGB", (64, 36)).save(second_path)
    first = MediaAsset(
        asset_id="first", path=str(first_path), kind=MediaKind.IMAGE,
        file_size_bytes=100, tags=["nature"],
    )
    second = MediaAsset(
        asset_id="second", path=str(second_path), kind=MediaKind.IMAGE,
        file_size_bytes=100, tags=["urban"],
    )
    library_path = tmp_path / "library.json"
    MediaLibrary({"first": first, "second": second}).save(library_path)
    output_path = tmp_path / "any.json"

    exit_code = main([
        "generate", "--duration", "4", "--image-min", "1", "--image-max", "1",
        "--library", str(library_path), "--output", str(output_path), "--json",
        "--tag", "nature", "--tag", "urban", "--tag-mode", "any",
    ])

    report = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    assert report["eligible_source_asset_count"] == 2
    assert {item.asset_id for item in Timeline.load(output_path).items} == {"first", "second"}

    empty_exit = main([
        "generate", "--duration", "2", "--library", str(library_path),
        "--output", str(tmp_path / "empty.json"), "--collection", "does-not-exist",
    ])
    assert empty_exit == 1
    assert "contains no media assets" in capsys.readouterr().out


def test_generate_command_accepts_category_mix_weights(tmp_path: Path, capsys) -> None:
    from aesthetic_studio.media.probe import probe_media
    from aesthetic_studio.project.models import Timeline

    assets = []
    for category, count in (("Nature", 7), ("Abstract", 3)):
        for index in range(count):
            path = tmp_path / f"{category}-{index}.png"
            Image.new("RGB", (64, 36)).save(path)
            asset = probe_media(path)
            asset.category = category
            assets.append(asset)
    library_path = tmp_path / "library.json"
    MediaLibrary({asset.asset_id: asset for asset in assets}).save(library_path)
    output_path = tmp_path / "category-mix.json"

    exit_code = main([
        "generate", "--duration", "100", "--image-min", "1", "--image-max", "1",
        "--video-ratio", "0", "--no-repeat-window", "0", "--seed", "31",
        "--library", str(library_path), "--output", str(output_path), "--json",
        "--category-weight", "Nature=70", "--category-weight", "Abstract=30",
    ])

    report = json.loads(capsys.readouterr().out)
    timeline = Timeline.load(output_path)
    assert exit_code == 0
    assert report["category_weights"] == {"Nature": 0.7, "Abstract": 0.3}
    nature_count = sum(
        next(asset.category for asset in assets if asset.asset_id == item.asset_id) == "Nature"
        for item in timeline.items
    )
    assert nature_count / len(timeline.items) == pytest.approx(0.7, abs=0.12)


def test_generate_command_rejects_malformed_category_weight(tmp_path: Path, capsys) -> None:
    from aesthetic_studio.media.probe import probe_media

    path = tmp_path / "image.png"
    Image.new("RGB", (64, 36)).save(path)
    asset = probe_media(path)
    library_path = tmp_path / "library.json"
    MediaLibrary({asset.asset_id: asset}).save(library_path)

    exit_code = main([
        "generate", "--duration", "2", "--library", str(library_path),
        "--category-weight", "Nature", "--output", str(tmp_path / "out.json"),
    ])

    assert exit_code == 1
    assert "CATEGORY=WEIGHT" in capsys.readouterr().out



def test_render_command_renders_multiple_seeded_variants(
    tmp_path: Path, capsys, monkeypatch
) -> None:
    from types import SimpleNamespace

    from aesthetic_studio.cli import _run_render
    from aesthetic_studio.media.probe import probe_media
    from aesthetic_studio.project.models import Timeline, TimelineItem, TimelineItemKind
    assets=[]
    for i in range(4):
        path=tmp_path/f"image-{i}.png"
        Image.new("RGB",(64,36)).save(path)
        assets.append(probe_media(path))
    library_path=tmp_path/"library.json"
    MediaLibrary({a.asset_id:a for a in assets}).save(library_path)
    project_path=tmp_path/"template.json"
    Timeline(name="Template",items=[
        TimelineItem(source_path=assets[0].path,kind=TimelineItemKind.IMAGE,
                     start_seconds=0,duration_seconds=2,asset_id=assets[0].asset_id),
        TimelineItem(source_path=assets[1].path,kind=TimelineItemKind.IMAGE,
                     start_seconds=2,duration_seconds=2,asset_id=assets[1].asset_id),
    ]).save(project_path)
    rendered=[]
    def fake_render(timeline, output, **kwargs):
        rendered.append((timeline,Path(output)))
        return SimpleNamespace(output_path=str(output),duration_seconds=timeline.duration_seconds,
            file_size_bytes=100,width=timeline.width,height=timeline.height,
            has_audio=bool(timeline.audio_tracks))
    monkeypatch.setattr("aesthetic_studio.cli.render_timeline",fake_render)
    args=SimpleNamespace(variants=2,project=str(project_path),output=str(tmp_path/"out.mp4"),
        seed_start=10,library=str(library_path),ffmpeg=None,ffprobe=None,timeout=None,
        overwrite=False,json=True)
    assert _run_render(args)==0
    report=json.loads(capsys.readouterr().out)
    assert report["variant_count"]==2
    assert [p.name for _,p in rendered]==["out-001-seed-10.mp4","out-002-seed-11.mp4"]
    assert [(i.start_seconds,i.duration_seconds) for i in rendered[0][0].items] == [
        (i.start_seconds,i.duration_seconds) for i in rendered[1][0].items
    ]
