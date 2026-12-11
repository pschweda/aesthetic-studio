"""Regression tests for FFmpeg drawtext escaping."""

from __future__ import annotations

import shutil
import subprocess

import pytest

from aesthetic_studio.rendering.ffmpeg import _escape_drawtext


def test_drawtext_text_is_safe_for_apostrophes_and_timed_expressions() -> None:
    escaped = _escape_drawtext("fallin'")

    # Text values are emitted unquoted; an escaped apostrophe must not
    # terminate a filtergraph quote before the timestamp expression.
    assert escaped == r"fallin\'"
    assert not escaped.startswith("'")


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="FFmpeg is not installed")
def test_ffmpeg_accepts_apostrophe_before_decimal_enable_timestamp(tmp_path) -> None:
    text = _escape_drawtext("fallin'")
    filter_graph = (
        f"drawtext=text={text}:expansion=none:fontsize=24:"
        "x=10:y=10:enable='between(t,5.083,6.0)'"
    )
    result = subprocess.run(
        [
            shutil.which("ffmpeg") or "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:s=320x240:d=1:r=30",
            "-vf",
            filter_graph,
            "-frames:v",
            "1",
            "-y",
            str(tmp_path / "test-drawtext-apostrophe.png"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
