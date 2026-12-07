"""Tests for cooperative cancellation of active FFmpeg renders."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from aesthetic_studio.project.models import Timeline, TimelineItem, TimelineItemKind
from aesthetic_studio.rendering import FFmpegRenderCancelled, render_timeline


def make_timeline(tmp_path: Path) -> Timeline:
    source = tmp_path / "source.jpg"
    source.touch()
    item = TimelineItem(
        source_path=str(source),
        kind=TimelineItemKind.IMAGE,
        start_seconds=0,
        duration_seconds=2,
    )
    return Timeline(width=640, height=360, frame_rate=25, items=[item])


def test_cancellation_terminates_ffmpeg_and_preserves_existing_output(
    tmp_path: Path, monkeypatch
) -> None:
    timeline = make_timeline(tmp_path)
    output = tmp_path / "existing.mp4"
    output.write_bytes(b"previous successful render")
    checks = {"count": 0}
    process_state = {"terminated": False, "killed": False}

    class FakeProcess:
        returncode = None

        def communicate(self, timeout=None):
            if self.returncode is None:
                raise subprocess.TimeoutExpired("ffmpeg", timeout)
            return "", "terminated"

        def terminate(self):
            process_state["terminated"] = True
            self.returncode = -15

        def kill(self):
            process_state["killed"] = True
            self.returncode = -9

    def fake_popen(*args, **kwargs):
        return FakeProcess()

    def cancel_check():
        checks["count"] += 1
        return checks["count"] >= 3

    monkeypatch.setattr(subprocess, "Popen", fake_popen)

    with pytest.raises(FFmpegRenderCancelled, match="cancelled"):
        render_timeline(
            timeline,
            output,
            ffmpeg_path="ffmpeg",
            overwrite=True,
            cancel_check=cancel_check,
        )

    assert process_state["terminated"] is True
    assert process_state["killed"] is False
    assert output.read_bytes() == b"previous successful render"
    assert list(tmp_path.glob(".existing.*.mp4")) == []


def test_pre_cancelled_render_does_not_start_ffmpeg(
    tmp_path: Path, monkeypatch
) -> None:
    timeline = make_timeline(tmp_path)
    monkeypatch.setattr(
        subprocess,
        "Popen",
        lambda *args, **kwargs: pytest.fail("FFmpeg must not start"),
    )

    with pytest.raises(FFmpegRenderCancelled, match="cancelled"):
        render_timeline(
            timeline,
            tmp_path / "cancelled.mp4",
            ffmpeg_path="ffmpeg",
            cancel_check=lambda: True,
        )

    assert not (tmp_path / "cancelled.mp4").exists()
