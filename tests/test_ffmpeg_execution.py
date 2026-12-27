"""Tests for FFmpeg process execution and rendered-output validation."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from aesthetic_studio.media.models import MediaAsset, MediaKind
from aesthetic_studio.project.models import TextOverlay, Timeline, TimelineItem, TimelineItemKind
from aesthetic_studio.rendering import (
    FFmpegRenderError,
    build_ffmpeg_command,
    render_timeline,
)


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


def make_probe_asset(path: Path, *, duration: float = 2, audio: bool = False) -> MediaAsset:
    return MediaAsset(
        asset_id="rendered",
        path=str(path),
        kind=MediaKind.VIDEO,
        file_size_bytes=128,
        duration_seconds=duration,
        width=640,
        height=360,
        video_codec="h264",
        audio_codec="aac" if audio else None,
        has_audio=audio,
    )


def test_executes_ffmpeg_and_returns_verified_result(tmp_path: Path, monkeypatch) -> None:
    timeline = make_timeline(tmp_path)
    output = tmp_path / "renders" / "result.mp4"
    captured = {}

    def fake_run(arguments, **kwargs):
        captured["arguments"] = arguments
        captured["kwargs"] = kwargs
        Path(arguments[-1]).write_bytes(b"rendered mp4")
        return subprocess.CompletedProcess(arguments, 0, stdout="", stderr="")

    monkeypatch.setattr("subprocess.run", fake_run)
    monkeypatch.setattr(
        "aesthetic_studio.media.probe.probe_media",
        lambda path, ffprobe_path=None: make_probe_asset(Path(path)),
    )

    result = render_timeline(
        timeline, output, ffmpeg_path="ffmpeg.exe", ffprobe_path="ffprobe.exe"
    )

    assert result.output_path == str(output.resolve())
    assert result.duration_seconds == 2
    assert result.file_size_bytes == len(b"rendered mp4")
    assert result.width == 640
    assert result.height == 360
    assert result.has_audio is False
    assert Path(result.output_path).is_file()
    assert captured["arguments"][0] == "ffmpeg.exe"
    assert captured["kwargs"]["check"] is False
    assert captured["kwargs"]["capture_output"] is True
    assert captured["kwargs"]["text"] is True
    assert captured["kwargs"]["timeout"] is None


def test_render_uses_utf8_textfiles_for_overlay_content_and_cleans_them(
    tmp_path: Path, monkeypatch
) -> None:
    import tempfile
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.resolve_font_file", lambda _: None)


    timeline = make_timeline(tmp_path)
    timeline.text_overlays.append(
        TextOverlay(
            text="don't stop\nfallin'",
            start_seconds=0,
            duration_seconds=2,
        )
    )
    output = tmp_path / "with-lyrics.mp4"
    captured = {}
    original_mkdtemp = tempfile.mkdtemp

    def track_mkdtemp(*args, **kwargs):
        path = original_mkdtemp(*args, **kwargs)
        if kwargs.get("prefix") == "as_text_":
            captured["text_directory"] = Path(path)
        return path

    monkeypatch.setattr(tempfile, "mkdtemp", track_mkdtemp)

    def fake_run(arguments, **kwargs):
        filter_index = arguments.index("-/filter_complex")
        graph_path = Path(arguments[filter_index + 1])
        captured["graph"] = graph_path.read_text(encoding="utf-8")
        text_directory = captured["text_directory"]
        text_files = list(text_directory.glob("*.txt"))
        assert len(text_files) == 1
        captured["text"] = text_files[0].read_bytes()
        Path(arguments[-1]).write_bytes(b"rendered with lyrics")
        return subprocess.CompletedProcess(arguments, 0, stdout="", stderr="")

    monkeypatch.setattr("subprocess.run", fake_run)
    monkeypatch.setattr(
        "aesthetic_studio.media.probe.probe_media",
        lambda path, ffprobe_path=None: make_probe_asset(Path(path)),
    )

    render_timeline(timeline, output, ffmpeg_path="ffmpeg.exe")

    assert "textfile=" in captured["graph"]
    assert "text=don't" not in captured["graph"]
    assert captured["text"] == b"don't stop\nfallin'"
    assert not captured["text_directory"].exists()


def test_includes_soundtrack_and_validates_audio_stream(tmp_path: Path, monkeypatch) -> None:
    timeline = make_timeline(tmp_path)
    audio = tmp_path / "song.mp3"
    audio.touch()
    from aesthetic_studio.project.models import AudioTrack

    timeline.audio_tracks.append(
        AudioTrack(source_path=str(audio), start_seconds=0, duration_seconds=2)
    )

    def fake_run(arguments, **kwargs):
        Path(arguments[-1]).write_bytes(b"rendered")
        return subprocess.CompletedProcess(arguments, 0, stdout="", stderr="")

    monkeypatch.setattr("subprocess.run", fake_run)
    monkeypatch.setattr(
        "aesthetic_studio.media.probe.probe_media",
        lambda path, ffprobe_path=None: make_probe_asset(Path(path), audio=True),
    )

    result = render_timeline(timeline, tmp_path / "with-audio.mp4", ffmpeg_path="ffmpeg")

    assert result.has_audio is True


def test_reports_ffmpeg_failure_and_removes_partial_output(
    tmp_path: Path, monkeypatch
) -> None:
    timeline = make_timeline(tmp_path)
    output = tmp_path / "failed.mp4"

    def fake_run(arguments, **kwargs):
        Path(arguments[-1]).write_bytes(b"partial")
        return subprocess.CompletedProcess(
            arguments, 1, stdout="", stderr="synthetic encoder failure"
        )

    monkeypatch.setattr("subprocess.run", fake_run)

    with pytest.raises(FFmpegRenderError, match="synthetic encoder failure") as error:
        render_timeline(timeline, output, ffmpeg_path="ffmpeg")

    assert not output.exists()
    diagnostic_paths = list(tmp_path.glob("failed.ffmpeg-filtergraph-*.txt"))
    assert len(diagnostic_paths) == 1
    expected_graph = build_ffmpeg_command(timeline, output).filter_complex
    assert diagnostic_paths[0].read_text(encoding="utf-8") == expected_graph
    assert str(diagnostic_paths[0]) in str(error.value)


def test_failed_lyric_render_retains_textfiles_for_filtergraph_diagnostics(
    tmp_path: Path, monkeypatch
) -> None:
    import tempfile
    monkeypatch.setattr("aesthetic_studio.rendering.ffmpeg.resolve_font_file", lambda _: None)


    timeline = make_timeline(tmp_path)
    timeline.text_overlays.append(
        TextOverlay(text="don't", start_seconds=0, duration_seconds=2)
    )
    captured = {}
    original_mkdtemp = tempfile.mkdtemp

    def track_mkdtemp(*args, **kwargs):
        path = original_mkdtemp(*args, **kwargs)
        if kwargs.get("prefix") == "as_text_":
            captured["directory"] = Path(path)
        return path

    monkeypatch.setattr(tempfile, "mkdtemp", track_mkdtemp)

    def fake_run(arguments, **kwargs):
        graph_path = Path(arguments[arguments.index("-/filter_complex") + 1])
        captured["graph"] = graph_path.read_text(encoding="utf-8")
        return subprocess.CompletedProcess(
            arguments, 1, stdout="", stderr="synthetic drawtext failure"
        )

    monkeypatch.setattr("subprocess.run", fake_run)
    output = tmp_path / "failed-lyrics.mp4"

    with pytest.raises(FFmpegRenderError, match="Text overlay files retained") as error:
        render_timeline(timeline, output, ffmpeg_path="ffmpeg.exe")

    text_directory = captured["directory"]
    assert text_directory.is_dir()
    assert (text_directory / "overlay-0000.txt").read_text(encoding="utf-8") == "don't"
    assert str(text_directory / "overlay-0000.txt") in captured["graph"]
    assert str(text_directory) in str(error.value)


def test_reports_process_start_failure(tmp_path: Path, monkeypatch) -> None:
    timeline = make_timeline(tmp_path)
    monkeypatch.setattr(
        "subprocess.run", lambda *args, **kwargs: (_ for _ in ()).throw(OSError("not found"))
    )

    with pytest.raises(FFmpegRenderError, match="Could not start FFmpeg"):
        render_timeline(timeline, tmp_path / "failed.mp4", ffmpeg_path="ffmpeg")


def test_reports_timeout_and_removes_partial_output(tmp_path: Path, monkeypatch) -> None:
    timeline = make_timeline(tmp_path)

    def fake_run(arguments, **kwargs):
        Path(arguments[-1]).write_bytes(b"partial")
        raise subprocess.TimeoutExpired(arguments, timeout=1)

    monkeypatch.setattr("subprocess.run", fake_run)

    with pytest.raises(FFmpegRenderError, match="timed out after 1 seconds"):
        render_timeline(
            timeline,
            tmp_path / "timeout.mp4",
            ffmpeg_path="ffmpeg",
            timeout_seconds=1,
        )


def test_rejects_existing_output_without_overwrite(tmp_path: Path, monkeypatch) -> None:
    timeline = make_timeline(tmp_path)
    output = tmp_path / "existing.mp4"
    output.write_bytes(b"keep me")
    monkeypatch.setattr(
        "subprocess.run", lambda *args, **kwargs: pytest.fail("FFmpeg must not run")
    )

    with pytest.raises(FFmpegRenderError, match="already exists"):
        render_timeline(timeline, output, ffmpeg_path="ffmpeg")

    assert output.read_bytes() == b"keep me"


def test_rejects_invalid_probe_output_and_removes_it(tmp_path: Path, monkeypatch) -> None:
    timeline = make_timeline(tmp_path)
    output = tmp_path / "invalid.mp4"

    def fake_run(arguments, **kwargs):
        Path(arguments[-1]).write_bytes(b"not a valid video")
        return subprocess.CompletedProcess(arguments, 0, stdout="", stderr="")

    monkeypatch.setattr("subprocess.run", fake_run)
    monkeypatch.setattr(
        "aesthetic_studio.media.probe.probe_media",
        lambda path, ffprobe_path=None: make_probe_asset(Path(path), duration=8),
    )

    with pytest.raises(FFmpegRenderError, match="duration differs"):
        render_timeline(timeline, output, ffmpeg_path="ffmpeg")

    assert not output.exists()


def test_rejects_invalid_timeout(tmp_path: Path) -> None:
    with pytest.raises(FFmpegRenderError, match="positive finite"):
        render_timeline(
            make_timeline(tmp_path),
            tmp_path / "invalid.mp4",
            ffmpeg_path="ffmpeg",
            timeout_seconds=0,
        )



def test_overwrite_replaces_existing_file_only_after_successful_validation(
    tmp_path: Path, monkeypatch
) -> None:
    timeline = make_timeline(tmp_path)
    output = tmp_path / "existing.mp4"
    output.write_bytes(b"old valid render")

    def fake_run(arguments, **kwargs):
        temporary_output = Path(arguments[-1])
        assert temporary_output != output
        temporary_output.write_bytes(b"new valid render")
        return subprocess.CompletedProcess(arguments, 0, stdout="", stderr="")

    monkeypatch.setattr("subprocess.run", fake_run)
    monkeypatch.setattr(
        "aesthetic_studio.media.probe.probe_media",
        lambda path, ffprobe_path=None: make_probe_asset(Path(path)),
    )

    result = render_timeline(
        timeline, output, ffmpeg_path="ffmpeg", overwrite=True
    )

    assert Path(result.output_path).read_bytes() == b"new valid render"


def test_failed_overwrite_preserves_previous_output(
    tmp_path: Path, monkeypatch
) -> None:
    timeline = make_timeline(tmp_path)
    output = tmp_path / "existing.mp4"
    output.write_bytes(b"old valid render")

    def fake_run(arguments, **kwargs):
        Path(arguments[-1]).write_bytes(b"partial new render")
        return subprocess.CompletedProcess(
            arguments, 1, stdout="", stderr="encoder failed"
        )

    monkeypatch.setattr("subprocess.run", fake_run)

    with pytest.raises(FFmpegRenderError, match="encoder failed"):
        render_timeline(timeline, output, ffmpeg_path="ffmpeg", overwrite=True)

    assert output.read_bytes() == b"old valid render"


def test_large_timeline_uses_filter_script_instead_of_command_line_graph(
    tmp_path: Path, monkeypatch
) -> None:
    item_count = 200
    items = []
    for index in range(item_count):
        source = tmp_path / f"source-{index:03d}.jpg"
        source.touch()
        items.append(
            TimelineItem(
                source_path=str(source),
                kind=TimelineItemKind.IMAGE,
                start_seconds=float(index),
                duration_seconds=1,
            )
        )
    timeline = Timeline(width=640, height=360, frame_rate=25, items=items)
    output = tmp_path / "large-render.mp4"
    captured = {}

    def fake_run(arguments, **kwargs):
        captured["arguments"] = tuple(arguments)
        filter_index = arguments.index("-/filter_complex")
        script_path = Path(arguments[filter_index + 1])
        assert script_path.is_file()
        captured["filter_graph"] = script_path.read_text(encoding="utf-8")
        Path(arguments[-1]).write_bytes(b"large rendered mp4")
        return subprocess.CompletedProcess(arguments, 0, stdout="", stderr="")

    monkeypatch.setattr("subprocess.run", fake_run)
    monkeypatch.setattr(
        "aesthetic_studio.media.probe.probe_media",
        lambda path, ffprobe_path=None: make_probe_asset(
            Path(path), duration=float(item_count)
        ),
    )

    result = render_timeline(
        timeline, output, ffmpeg_path="ffmpeg.exe", ffprobe_path="ffprobe.exe"
    )

    arguments = captured["arguments"]
    assert "-filter_complex" not in arguments
    assert "-/filter_complex" in arguments
    assert "concat=n=200:v=1:a=0[vout]" in captured["filter_graph"]
    assert "[src199]" in captured["filter_graph"]
    assert captured["filter_graph"].count("movie=filename=") == item_count
    assert "-i" not in arguments
    assert len(subprocess.list2cmdline(list(arguments))) < 1000
    script_path = Path(arguments[arguments.index("-/filter_complex") + 1])
    assert not script_path.exists()
    assert result.file_size_bytes == len(b"large rendered mp4")


def test_retries_legacy_filter_script_only_when_modern_option_is_unsupported(
    tmp_path: Path, monkeypatch
) -> None:
    timeline = make_timeline(tmp_path)
    captured = []

    def fake_run(arguments, **kwargs):
        captured.append(tuple(arguments))
        if len(captured) == 1:
            return subprocess.CompletedProcess(
                arguments,
                1,
                stdout="",
                stderr=(
                    "Unrecognized option '/filter_complex'. "
                    "Error splitting the argument list: Option not found"
                ),
            )
        Path(arguments[-1]).write_bytes(b"legacy rendered mp4")
        return subprocess.CompletedProcess(arguments, 0, stdout="", stderr="")

    monkeypatch.setattr("subprocess.run", fake_run)
    monkeypatch.setattr(
        "aesthetic_studio.media.probe.probe_media",
        lambda path, ffprobe_path=None: make_probe_asset(Path(path)),
    )

    result = render_timeline(
        timeline, tmp_path / "legacy-fallback.mp4", ffmpeg_path="ffmpeg.exe"
    )

    assert len(captured) == 2
    assert "-/filter_complex" in captured[0]
    assert "-filter_complex_script" in captured[1]
    assert "-filter_complex_script" not in captured[0]
    assert result.file_size_bytes == len(b"legacy rendered mp4")


def test_does_not_retry_legacy_option_for_real_filter_graph_errors(
    tmp_path: Path, monkeypatch
) -> None:
    timeline = make_timeline(tmp_path)
    captured = []

    def fake_run(arguments, **kwargs):
        captured.append(tuple(arguments))
        return subprocess.CompletedProcess(
            arguments, 1, stdout="", stderr="No such filter: 'missing_filter'"
        )

    monkeypatch.setattr("subprocess.run", fake_run)

    with pytest.raises(FFmpegRenderError, match="missing_filter"):
        render_timeline(
            timeline, tmp_path / "invalid-filter.mp4", ffmpeg_path="ffmpeg.exe"
        )

    assert len(captured) == 1
    assert "-/filter_complex" in captured[0]



def test_windows_render_supplies_temporary_fontconfig_environment(
    tmp_path: Path, monkeypatch
) -> None:
    from aesthetic_studio.rendering import ffmpeg

    timeline = make_timeline(tmp_path)
    output = tmp_path / "windows-fontconfig.mp4"
    captured = {}

    monkeypatch.setattr(ffmpeg.sys, "platform", "win32")
    monkeypatch.setenv("WINDIR", str(tmp_path / "Windows&System"))
    (tmp_path / "Windows&System" / "Fonts").mkdir(parents=True)

    def fake_run(arguments, **kwargs):
        environment = kwargs["env"]
        config_path = Path(environment["FONTCONFIG_FILE"])
        captured["environment"] = environment
        captured["config_path"] = config_path
        captured["config"] = config_path.read_text(encoding="utf-8")
        assert config_path.is_file()
        assert Path(environment["FONTCONFIG_PATH"]).is_dir()
        Path(arguments[-1]).write_bytes(b"rendered")
        return subprocess.CompletedProcess(arguments, 0, stdout="", stderr="")

    monkeypatch.setattr("subprocess.run", fake_run)
    monkeypatch.setattr(
        "aesthetic_studio.media.probe.probe_media",
        lambda path, ffprobe_path=None: make_probe_asset(Path(path)),
    )

    render_timeline(timeline, output, ffmpeg_path="ffmpeg.exe")

    assert "<dir>" not in captured["config"]
    assert "Windows&System/Fonts" not in captured["config"]
    assert "<cachedir>" in captured["config"]
    assert not captured["config_path"].exists()


def test_progress_tracks_last_complete_record(tmp_path):
    from aesthetic_studio.rendering.ffmpeg import _render_progress_text

    path = tmp_path / "progress.txt"
    assert "waiting for first frame" in _render_progress_text(path, 8, 15)
    path.write_text(
        "frame=10\nout_time_us=500000\nspeed=0.5x\nprogress=continue\n"
        "frame=20\nout_time_us=1000000\nspeed=1.0x\nprogress=continue\n"
        "frame=999\nout_time_us=9999999\n", encoding="utf-8",
    )
    message = _render_progress_text(path, 3, 15)
    assert "frame 20" in message
    assert "1.0/15.0 s" in message
    assert "speed 1.0x" in message


def test_progress_callback_uses_ffmpeg_progress_file_and_cleans_up(tmp_path, monkeypatch):
    timeline = make_timeline(tmp_path)
    output = tmp_path / "progress.mp4"
    updates = []
    captured = {}

    class FakeProcess:
        returncode = 0

        def __init__(self, arguments, **kwargs):
            assert arguments[arguments.index("-progress") + 1] == "pipe:1"
            stream = kwargs["stdout"]
            captured["path"] = Path(stream.name)
            stream.write(b"frame=50\nout_time_us=2000000\nspeed=1.0x\nprogress=end\n")
            stream.flush()
            Path(arguments[-1]).write_bytes(b"rendered")

        def communicate(self, timeout=None):
            return "", ""

    monkeypatch.setattr(subprocess, "Popen", FakeProcess)
    monkeypatch.setattr(
        "aesthetic_studio.media.probe.probe_media",
        lambda path, ffprobe_path=None: make_probe_asset(Path(path)),
    )
    render_timeline(timeline, output, ffmpeg_path="ffmpeg", progress_callback=updates.append)
    assert "Preparing text layout" in updates[0]
    assert any("frame 50" in update and "2.0/2.0" in update for update in updates)
    assert "verifying output" in updates[-1]
    assert not captured["path"].exists()


def test_windows_hook_startup_retry_preserves_style_and_reports_diagnostics(tmp_path, monkeypatch):
    from dataclasses import replace

    from aesthetic_studio.project.models import TextEffectLayer
    from aesthetic_studio.rendering import ffmpeg
    from aesthetic_studio.text.hooks import HookLibrary

    monkeypatch.chdir(tmp_path)
    timeline = make_timeline(tmp_path)
    library = HookLibrary(text_effect_layers=[
        TextEffectLayer("soft-blur", 0.6),
        TextEffectLayer("drop-shadow", 0.4),
        TextEffectLayer("invert-brightness", 0.8),
    ])
    timeline = library.apply(timeline, "A hook visible throughout")
    # Keep real platform-dependent font resolution out of the fake Windows run.
    monkeypatch.setattr(ffmpeg.sys, "platform", "win32")
    monkeypatch.setattr(ffmpeg, "resolve_font_file", lambda _: None)
    monkeypatch.setattr("aesthetic_studio.rendering.fonts.resolve_font_file", lambda _: None)
    monkeypatch.setattr(ffmpeg, "_HOOK_STARTUP_SECONDS", 0)
    monkeypatch.setattr(
        "aesthetic_studio.media.probe.probe_media",
        lambda path, ffprobe_path=None: make_probe_asset(Path(path)),
    )
    output = tmp_path / "recovered.mp4"
    output.write_bytes(b"old output")
    attempts = []
    statuses = []

    class FakeProcess:
        returncode = None

        def __init__(self, arguments, **kwargs):
            self.arguments = arguments
            self.stdout = kwargs["stdout"]
            self.stderr = kwargs["stderr"]
            script = Path(arguments[arguments.index("-/filter_complex") + 1])
            attempts.append((arguments, script.read_text(encoding="utf-8")))
            self.attempt = len(attempts)
            self.stderr.write(b"FFmpeg initializing filter graph\n")
            self.stderr.flush()

        def communicate(self, timeout=None):
            if self.attempt == 1 and self.returncode is None:
                raise subprocess.TimeoutExpired(self.arguments, timeout)
            if self.attempt == 2:
                self.stdout.write(b"frame=50\nout_time_us=2000000\nprogress=end\n")
                self.stdout.flush()
                Path(self.arguments[-1]).write_bytes(b"new output")
                self.returncode = 0
            return None, None

        def kill(self):
            self.returncode = -9

    monkeypatch.setattr(subprocess, "Popen", FakeProcess)
    # Use a configured custom duration despite full-video mode.
    timeline = replace(timeline, name="startup recovery")
    result = render_timeline(
        timeline, output, ffmpeg_path="ffmpeg.exe", overwrite=True,
        progress_callback=statuses.append,
    )
    assert result.startup_recovered
    assert output.read_bytes() == b"new output"
    assert len(attempts) == 2
    first, first_graph = attempts[0]
    second, second_graph = attempts[1]
    assert first[first.index("-filter_complex_threads") + 1] == "4"
    assert second[second.index("-filter_complex_threads") + 1] == "1"
    assert "tpad=stop_mode=clone" in first_graph
    assert "tpad=stop_mode=clone" not in second_graph
    for graph in (first_graph, second_graph):
        assert "maskedmerge" in graph
        assert "gblur=" in graph
        assert "enable='between(t,0,2)'" in graph
    assert any("Retrying" in status for status in statuses)
    reports = list((tmp_path / ".local/render-diagnostics").glob("*.txt"))
    assert len(reports) == 1
    assert "FFmpeg initializing filter graph" in reports[0].read_text(encoding="utf-8")
    assert list(tmp_path.glob(".recovered.*.mp4")) == []


def test_windows_hook_two_startup_stalls_stop_and_preserve_existing_output(tmp_path, monkeypatch):
    from aesthetic_studio.rendering import ffmpeg
    from aesthetic_studio.text.hooks import HookLibrary

    monkeypatch.chdir(tmp_path)
    timeline = HookLibrary().apply(make_timeline(tmp_path), "Hook")
    monkeypatch.setattr(ffmpeg.sys, "platform", "win32")
    monkeypatch.setattr(ffmpeg, "resolve_font_file", lambda _: None)
    monkeypatch.setattr("aesthetic_studio.rendering.fonts.resolve_font_file", lambda _: None)
    monkeypatch.setattr(ffmpeg, "_HOOK_STARTUP_SECONDS", 0)
    monkeypatch.setattr(ffmpeg, "_HOOK_RETRY_STARTUP_SECONDS", 0)
    output = tmp_path / "existing.mp4"
    output.write_bytes(b"existing export")
    attempts = []

    class StuckProcess:
        returncode = None

        def __init__(self, arguments, **kwargs):
            attempts.append(arguments)
            Path(arguments[-1]).write_bytes(b"partial output")
            kwargs["stderr"].write(b"stuck at filter initialization\n")
            kwargs["stderr"].flush()

        def communicate(self, timeout=None):
            if self.returncode is None:
                raise subprocess.TimeoutExpired("ffmpeg", timeout)
            return None, None

        def kill(self):
            self.returncode = -9

    monkeypatch.setattr(subprocess, "Popen", StuckProcess)
    with pytest.raises(FFmpegRenderError, match="No encoded frame.*Diagnostic:"):
        render_timeline(timeline, output, ffmpeg_path="ffmpeg.exe", overwrite=True)
    assert len(attempts) == 2
    assert output.read_bytes() == b"existing export"
    assert len(list((tmp_path / ".local/render-diagnostics").glob("*.txt"))) == 2
    assert list(tmp_path.glob(".existing.*.mp4")) == []


def test_startup_watchdog_does_not_retry_when_frames_exist(tmp_path):
    from aesthetic_studio.rendering.ffmpeg import _awaiting_first_frame

    log = tmp_path / "progress.txt"
    output = tmp_path / "out.mp4"
    assert _awaiting_first_frame(log, output)
    output.write_bytes(b"x" * 300000)
    assert not _awaiting_first_frame(log, output)
    log.write_text("frame=0\nprogress=continue\n", encoding="utf-8")
    assert _awaiting_first_frame(log, output)
    log.write_text("frame=1\nprogress=continue\n", encoding="utf-8")
    assert not _awaiting_first_frame(log, output)
