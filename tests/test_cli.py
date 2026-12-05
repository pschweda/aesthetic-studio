"""Tests for the Aesthetic Studio command-line interface."""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from aesthetic_studio.cli import main


def test_scan_command_emits_json(tmp_path: Path, capsys) -> None:
    Image.new("RGB", (64, 36)).save(tmp_path / "cover.png")

    exit_code = main(["scan", str(tmp_path), "--json"])

    output = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    assert output["summary"]["scanned_count"] == 1
    assert output["assets"][0]["kind"] == "image"
    assert output["assets"][0]["width"] == 64


def test_scan_command_reports_missing_path(tmp_path: Path, capsys) -> None:
    exit_code = main(["scan", str(tmp_path / "missing")])

    output = capsys.readouterr().out
    assert exit_code == 1
    assert "Path does not exist" in output
