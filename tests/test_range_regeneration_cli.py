"""CLI tests for selected-range regeneration."""

from __future__ import annotations

import json
from pathlib import Path

from aesthetic_studio.cli import main
from aesthetic_studio.media.library import MediaLibrary
from aesthetic_studio.media.models import MediaAsset, MediaKind
from aesthetic_studio.project.models import Timeline, TimelineItem, TimelineItemKind


def test_regenerate_command_preserves_locked_items_and_original_project(
    tmp_path: Path, capsys
) -> None:
    sources = [tmp_path / f"source-{index}.jpg" for index in range(5)]
    for source in sources:
        source.touch()
    project = tmp_path / "project.json"
    Timeline(
        items=[
            TimelineItem(
                source_path=str(sources[0]), kind=TimelineItemKind.IMAGE,
                start_seconds=0, duration_seconds=2, item_id="before",
            ),
            TimelineItem(
                source_path=str(sources[1]), kind=TimelineItemKind.IMAGE,
                start_seconds=2, duration_seconds=2, item_id="replace",
            ),
            TimelineItem(
                source_path=str(sources[2]), kind=TimelineItemKind.IMAGE,
                start_seconds=4, duration_seconds=2, item_id="locked", locked=True,
            ),
            TimelineItem(
                source_path=str(sources[3]), kind=TimelineItemKind.IMAGE,
                start_seconds=6, duration_seconds=2, item_id="replace-b",
            ),
            TimelineItem(
                source_path=str(sources[4]), kind=TimelineItemKind.IMAGE,
                start_seconds=8, duration_seconds=2, item_id="after",
            ),
        ],
        project_id="cli-project",
    ).save(project)
    original = Timeline.load(project).to_dict()

    asset_path = tmp_path / "new-image.jpg"
    asset_path.touch()
    asset = MediaAsset(
        asset_id="new-image",
        path=str(asset_path),
        kind=MediaKind.IMAGE,
        file_size_bytes=100,
        width=640,
        height=360,
    )
    library_path = tmp_path / "library.json"
    MediaLibrary({"new-image": asset}).save(library_path)
    output = tmp_path / "regenerated.json"

    exit_code = main([
        "regenerate", str(project),
        "--from-item", "2", "--to-item", "4",
        "--library", str(library_path),
        "--image-min", "1", "--image-max", "1",
        "--seed", "31",
        "--output", str(output),
        "--json",
    ])

    report = json.loads(capsys.readouterr().out)
    updated = Timeline.load(output)
    assert exit_code == 0
    assert report["from_item"] == 2
    assert report["to_item"] == 4
    assert report["duration_seconds"] == 10
    assert updated.project_id == "cli-project"
    assert updated.items[0].item_id == "before"
    assert updated.items[-1].item_id == "after"
    assert next(item for item in updated.items if item.item_id == "locked").locked
    assert Timeline.load(project).to_dict() == original


def test_regenerate_command_protects_existing_output(
    tmp_path: Path, capsys
) -> None:
    source = tmp_path / "source.jpg"
    source.touch()
    project = tmp_path / "project.json"
    Timeline(items=[
        TimelineItem(
            source_path=str(source), kind=TimelineItemKind.IMAGE,
            start_seconds=0, duration_seconds=2,
        )
    ]).save(project)
    asset_path = tmp_path / "new.jpg"
    asset_path.touch()
    library_path = tmp_path / "library.json"
    MediaLibrary({
        "new": MediaAsset(
            asset_id="new", path=str(asset_path), kind=MediaKind.IMAGE,
            file_size_bytes=100,
        )
    }).save(library_path)
    output = tmp_path / "existing.json"
    output.write_text("keep me", encoding="utf-8")

    exit_code = main([
        "regenerate", str(project), "--from-item", "1", "--to-item", "1",
        "--library", str(library_path), "--output", str(output),
    ])

    assert exit_code == 1
    assert output.read_text(encoding="utf-8") == "keep me"
    assert "pass --overwrite" in capsys.readouterr().out
