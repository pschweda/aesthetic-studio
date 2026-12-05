"""Tests for the Aesthetic Studio command-line interface."""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from aesthetic_studio.cli import main
from aesthetic_studio.media.library import MediaLibrary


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
