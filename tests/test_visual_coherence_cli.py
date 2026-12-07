"""CLI integration test for visual-coherence comparison."""

from __future__ import annotations

import json
from pathlib import Path

from aesthetic_studio.cli import main
from aesthetic_studio.media.library import MediaLibrary
from aesthetic_studio.media.models import MediaAsset, MediaKind
from aesthetic_studio.project.models import Timeline, TimelineItem, TimelineItemKind


def test_evaluate_visual_coherence_command_reports_comparison(tmp_path: Path, capsys) -> None:
    from aesthetic_studio.project.models import Timeline, TimelineItem, TimelineItemKind

    assets = {}
    for asset_id, brightness, hue_bin in (
        ("dark", 0.1, 0),
        ("bright", 0.9, 5),
        ("similar", 0.12, 0),
    ):
        path = tmp_path / f"{asset_id}.jpg"
        path.touch()
        distribution = [0.0] * 9
        distribution[hue_bin] = 1.0
        assets[asset_id] = MediaAsset(
            asset_id=asset_id,
            path=str(path),
            kind=MediaKind.IMAGE,
            file_size_bytes=1,
            visual_analysis_version=1,
            visual_brightness=brightness,
            visual_color_distribution=distribution,
        )
    library_path = tmp_path / "library.json"
    MediaLibrary(assets).save(library_path)

    def save_project(name: str, asset_ids: tuple[str, ...]) -> Path:
        project_path = tmp_path / f"{name}.json"
        Timeline(items=[
            TimelineItem(
                source_path=assets[asset_id].path,
                asset_id=asset_id,
                kind=TimelineItemKind.IMAGE,
                start_seconds=float(index),
                duration_seconds=1,
            )
            for index, asset_id in enumerate(asset_ids)
        ]).save(project_path)
        return project_path

    baseline = save_project("baseline", ("dark", "bright", "dark"))
    candidate = save_project("candidate", ("dark", "similar", "dark"))

    exit_code = main([
        "evaluate-visual-coherence", str(baseline), str(candidate),
        "--library", str(library_path), "--json",
    ])

    report = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    assert report["baseline"]["measured_transition_count"] == 2
    assert report["candidate"]["descriptor_coverage"] == 1
    assert report["improvement_percent"] > 0

