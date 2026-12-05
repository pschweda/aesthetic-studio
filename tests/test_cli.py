"""Tests for the Aesthetic Studio command-line interface."""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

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
