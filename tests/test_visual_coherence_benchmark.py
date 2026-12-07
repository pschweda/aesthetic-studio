"""Tests for the visual-coherence weight-sweep CLI."""

from __future__ import annotations

import json
from pathlib import Path

from aesthetic_studio.cli import main
from aesthetic_studio.media.library import MediaLibrary
from aesthetic_studio.media.models import VISUAL_DESCRIPTOR_VERSION, MediaAsset, MediaKind


def _write_library(tmp_path: Path) -> Path:
    assets = {}
    for asset_id, brightness, hue_bin in (
        ("dark-red", 0.1, 0),
        ("bright-blue", 0.9, 5),
        ("mid-green", 0.5, 3),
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
            visual_analysis_version=VISUAL_DESCRIPTOR_VERSION,
            visual_brightness=brightness,
            visual_color_distribution=distribution,
        )
    library_path = tmp_path / "library.json"
    MediaLibrary(assets).save(library_path)
    return library_path


def test_benchmark_visual_coherence_generates_weight_sweep(
    tmp_path: Path, capsys
) -> None:
    library_path = _write_library(tmp_path)

    exit_code = main(
        [
            "benchmark-visual-coherence",
            "--duration",
            "8",
            "--library",
            str(library_path),
            "--weights",
            "0,0.5,1",
            "--seed",
            "17",
            "--image-min",
            "1",
            "--image-max",
            "1",
            "--video-ratio",
            "0",
            "--json",
        ]
    )

    report = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    assert report["baseline_weight"] == 0
    assert [row["weight"] for row in report["results"]] == [0, 0.5, 1]
    assert all(row["metrics"]["measured_transition_count"] > 0 for row in report["results"])
    assert report["results"][0]["improvement_percent"] == 0
    assert report["results"][0]["mean_distance_change"] == 0
    assert all(
        "unique_asset_count" in row["metrics"]
        and "normalized_asset_entropy" in row["metrics"]
        for row in report["results"]
    )


def test_benchmark_visual_coherence_requires_zero_baseline(
    tmp_path: Path, capsys
) -> None:
    library_path = _write_library(tmp_path)

    exit_code = main(
        [
            "benchmark-visual-coherence",
            "--duration",
            "5",
            "--library",
            str(library_path),
            "--weights",
            "0.5,1",
            "--json",
        ]
    )

    output = capsys.readouterr().out
    assert exit_code == 1
    assert "--weights must include 0 as the baseline" in output



def test_benchmark_visual_coherence_aggregates_multiple_seeds(
    tmp_path: Path, capsys
) -> None:
    library_path = _write_library(tmp_path)

    exit_code = main(
        [
            "benchmark-visual-coherence",
            "--duration",
            "8",
            "--library",
            str(library_path),
            "--weights",
            "0,0.5,1",
            "--seeds",
            "17,23,41",
            "--image-min",
            "1",
            "--image-max",
            "1",
            "--video-ratio",
            "0",
            "--json",
        ]
    )

    report = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    assert report["seed"] is None
    assert report["seeds"] == [17, 23, 41]
    assert [row["weight"] for row in report["results"]] == [0, 0.5, 1]
    assert all(len(row["seed_results"]) == 3 for row in report["results"])
    assert report["results"][0]["improvement_percent"] == 0
    assert report["results"][0]["improvement_stddev_percent"] == 0
    assert all(row["metrics"]["descriptor_coverage"] == 1 for row in report["results"])


def test_benchmark_visual_coherence_rejects_duplicate_seeds(
    tmp_path: Path, capsys
) -> None:
    library_path = _write_library(tmp_path)

    exit_code = main(
        [
            "benchmark-visual-coherence",
            "--duration",
            "5",
            "--library",
            str(library_path),
            "--seeds",
            "17,17",
            "--json",
        ]
    )

    output = capsys.readouterr().out
    assert exit_code == 1
    assert "--seeds cannot contain duplicate values" in output
