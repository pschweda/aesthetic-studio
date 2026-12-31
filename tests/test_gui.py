"""Tests for the optional PySide6 desktop interface."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import pytest
from PIL import Image

from aesthetic_studio.media.library import MediaLibrary
from aesthetic_studio.media.models import MediaAsset, MediaKind
from aesthetic_studio.project.models import (
    AudioTrack,
    TextOverlay,
    Timeline,
    TimelineItem,
    TimelineItemKind,
)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
qt_widgets = pytest.importorskip("PySide6.QtWidgets")
QApplication = qt_widgets.QApplication
gui_module = pytest.importorskip("aesthetic_studio.gui.main_window")
MainWindow = gui_module.MainWindow
browser_module = pytest.importorskip("aesthetic_studio.gui.media_browser")
MediaLibraryBrowser = browser_module.MediaLibraryBrowser
panel_module = pytest.importorskip("aesthetic_studio.gui.generation_panel")
GenerationSettingsPanel = panel_module.GenerationSettingsPanel


@pytest.fixture
def application():
    """Provide one QApplication instance for the GUI test module."""
    return QApplication.instance() or QApplication([])


def _wait_for_signal(application, spy, timeout_ms: int = 5000) -> bool:
    from PySide6.QtTest import QTest

    deadline = time.monotonic() + timeout_ms / 1000
    while spy.count() == 0 and time.monotonic() < deadline:
        QTest.qWait(10)
    application.processEvents()
    return spy.count() > 0


def test_main_window_starts_with_an_empty_project(application) -> None:
    window = MainWindow()

    assert window.project.name == "Untitled project"
    assert window.project_path is None
    assert "Aesthetic Studio" in window.windowTitle()
    assert "Visual items: 0" in window.project_summary.text()
    assert window.media_browser.asset_list.count() == 0
    assert window.render_panel.variant_count.value() == 1
    assert "random seed" in window.render_panel.variant_seed_note.text().lower()

    window.close()


def test_main_window_loads_and_saves_timeline_projects(
    application, tmp_path: Path
) -> None:
    source = tmp_path / "source-project.json"
    destination = tmp_path / "saved-project.json"
    project = Timeline(
        name="Integration test project",
        width=1280,
        height=720,
        items=[
            TimelineItem(
                source_path=str(tmp_path / "visual.png"),
                kind=TimelineItemKind.IMAGE,
                start_seconds=0,
                duration_seconds=4,
            )
        ],
    )
    project.save(source)

    window = MainWindow()
    window.load_project(source)

    assert window.project.name == "Integration test project"
    assert window.project_path == source.resolve()
    assert "Visual items: 1" in window.project_summary.text()
    assert window.save_project(destination)
    assert Timeline.load(destination).to_dict() == project.to_dict()

    window.close()


def _asset(
    asset_id: str,
    path: Path,
    kind: MediaKind,
    *,
    width: int = 640,
    height: int = 360,
    duration: float | None = None,
) -> MediaAsset:
    return MediaAsset(
        asset_id=asset_id,
        path=str(path),
        kind=kind,
        file_size_bytes=1024 * 1024,
        duration_seconds=duration,
        width=width,
        height=height,
    )


def test_media_browser_loads_assets_and_applies_type_filter(
    application, tmp_path: Path
) -> None:
    from PySide6.QtCore import Qt

    image_path = tmp_path / "still.png"
    video_path = tmp_path / "clip.mp4"
    library_path = tmp_path / "media-library.json"
    library = MediaLibrary()
    library.add_assets(
        [
            _asset("image-1", image_path, MediaKind.IMAGE),
            _asset("video-1", video_path, MediaKind.VIDEO, duration=12.5),
        ]
    )
    library.save(library_path)

    browser = MediaLibraryBrowser(
        library_path=library_path,
        thumbnail_dir=tmp_path / "thumbnails",
    )

    assert browser.asset_list.count() == 2
    assert "2 of 2" in browser.status_label.text()

    browser.filter_combo.setCurrentIndex(1)

    assert browser.asset_list.count() == 1
    assert browser.asset_list.item(0).data(Qt.ItemDataRole.UserRole) == "image-1"

    browser.filter_combo.setCurrentIndex(2)

    assert browser.asset_list.count() == 1
    assert "clip.mp4" in browser.asset_list.item(0).text()

    browser.close()


def test_media_browser_import_adds_only_new_assets_and_preserves_existing(
    application, tmp_path: Path
) -> None:
    from dataclasses import replace

    from aesthetic_studio.media.scanner import ScanResult

    existing_path = tmp_path / "existing.png"
    new_path = tmp_path / "new.png"
    Image.new("RGB", (32, 18), "navy").save(existing_path)
    Image.new("RGB", (32, 18), "teal").save(new_path)
    existing = _asset("existing", existing_path, MediaKind.IMAGE)
    existing.category = "Night"
    existing.tags = ["ambient"]
    existing.enabled = False
    existing.selection_weight = 3.0
    library_path = tmp_path / "media-library.json"
    library = MediaLibrary()
    library.add_assets([existing])
    library.save(library_path)
    original = library.assets[existing.asset_id].to_dict()
    refreshed = replace(existing, category="Changed", tags=["new"], enabled=True)
    discovered = _asset("new", new_path, MediaKind.IMAGE)

    browser = MediaLibraryBrowser(library_path, tmp_path / "thumbnails")
    assert browser.import_button.text() == "Import folder…"
    browser._on_scan_completed(ScanResult(assets=[refreshed, discovered]))

    restored = MediaLibrary.load(library_path)
    assert restored.assets[existing.asset_id].to_dict() == original
    assert discovered.asset_id in restored.assets
    browser.close()


def test_media_browser_uses_cached_thumbnail_when_available(
    application, tmp_path: Path
) -> None:
    from PIL import Image

    asset = _asset("image-2", tmp_path / "still.png", MediaKind.IMAGE)
    library_path = tmp_path / "media-library.json"
    library = MediaLibrary()
    library.add_assets([asset])
    library.save(library_path)

    thumbnail_dir = tmp_path / "thumbnails"
    thumbnail_dir.mkdir()
    Image.new("RGB", (80, 60), "navy").save(
        thumbnail_dir / "image-2_320x320.jpg"
    )

    browser = MediaLibraryBrowser(library_path, thumbnail_dir)

    assert browser.asset_list.count() == 1
    assert not browser.asset_list.item(0).icon().isNull()

    browser.close()



def test_generation_panel_creates_and_saves_timeline(
    application, tmp_path: Path
) -> None:
    from PIL import Image

    image_path = tmp_path / "source.png"
    Image.new("RGB", (320, 180), "teal").save(image_path)

    library_path = tmp_path / "media-library.json"
    library = MediaLibrary()
    library.add_assets([_asset("source-image", image_path, MediaKind.IMAGE)])
    library.save(library_path)

    lyrics_path = tmp_path / "generated-lyrics.txt"
    lyrics_path.write_text("A simple lyric line\n", encoding="utf-8")
    output_path = tmp_path / "generated.json"
    panel = GenerationSettingsPanel(library_path)
    panel.lyric_path.setText(str(lyrics_path))
    panel.duration.setValue(3)
    panel.video_ratio.setValue(0)
    panel.image_min.setValue(2)
    panel.image_max.setValue(2)
    panel.visual_fade_in.setValue(0.2)
    panel.visual_fade_out.setValue(0.3)
    panel.color_brightness.setValue(0.1)
    panel.color_contrast.setValue(1.2)
    panel.color_saturation.setValue(0.8)
    panel.color_gamma.setValue(1.1)
    panel.blur_sigma.setValue(2.5)
    panel.grain_strength.setValue(24)
    panel.audio_reactive_motion.setChecked(True)
    panel.audio_reactive_color.setChecked(True)
    panel.audio_reactive_strength.setValue(1.4)
    panel.audio_reactive_sensitivity.setValue(1.5)
    panel.audio_reactive_sync_mode.setCurrentIndex(1)
    panel.audio_reactive_brightness.setValue(0.12)
    panel.audio_reactive_saturation.setValue(0.45)
    panel.output_path.setText(str(output_path))

    panel.generate()

    generated = Timeline.load(output_path)
    assert generated.duration_seconds == 3
    assert len(generated.items) == 2
    assert all(item.fade_in_seconds == 0.2 for item in generated.items)
    assert all(item.fade_out_seconds == 0.3 for item in generated.items)
    assert generated.color_brightness == pytest.approx(0.1)
    assert generated.color_contrast == pytest.approx(1.2)
    assert generated.color_saturation == pytest.approx(0.8)
    assert generated.color_gamma == pytest.approx(1.1)
    assert generated.blur_sigma == pytest.approx(2.5)
    assert generated.grain_strength == pytest.approx(24)
    assert generated.audio_reactive_motion is True
    assert generated.audio_reactive_color is True
    assert generated.audio_reactive_strength == pytest.approx(1.4)
    assert generated.audio_reactive_sensitivity == pytest.approx(1.5)
    assert generated.audio_reactive_sync_mode == "combined"
    assert generated.audio_reactive_brightness == pytest.approx(0.12)
    assert generated.audio_reactive_saturation == pytest.approx(0.45)
    assert generated.audio_tracks == []
    assert generated.lyrics is not None
    assert generated.lyrics.lines[0].text == "A simple lyric line"
    assert "Generated 2 visual item(s)" in panel.status_label.text()

    panel.close()



def test_generation_panel_filters_sources_by_collection_and_tag(
    application, tmp_path: Path
) -> None:
    from PIL import Image

    night_path = tmp_path / "night.png"
    day_path = tmp_path / "day.png"
    Image.new("RGB", (320, 180), "navy").save(night_path)
    Image.new("RGB", (320, 180), "gold").save(day_path)

    library_path = tmp_path / "filtered-library.json"
    library = MediaLibrary()
    night = _asset("night-image", night_path, MediaKind.IMAGE)
    night.tags = ["Night", "Dreamy"]
    day = _asset("day-image", day_path, MediaKind.IMAGE)
    day.tags = ["Day"]
    library.add_assets([night, day])
    collection = library.create_collection("Moodboard")
    library.add_assets_to_collection(
        collection.collection_id, ["night-image", "day-image"]
    )
    library.save(library_path)

    output_path = tmp_path / "filtered-generation.json"
    panel = GenerationSettingsPanel(library_path)
    assert panel.source_collection.findData(collection.collection_id) >= 0
    panel.source_collection.setCurrentIndex(
        panel.source_collection.findData(collection.collection_id)
    )
    panel._set_selected_source_tags(("night",))
    panel.duration.setValue(2)
    panel.video_ratio.setValue(0)
    panel.image_min.setValue(2)
    panel.image_max.setValue(2)
    panel.output_path.setText(str(output_path))

    panel.generate()

    generated = Timeline.load(output_path)
    assert generated.items
    assert {item.asset_id for item in generated.items} == {"night-image"}
    assert "Generated" in panel.status_label.text()
    panel.close()


def test_generation_panel_supports_and_or_multi_tag_matching(
    application, tmp_path: Path
) -> None:
    from PIL import Image

    library_path = tmp_path / "multi-tag-library.json"
    library = MediaLibrary()
    records = (
        ("both", ("Night", "Dreamy")),
        ("night-only", ("Night",)),
        ("dreamy-only", ("Dreamy",)),
        ("neither", ("Day",)),
    )
    for asset_id, tags in records:
        image_path = tmp_path / f"{asset_id}.png"
        Image.new("RGB", (320, 180), "navy").save(image_path)
        asset = _asset(asset_id, image_path, MediaKind.IMAGE)
        asset.tags = list(tags)
        library.add_assets([asset])
    library.save(library_path)

    panel = GenerationSettingsPanel(library_path)
    panel._set_selected_source_tags(("dreamy", "night"))

    assert {asset.asset_id for asset in panel._select_source_assets(library)} == {"both"}

    panel.source_tag_mode.setCurrentIndex(panel.source_tag_mode.findData("any"))
    assert {asset.asset_id for asset in panel._select_source_assets(library)} == {
        "both", "night-only", "dreamy-only"
    }

    panel._set_selected_source_tags(())
    assert {asset.asset_id for asset in panel._select_source_assets(library)} == {
        "both", "night-only", "dreamy-only", "neither"
    }
    panel.close()


def test_generation_panel_rejects_empty_collection_and_tag_intersection(
    application, tmp_path: Path, monkeypatch
) -> None:
    from PIL import Image
    from PySide6.QtWidgets import QMessageBox

    image_path = tmp_path / "only-day.png"
    Image.new("RGB", (320, 180), "gold").save(image_path)
    library_path = tmp_path / "empty-filter-library.json"
    library = MediaLibrary()
    asset = _asset("day-only", image_path, MediaKind.IMAGE)
    asset.tags = ["Day"]
    night_path = tmp_path / "night-outside.png"
    Image.new("RGB", (320, 180), "navy").save(night_path)
    outside = _asset("night-outside", night_path, MediaKind.IMAGE)
    outside.tags = ["Night"]
    library.add_assets([asset, outside])
    collection = library.create_collection("Day collection")
    library.add_assets_to_collection(collection.collection_id, ["day-only"])
    library.save(library_path)

    messages = []
    monkeypatch.setattr(
        QMessageBox, "critical",
        lambda parent, title, message: messages.append((title, message)),
    )
    panel = GenerationSettingsPanel(library_path)
    panel.source_collection.setCurrentIndex(
        panel.source_collection.findData(collection.collection_id)
    )
    panel._set_selected_source_tags(("night",))
    panel.duration.setValue(2)
    panel.generate()

    assert messages
    assert "contains no media assets" in messages[0][1]
    assert not (tmp_path / "generated-sequence.json").exists()
    panel.close()


def test_generation_panel_filters_across_multiple_collections(
    application, tmp_path: Path
) -> None:
    library_path = tmp_path / "library.json"
    library = MediaLibrary()
    first_path = tmp_path / "first.png"
    second_path = tmp_path / "second.png"
    both_path = tmp_path / "both.png"
    for asset_id, path in (
        ("first-only", first_path),
        ("second-only", second_path),
        ("both", both_path),
    ):
        Image.new("RGB", (32, 18), "navy").save(path)
        library.add_assets([_asset(asset_id, path, MediaKind.IMAGE)])
    first = library.create_collection("First")
    second = library.create_collection("Second")
    library.add_assets_to_collection(first.collection_id, ["first-only", "both"])
    library.add_assets_to_collection(second.collection_id, ["second-only", "both"])
    library.save(library_path)

    panel = GenerationSettingsPanel(library_path)
    panel._set_selected_additional_collections(
        (first.collection_id, second.collection_id)
    )
    panel.source_collection_mode.setCurrentIndex(
        panel.source_collection_mode.findData("any")
    )
    assert {asset.asset_id for asset in panel._select_source_assets(library)} == {
        "first-only", "second-only", "both"
    }

    panel.source_collection_mode.setCurrentIndex(
        panel.source_collection_mode.findData("all")
    )
    assert {asset.asset_id for asset in panel._select_source_assets(library)} == {"both"}
    panel.close()


def test_generation_panel_saves_applies_and_deletes_generation_profiles(
    application, tmp_path: Path
) -> None:
    from aesthetic_studio.generation import GenerationProfileStore

    library_path = tmp_path / "media-library.json"
    from PIL import Image

    library = MediaLibrary()
    image_path = tmp_path / "night-visual.png"
    Image.new("RGB", (320, 180), "navy").save(image_path)
    tagged_asset = _asset("night-visual", image_path, MediaKind.IMAGE)
    tagged_asset.tags = ["Night", "Dreamy"]
    library.add_assets([tagged_asset])
    collection = library.create_collection("Night visuals")
    library.add_assets_to_collection(collection.collection_id, ["night-visual"])
    extra_collection = library.create_collection("Dreamy visuals")
    library.add_assets_to_collection(extra_collection.collection_id, ["night-visual"])
    library.save(library_path)
    profile_path = tmp_path / "generation-profiles.json"
    panel = GenerationSettingsPanel(library_path, profile_path=profile_path)

    panel.video_ratio.setValue(35)
    panel.visual_coherence.setValue(0.65)
    panel.video_min.setValue(1.0)
    panel.video_max.setValue(3.0)
    panel.image_min.setValue(4.0)
    panel.image_max.setValue(8.0)
    panel.motion.setCurrentText("zoom-in")
    panel.fit_mode.setCurrentText("contain")
    panel.seed.setValue(1234)
    panel.no_repeat.setValue(4)
    panel.max_reuses.setValue(3)
    panel.sync_to_audio.setChecked(True)
    panel.sync_event_mode.setCurrentIndex(4)
    panel.audio_volume.setValue(0.7)
    panel.audio_fade_in.setValue(1.5)
    panel.visual_fade_out.setValue(0.8)
    panel.source_collection.setCurrentIndex(
        panel.source_collection.findData(collection.collection_id)
    )
    panel._set_selected_additional_collections((extra_collection.collection_id,))
    panel.source_collection_mode.setCurrentIndex(
        panel.source_collection_mode.findData("all")
    )
    panel._set_selected_source_tags(("dreamy", "night"))
    panel.source_tag_mode.setCurrentIndex(panel.source_tag_mode.findData("any"))
    panel.music_path.setText("current-song.wav")
    panel.lyric_path.setText("current-lyrics.lrc")
    panel.duration.setValue(91)
    panel.output_path.setText("custom-output.json")

    assert panel.save_profile("Night drive")
    stored = GenerationProfileStore.load(profile_path)
    assert len(stored.profiles) == 1
    profile = next(iter(stored.profiles.values()))
    assert profile.settings.video_ratio == pytest.approx(0.35)
    assert profile.settings.visual_coherence_weight == pytest.approx(0.65)
    assert profile.settings.image_motion == "zoom-in"
    assert profile.settings.seed == 1234
    assert profile.settings.sync_event_types == (
        panel_module.SyncEventType.BEAT,
        panel_module.SyncEventType.ONSET,
        panel_module.SyncEventType.LYRIC_PHRASE,
    )
    assert profile.source_collection_id == collection.collection_id
    assert profile.source_collection_ids == (extra_collection.collection_id,)
    assert profile.source_collection_mode == "all"
    assert profile.source_tags == ("dreamy", "night")
    assert profile.source_tag_mode == "any"
    assert profile.sync_to_audio
    assert profile.audio_volume == pytest.approx(0.7)
    assert profile.visual_fade_out_seconds == pytest.approx(0.8)

    panel.video_ratio.setValue(90)
    panel.visual_coherence.setValue(0.1)
    panel.motion.setCurrentText("pan-left")
    panel.seed.setValue(999)
    panel.sync_to_audio.setChecked(False)
    panel.source_collection.setCurrentIndex(0)
    panel._set_selected_additional_collections(())
    panel.source_collection_mode.setCurrentIndex(
        panel.source_collection_mode.findData("any")
    )
    panel._set_selected_source_tags(())
    panel.source_tag_mode.setCurrentIndex(panel.source_tag_mode.findData("all"))
    assert panel.apply_selected_profile()
    assert panel.video_ratio.value() == 35
    assert panel.visual_coherence.value() == pytest.approx(0.65)
    assert panel.motion.currentText() == "zoom-in"
    assert panel.fit_mode.currentText() == "contain"
    assert panel.seed.value() == 1234
    assert panel.sync_to_audio.isChecked()
    assert panel.source_collection.currentData() == collection.collection_id
    assert panel._selected_additional_collections() == (extra_collection.collection_id,)
    assert panel.source_collection_mode.currentData() == "all"
    assert panel._selected_source_tags() == ("dreamy", "night")
    assert panel.source_tag_mode.currentData() == "any"
    assert panel.music_path.text() == "current-song.wav"
    assert panel.lyric_path.text() == "current-lyrics.lrc"
    assert panel.duration.value() == 91
    assert panel.output_path.text() == "custom-output.json"

    profile_id = panel.profile_combo.currentData()
    assert panel.delete_profile(profile_id)
    assert not GenerationProfileStore.load(profile_path).profiles
    assert panel.profile_combo.count() == 1
    assert not panel.apply_profile_button.isEnabled()
    panel.close()


def test_generation_panel_loads_saved_default_profile_on_startup(
    application, tmp_path: Path
) -> None:
    profile_path = tmp_path / "profiles.json"
    library_path = tmp_path / "library.json"
    panel = GenerationSettingsPanel(library_path, profile_path=profile_path)
    panel.seed.setValue(2468)
    assert panel.save_profile("Default creative")
    profile_id = panel.profile_combo.currentData()
    panel.seed.setValue(7)
    panel.profile_default_checkbox.setChecked(True)
    assert panel._profile_store.default_profile_id == profile_id
    panel.close()

    restored = GenerationSettingsPanel(library_path, profile_path=profile_path)
    assert restored.profile_combo.currentData() == profile_id
    assert restored.profile_default_checkbox.isChecked()
    assert restored.seed.value() == 2468
    restored.close()


def test_generation_panel_defaults_to_full_selected_song(
    application, tmp_path: Path
) -> None:
    panel = GenerationSettingsPanel(tmp_path / "library.json")
    assert panel.duration.value() == 0
    assert panel.duration.specialValueText() == "Full song (default)"
    panel.close()


def test_music_workspace_owns_soundtrack_selection(application) -> None:
    window = MainWindow()
    soundtrack = str(Path("music") / "selected-track.wav")
    window.audio_sync_panel.set_source_audio(soundtrack)

    assert window.generation_panel.music_path.text() == soundtrack
    assert window.generation_panel.music_path.isHidden()
    assert window.audio_sync_panel.audio_path.text() == soundtrack
    assert window.audio_sync_panel.audio_path.isReadOnly()

    analysis_path = str(Path("music") / "selected-track.analysis.json")
    window.audio_sync_panel.analysis_saved.emit(analysis_path)
    assert window.generation_panel.analysis_path.text() == analysis_path
    window.close()


def test_generation_panel_rejects_duplicate_profile_names(
    application, tmp_path: Path, monkeypatch
) -> None:
    from PySide6.QtWidgets import QMessageBox

    messages = []
    monkeypatch.setattr(
        QMessageBox, "critical",
        lambda parent, title, message: messages.append((title, message)),
    )
    panel = GenerationSettingsPanel(
        tmp_path / "missing-library.json",
        profile_path=tmp_path / "profiles.json",
    )
    assert panel.save_profile("Study mix")
    assert not panel.save_profile("study MIX")
    assert len(panel._profile_store.profiles) == 1
    assert "already exists" in messages[0][1]
    panel.close()


def test_generation_panel_uses_requested_music_folder_as_default() -> None:
    assert str(panel_module.DEFAULT_MUSIC_DIRECTORY) == r"E:\Aesthetic\music"


def test_main_window_updates_render_panel_when_project_is_loaded(
    application, tmp_path: Path
) -> None:
    project_path = tmp_path / "music-video.json"
    project = Timeline(name="Music video")
    project.save(project_path)

    window = MainWindow()
    window.load_project(project_path)

    assert window.render_panel.timeline is window.project
    assert window.render_panel.project_path == project_path.resolve()
    assert window.render_panel.output_directory.text() == ".local/renders"
    assert window.render_panel.output_name.text() == "music-video"

    window.close()


def test_render_panel_runs_renderer_in_background_and_reports_success(
    application, tmp_path: Path, monkeypatch
) -> None:
    from PySide6.QtTest import QSignalSpy

    from aesthetic_studio.gui.render_panel import RenderSettingsPanel
    from aesthetic_studio.rendering import FFmpegRenderResult

    source = tmp_path / "source.png"
    source.touch()
    timeline = Timeline(
        name="Render test",
        items=[
            TimelineItem(
                source_path=str(source),
                kind=TimelineItemKind.IMAGE,
                start_seconds=0,
                duration_seconds=2,
            )
        ],
    )
    output = tmp_path / "result.mp4"
    panel = RenderSettingsPanel()
    panel.set_project(timeline, tmp_path / "project.json")
    panel.output_directory.setText(str(tmp_path))
    panel.output_name.setText(output.stem)

    render_calls = []

    def fake_render(
        received_timeline, output_path, *, overwrite, timeout_seconds, cancel_check=None,
        progress_callback=None,
    ):
        assert callable(progress_callback)
        progress_callback("FFmpeg frame 10")
        render_calls.append(
            (received_timeline, output_path, overwrite, timeout_seconds)
        )
        return FFmpegRenderResult(
            output_path=str(output),
            duration_seconds=2,
            file_size_bytes=1024 * 1024,
            width=1920,
            height=1080,
            has_audio=False,
            command=("ffmpeg",),
        )

    monkeypatch.setattr(
        "aesthetic_studio.gui.render_panel.render_timeline", fake_render
    )
    completed = QSignalSpy(panel.render_completed)
    failed = QSignalSpy(panel.render_failed)

    panel.start_render()

    if not _wait_for_signal(application, completed):
        _wait_for_signal(application, failed, 1000)
        pytest.fail(
            f"Render did not complete successfully: "
            f"{failed.at(0)[0] if failed.count() else 'no error signal received'}"
        )
    assert completed.count() == 1
    assert len(render_calls) == 1
    assert render_calls[0][0] == timeline
    assert Path(render_calls[0][1]).name.startswith("result-001-seed-")
    assert render_calls[0][2:] == (False, None)
    application.processEvents()
    assert "Render complete" in panel.status_label.text()
    assert panel.progress.isHidden()

    panel.close()


def test_render_panel_reports_renderer_errors_without_crashing(
    application, tmp_path: Path, monkeypatch
) -> None:
    from PySide6.QtTest import QSignalSpy

    from aesthetic_studio.gui.render_panel import RenderSettingsPanel
    from aesthetic_studio.rendering import FFmpegRenderError

    panel = RenderSettingsPanel()
    panel.set_project(Timeline(name="Broken project"), None)

    def fail_render(*args, **kwargs):
        raise FFmpegRenderError("FFmpeg was not found.")

    monkeypatch.setattr(
        "aesthetic_studio.gui.render_panel.render_timeline", fail_render
    )
    failed = QSignalSpy(panel.render_failed)

    panel.start_render()

    assert _wait_for_signal(application, failed)
    assert failed.count() == 1
    thread = panel._thread
    if thread is not None:
        thread.wait(5000)
    application.processEvents()
    assert "FFmpeg was not found" in panel.status_label.text()
    assert panel.render_button.isEnabled()

    panel.close()


def test_generation_panel_audio_sync_controls_are_disabled_by_default(
    application,
) -> None:
    panel = GenerationSettingsPanel()

    assert not panel.sync_to_audio.isChecked()
    assert not panel.sync_interval.isEnabled()
    assert not panel.sync_tolerance.isEnabled()
    assert not panel.sync_min_gap.isEnabled()
    assert not panel.sync_event_mode.isEnabled()
    assert not panel.lyric_path.isEnabled()

    panel.sync_to_audio.setChecked(True)

    assert panel.sync_event_mode.isEnabled()
    assert panel.lyric_path.isEnabled()
    assert panel.sync_interval.isEnabled()
    assert panel.sync_tolerance.isEnabled()
    assert panel.sync_min_gap.isEnabled()

    panel.sync_to_audio.setChecked(False)

    assert not panel.sync_interval.isEnabled()
    assert not panel.sync_tolerance.isEnabled()
    assert not panel.sync_min_gap.isEnabled()
    assert not panel.sync_event_mode.isEnabled()
    assert not panel.lyric_path.isEnabled()
    panel.close()


def test_generation_panel_passes_audio_analysis_to_sequence_generator(
    application, tmp_path: Path, monkeypatch
) -> None:
    from PySide6.QtTest import QSignalSpy

    from aesthetic_studio.audio.analysis import AudioAnalysis, SyncEvent, SyncEventType

    image_path = tmp_path / "sync-source.png"
    from PIL import Image
    Image.new("RGB", (320, 180), "teal").save(image_path)
    library_path = tmp_path / "sync-library.json"
    library = MediaLibrary()
    library.add_assets([_asset("sync-image", image_path, MediaKind.IMAGE)])
    library.save(library_path)

    music_path = tmp_path / "sync-track.mp3"
    music_path.touch()
    music_asset = MediaAsset(
        asset_id="sync-audio",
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
            SyncEvent(1.9, SyncEventType.BEAT, event_id="gui-beat-one"),
            SyncEvent(4.1, SyncEventType.ONSET, event_id="gui-onset-two"),
        ],
        tempo_bpm=120,
        analysis_method="test",
    )
    monkeypatch.setattr(
        "aesthetic_studio.gui.generation_panel.load_music_asset",
        lambda path: music_asset,
    )
    analysis_calls = []
    analysis_thread_ids = []

    def fake_analyze(path):
        analysis_calls.append(path)
        analysis_thread_ids.append(threading.get_ident())
        return analysis
    monkeypatch.setattr(
        "aesthetic_studio.gui.generation_panel.analyze_audio_file", fake_analyze
    )

    lyric_path = tmp_path / "sync-lyrics.lrc"
    lyric_path.write_text(
        "[00:02.10]First phrase\n[00:04.20]Second phrase\n",
        encoding="utf-8",
    )
    output_path = tmp_path / "gui-synced.json"
    panel = GenerationSettingsPanel(library_path)
    panel.music_path.setText(str(music_path))
    panel.lyric_path.setText(str(lyric_path))
    panel.sync_to_audio.setChecked(True)
    panel.sync_event_mode.setCurrentIndex(2)
    panel.sync_interval.setValue(2)
    panel.sync_tolerance.setValue(0.2)
    panel.sync_min_gap.setValue(0.5)
    panel.video_ratio.setValue(0)
    panel.duration.setValue(0)
    panel.output_path.setText(str(output_path))

    generated_spy = QSignalSpy(panel.timeline_generated)
    panel.generate()
    assert not panel.generate_button.isEnabled()
    assert not panel._settings_content.isEnabled()

    assert _wait_for_signal(application, generated_spy)
    if panel._analysis_thread is not None:
        panel._analysis_thread.wait(5000)
    application.processEvents()
    generated = Timeline.load(output_path)
    assert analysis_calls == [str(music_path)]
    assert len(analysis_thread_ids) == 1
    assert analysis_thread_ids[0] != threading.get_ident()
    assert [item.duration_seconds for item in generated.items] == pytest.approx(
        [2.1, 2.1, 1.8]
    )
    assert len(generated.audio_tracks) == 1
    assert generated.lyrics is not None
    assert [line.start_seconds for line in generated.lyrics.lines] == pytest.approx(
        [2.1, 4.2]
    )
    assert "Audio sync: 120.0 BPM; 4 event(s)" in panel.status_label.text()
    assert panel.generate_button.isEnabled()
    assert panel._analysis_thread is None
    panel.close()


def test_generation_panel_requires_music_when_audio_sync_is_enabled(
    application, tmp_path: Path, monkeypatch
) -> None:
    from PySide6.QtWidgets import QMessageBox

    image_path = tmp_path / "sync-required.png"
    from PIL import Image
    Image.new("RGB", (320, 180), "teal").save(image_path)
    library_path = tmp_path / "sync-required-library.json"
    library = MediaLibrary()
    library.add_assets([_asset("sync-required-image", image_path, MediaKind.IMAGE)])
    library.save(library_path)

    messages = []
    monkeypatch.setattr(
        QMessageBox, "critical",
        lambda parent, title, message: messages.append((title, message)),
    )
    panel = GenerationSettingsPanel(library_path)
    panel.sync_to_audio.setChecked(True)
    panel.duration.setValue(5)
    panel.generate()

    assert messages
    assert "Choose a soundtrack" in messages[0][1]
    assert panel.generate_button.isEnabled()
    panel.close()



def test_render_panel_audio_reactive_controls_require_a_single_soundtrack(
    application,
) -> None:
    from aesthetic_studio.gui.render_panel import RenderSettingsPanel

    panel = RenderSettingsPanel()
    panel.set_project(Timeline(name="No soundtrack"), None)
    assert not panel.audio_reactive.isEnabled()
    assert not panel.color_reactive.isEnabled()
    assert not panel.color_brightness.isEnabled()
    assert not panel.color_saturation.isEnabled()
    assert not panel.motion_strength.isEnabled()
    assert not panel.motion_sensitivity.isEnabled()
    assert not panel.motion_sync_mode.isEnabled()

    timeline = Timeline(name="With soundtrack")
    timeline.audio_tracks = [
        AudioTrack(
            source_path="track.mp3",
            start_seconds=0,
            source_in_seconds=0,
            duration_seconds=4,
        )
    ]
    panel.set_project(timeline, None)
    assert panel.audio_reactive.isEnabled()
    assert panel.color_reactive.isEnabled()
    assert not panel.color_brightness.isEnabled()
    assert not panel.color_saturation.isEnabled()
    assert not panel.audio_reactive.isChecked()
    assert not panel.color_reactive.isChecked()
    panel.audio_reactive.setChecked(True)
    assert panel.motion_strength.isEnabled()
    assert panel.motion_sensitivity.isEnabled()
    assert panel.motion_sync_mode.isEnabled()
    assert panel.motion_sync_mode.currentData() == "energy"
    panel.audio_reactive.setChecked(False)
    assert not panel.motion_strength.isEnabled()
    panel.color_reactive.setChecked(True)
    assert panel.color_brightness.isEnabled()
    assert panel.color_saturation.isEnabled()
    assert panel.motion_strength.isEnabled()
    assert panel.motion_sensitivity.isEnabled()
    assert panel.motion_sync_mode.isEnabled()
    panel.color_reactive.setChecked(False)
    assert not panel.color_brightness.isEnabled()
    assert not panel.color_saturation.isEnabled()
    assert not panel.motion_strength.isEnabled()
    assert not panel.motion_sensitivity.isEnabled()
    assert not panel.motion_sync_mode.isEnabled()
    panel.close()


def test_audio_reactive_curve_builder_filters_static_and_partial_clips(
    tmp_path: Path, monkeypatch
) -> None:
    from aesthetic_studio.audio.energy import AudioEnergyEnvelope, AudioEnergyPoint
    from aesthetic_studio.gui.render_panel import build_audio_reactive_curves
    from aesthetic_studio.project.models import AudioTrack

    soundtrack = tmp_path / "track.wav"
    moving = TimelineItem(
        source_path=str(tmp_path / "moving.png"),
        kind=TimelineItemKind.IMAGE,
        start_seconds=0,
        duration_seconds=2,
        image_motion="zoom-in",
        item_id="moving",
    )
    static = TimelineItem(
        source_path=str(tmp_path / "static.png"),
        kind=TimelineItemKind.IMAGE,
        start_seconds=2,
        duration_seconds=2,
        image_motion="static",
        item_id="static",
    )
    timeline = Timeline(
        items=[moving, static],
        audio_tracks=[
            AudioTrack(
                source_path=str(soundtrack),
                start_seconds=0,
                source_in_seconds=0,
                duration_seconds=4,
            )
        ],
    )
    envelope = AudioEnergyEnvelope(
        source_path=str(soundtrack),
        duration_seconds=4,
        points=(
            AudioEnergyPoint(0, 0),
            AudioEnergyPoint(2, 1),
            AudioEnergyPoint(4, 0),
        ),
        hop_length=512,
    )
    monkeypatch.setattr(
        "aesthetic_studio.gui.render_panel.analyze_audio_energy",
        lambda path: envelope,
    )

    curves = build_audio_reactive_curves(timeline, strength=0.5, sensitivity=1.0)

    assert list(curves) == ["moving"]
    assert curves["moving"].points[0].intensity == 0
    assert curves["moving"].points[-1].intensity == pytest.approx(0.5)
    assert max(point.intensity for point in curves["moving"].points) == pytest.approx(0.5)


def test_audio_reactive_curve_builder_rejects_missing_moving_images(
    application,
) -> None:
    from aesthetic_studio.gui.render_panel import build_audio_reactive_curves

    timeline = Timeline(
        items=[
            TimelineItem(
                source_path="still.png",
                kind=TimelineItemKind.IMAGE,
                start_seconds=0,
                duration_seconds=2,
                image_motion="static",
            )
        ]
    )
    with pytest.raises(ValueError, match="at least one image clip"):
        build_audio_reactive_curves(timeline)


def test_render_panel_passes_audio_reactive_curves_from_background_worker(
    application, tmp_path: Path, monkeypatch
) -> None:
    from PySide6.QtTest import QSignalSpy

    from aesthetic_studio.audio.energy import AudioEnergyEnvelope, AudioEnergyPoint
    from aesthetic_studio.gui.render_panel import RenderSettingsPanel
    from aesthetic_studio.rendering import FFmpegRenderResult

    source = tmp_path / "source.png"
    source.touch()
    soundtrack = tmp_path / "track.wav"
    soundtrack.touch()
    timeline = Timeline(
        name="Reactive render",
        items=[
            TimelineItem(
                source_path=str(source),
                kind=TimelineItemKind.IMAGE,
                start_seconds=0,
                duration_seconds=2,
                image_motion="zoom-in",
                item_id="moving-still",
            )
        ],
        audio_tracks=[
            AudioTrack(
                source_path=str(soundtrack),
                start_seconds=0,
                source_in_seconds=0,
                duration_seconds=2,
            )
        ],
    )
    envelope = AudioEnergyEnvelope(
        source_path=str(soundtrack),
        duration_seconds=2,
        points=(
            AudioEnergyPoint(0, 0),
            AudioEnergyPoint(1, 1),
            AudioEnergyPoint(2, 0),
        ),
        hop_length=512,
    )
    analysis_threads = []
    render_calls = []

    def fake_analysis(path):
        analysis_threads.append(threading.get_ident())
        return envelope

    def fake_render(
        received_timeline,
        output_path,
        *,
        overwrite,
        timeout_seconds,
        image_motion_curves,
        cancel_check=None,
        progress_callback=None,
    ):
        render_calls.append(
            (received_timeline, output_path, overwrite, timeout_seconds, image_motion_curves)
        )
        return FFmpegRenderResult(
            output_path=str(output_path),
            duration_seconds=2,
            file_size_bytes=1024,
            width=1920,
            height=1080,
            has_audio=True,
            command=("ffmpeg",),
        )

    monkeypatch.setattr(
        "aesthetic_studio.gui.render_panel.analyze_audio_energy", fake_analysis
    )
    monkeypatch.setattr(
        "aesthetic_studio.gui.render_panel.render_timeline", fake_render
    )

    panel = RenderSettingsPanel()
    panel.set_project(timeline, None)
    panel.output_directory.setText(str(tmp_path))
    panel.output_name.setText("reactive")
    panel.audio_reactive.setChecked(True)
    panel.motion_strength.setValue(50)
    panel.color_brightness.setValue(12)
    panel.color_saturation.setValue(45)
    completed = QSignalSpy(panel.render_completed)
    failed = QSignalSpy(panel.render_failed)

    panel.start_render()

    if not _wait_for_signal(application, completed):
        _wait_for_signal(application, failed, 1000)
        pytest.fail(
            f"Reactive render failed: "
            f"{failed.at(0)[0] if failed.count() else 'no error signal received'}"
        )
    assert analysis_threads and analysis_threads[0] != threading.get_ident()
    assert len(render_calls) == 1
    curves = render_calls[0][4]
    assert list(curves) == ["moving-still"]
    assert max(point.intensity for point in curves["moving-still"].points) == pytest.approx(0.5)
    assert "audio-reactive motion on 1 image clip" in panel.status_label.text()
    panel.close()




def test_render_panel_combines_motion_and_color_effects_from_one_audio_analysis(
    application, tmp_path: Path, monkeypatch
) -> None:
    from PySide6.QtTest import QSignalSpy

    from aesthetic_studio.audio.energy import AudioEnergyEnvelope, AudioEnergyPoint
    from aesthetic_studio.gui.render_panel import RenderSettingsPanel
    from aesthetic_studio.rendering import FFmpegRenderResult

    soundtrack = tmp_path / "combined-track.wav"
    timeline = Timeline(
        name="Combined reactive render",
        items=[
            TimelineItem(
                source_path=str(tmp_path / "moving.png"),
                kind=TimelineItemKind.IMAGE,
                start_seconds=0,
                duration_seconds=2,
                image_motion="zoom-in",
                item_id="moving-image",
            ),
            TimelineItem(
                source_path=str(tmp_path / "clip.mp4"),
                kind=TimelineItemKind.VIDEO,
                start_seconds=2,
                duration_seconds=2,
                item_id="video-clip",
            ),
        ],
        audio_tracks=[
            AudioTrack(
                source_path=str(soundtrack),
                start_seconds=0,
                source_in_seconds=0,
                duration_seconds=4,
            )
        ],
    )
    envelope = AudioEnergyEnvelope(
        source_path=str(soundtrack),
        duration_seconds=4,
        points=(
            AudioEnergyPoint(0, 0),
            AudioEnergyPoint(2, 1),
            AudioEnergyPoint(4, 0),
        ),
        hop_length=512,
    )
    analysis_calls = []
    render_calls = []

    def fake_analysis(path):
        analysis_calls.append(path)
        return envelope

    def fake_render(
        received_timeline,
        output_path,
        *,
        overwrite,
        timeout_seconds,
        image_motion_curves,
        visual_effect_curves,
        brightness_amount,
        saturation_amount,
        cancel_check=None,
        progress_callback=None,
    ):
        render_calls.append(
            (image_motion_curves, visual_effect_curves, brightness_amount, saturation_amount)
        )
        return FFmpegRenderResult(
            output_path=str(output_path),
            duration_seconds=4,
            file_size_bytes=1024,
            width=1920,
            height=1080,
            has_audio=True,
            command=("ffmpeg",),
        )

    monkeypatch.setattr(
        "aesthetic_studio.gui.render_panel.analyze_audio_energy", fake_analysis
    )
    monkeypatch.setattr(
        "aesthetic_studio.gui.render_panel.render_timeline", fake_render
    )

    panel = RenderSettingsPanel()
    panel.set_project(timeline, None)
    panel.output_directory.setText(str(tmp_path))
    panel.output_name.setText("combined")
    panel.audio_reactive.setChecked(True)
    panel.color_reactive.setChecked(True)
    panel.motion_strength.setValue(50)
    panel.color_brightness.setValue(12)
    panel.color_saturation.setValue(45)
    completed = QSignalSpy(panel.render_completed)
    failed = QSignalSpy(panel.render_failed)

    panel.start_render()

    if not _wait_for_signal(application, completed):
        _wait_for_signal(application, failed, 1000)
        pytest.fail(
            f"Combined reactive render failed: "
            f"{failed.at(0)[0] if failed.count() else 'no error signal received'}"
        )

    assert analysis_calls == [str(soundtrack)]
    assert len(render_calls) == 1
    motion_curves, effect_curves, brightness_amount, saturation_amount = render_calls[0]
    assert brightness_amount == pytest.approx(0.12)
    assert saturation_amount == pytest.approx(0.45)
    assert list(motion_curves) == ["moving-image"]
    assert list(effect_curves) == ["moving-image", "video-clip"]
    assert max(
        point.intensity for point in effect_curves["video-clip"].points
    ) == pytest.approx(0.5)
    assert "motion on 1 image clip" in panel.status_label.text()
    assert "color effects on 2 visual clip" in panel.status_label.text()
    panel.close()


def test_audio_reactive_effect_builder_supports_static_images_and_video(
    tmp_path: Path, monkeypatch
) -> None:
    from aesthetic_studio.audio.energy import AudioEnergyEnvelope, AudioEnergyPoint
    from aesthetic_studio.gui.render_panel import build_audio_reactive_effect_curves

    soundtrack = tmp_path / "effects.wav"
    timeline = Timeline(
        items=[
            TimelineItem(
                source_path=str(tmp_path / "still.png"),
                kind=TimelineItemKind.IMAGE,
                start_seconds=0,
                duration_seconds=2,
                image_motion="static",
                item_id="still-image",
            ),
            TimelineItem(
                source_path=str(tmp_path / "video.mp4"),
                kind=TimelineItemKind.VIDEO,
                start_seconds=2,
                duration_seconds=2,
                item_id="video",
            ),
        ],
        audio_tracks=[
            AudioTrack(
                source_path=str(soundtrack),
                start_seconds=0,
                source_in_seconds=0,
                duration_seconds=4,
            )
        ],
    )
    envelope = AudioEnergyEnvelope(
        source_path=str(soundtrack),
        duration_seconds=4,
        points=(
            AudioEnergyPoint(0, 0),
            AudioEnergyPoint(2, 1),
            AudioEnergyPoint(4, 0),
        ),
        hop_length=512,
    )
    monkeypatch.setattr(
        "aesthetic_studio.gui.render_panel.analyze_audio_energy",
        lambda path: envelope,
    )

    curves = build_audio_reactive_effect_curves(
        timeline, strength=0.5, sensitivity=1.0
    )

    assert list(curves) == ["still-image", "video"]
    assert max(point.intensity for point in curves["still-image"].points) == pytest.approx(0.5)
    assert max(point.intensity for point in curves["video"].points) == pytest.approx(0.5)

def test_audio_reactive_event_modes_combine_detected_beats_and_onsets(
    tmp_path: Path, monkeypatch
) -> None:
    from aesthetic_studio.audio.analysis import AudioAnalysis, SyncEvent, SyncEventType
    from aesthetic_studio.audio.energy import AudioEnergyEnvelope, AudioEnergyPoint
    from aesthetic_studio.audio.visual import AudioVisualAnalysis
    from aesthetic_studio.gui.render_panel import build_audio_reactive_curves

    soundtrack = tmp_path / "events.wav"
    item = TimelineItem(
        source_path=str(tmp_path / "moving.png"),
        kind=TimelineItemKind.IMAGE,
        start_seconds=0,
        duration_seconds=2,
        image_motion="zoom-in",
        item_id="event-driven",
    )
    timeline = Timeline(
        items=[item],
        audio_tracks=[
            AudioTrack(
                source_path=str(soundtrack),
                start_seconds=0,
                source_in_seconds=0,
                duration_seconds=2,
            )
        ],
    )
    envelope = AudioEnergyEnvelope(
        source_path=str(soundtrack),
        duration_seconds=2,
        points=(
            AudioEnergyPoint(0, 0),
            AudioEnergyPoint(1, 0.2),
            AudioEnergyPoint(2, 0),
        ),
        hop_length=512,
    )
    analysis = AudioAnalysis(
        source_path=str(soundtrack),
        duration_seconds=2,
        events=[
            SyncEvent(1, SyncEventType.BEAT, event_id="beat", strength=1),
            SyncEvent(1.5, SyncEventType.ONSET, event_id="onset", strength=0.8),
            SyncEvent(
                1,
                SyncEventType.LYRIC_WORD,
                event_id="lyric",
                strength=1,
                label="word",
            ),
        ],
    )
    visual_analysis = AudioVisualAnalysis(energy=envelope, sync=analysis)
    monkeypatch.setattr(
        "aesthetic_studio.gui.render_panel.analyze_audio_visuals",
        lambda path: visual_analysis,
    )

    combined = build_audio_reactive_curves(timeline, sync_mode="combined")
    event_only = build_audio_reactive_curves(timeline, sync_mode="events")

    assert combined["event-driven"].points[0].intensity == 0
    assert max(point.intensity for point in combined["event-driven"].points) > 0
    assert max(point.intensity for point in event_only["event-driven"].points) > 0
    assert max(point.intensity for point in event_only["event-driven"].points) > max(
        point.intensity for point in combined["event-driven"].points
    )


def test_audio_reactive_event_modes_propagate_detector_errors(
    tmp_path: Path, monkeypatch
) -> None:
    from aesthetic_studio.gui.render_panel import build_audio_reactive_curves

    soundtrack = tmp_path / "events.wav"
    timeline = Timeline(
        items=[
            TimelineItem(
                source_path="moving.png",
                kind=TimelineItemKind.IMAGE,
                start_seconds=0,
                duration_seconds=2,
                image_motion="zoom-in",
            )
        ],
        audio_tracks=[
            AudioTrack(
                source_path=str(soundtrack),
                start_seconds=0,
                source_in_seconds=0,
                duration_seconds=2,
            )
        ],
    )

    def unavailable(path):
        raise RuntimeError("Optional combined audio analysis unavailable.")

    monkeypatch.setattr(
        "aesthetic_studio.gui.render_panel.analyze_audio_visuals", unavailable
    )
    with pytest.raises(RuntimeError, match="Optional combined audio analysis unavailable"):
        build_audio_reactive_curves(timeline, sync_mode="combined")


def test_render_panel_generates_temporary_preview_and_clears_it_on_project_change(
    application, tmp_path: Path, monkeypatch
) -> None:
    from PySide6.QtTest import QSignalSpy

    from aesthetic_studio.gui.render_panel import RenderSettingsPanel
    from aesthetic_studio.rendering import FFmpegRenderResult

    source = tmp_path / "preview-source.png"
    source.touch()
    timeline = Timeline(
        name="Preview test",
        items=[
            TimelineItem(
                source_path=str(source),
                kind=TimelineItemKind.IMAGE,
                start_seconds=0,
                duration_seconds=3,
            )
        ],
    )
    calls = []

    def fake_render(received_timeline, output_path, **options):
        Path(output_path).write_bytes(b"temporary preview")
        calls.append((received_timeline, output_path, options))
        return FFmpegRenderResult(
            output_path=str(Path(output_path).resolve()),
            duration_seconds=3,
            file_size_bytes=len(b"temporary preview"),
            width=received_timeline.width,
            height=received_timeline.height,
            has_audio=False,
            command=("ffmpeg",),
        )

    monkeypatch.setattr(
        "aesthetic_studio.gui.render_panel.render_timeline", fake_render
    )
    panel = RenderSettingsPanel()
    panel.set_project(timeline, tmp_path / "project.json")
    panel.output_directory.setText(str(tmp_path))
    panel.output_name.setText("final-export")
    ready = QSignalSpy(panel.preview_ready)
    failed = QSignalSpy(panel.preview_failed)

    panel.start_preview()

    if not _wait_for_signal(application, ready):
        _wait_for_signal(application, failed, 1000)
        pytest.fail(
            "Preview did not complete: "
            f"{failed.at(0)[0] if failed.count() else 'no error signal received'}"
        )
    thread = panel._thread
    if thread is not None:
        thread.wait(5000)
    application.processEvents()

    preview_path = Path(ready.at(0)[0])
    assert preview_path.is_file()
    assert preview_path.name == "preview.mp4"
    assert preview_path != tmp_path / f"{panel.output_name.text()}.mp4"
    assert len(calls) == 1
    assert calls[0][0] is timeline
    assert calls[0][1] == str(preview_path)
    assert calls[0][2]["overwrite"] is False
    assert calls[0][2]["timeout_seconds"] is None
    assert callable(calls[0][2]["cancel_check"])
    assert panel.player.source().toLocalFile() == str(preview_path)
    assert panel.play_button.isEnabled()
    assert panel.render_button.isEnabled()

    panel.set_project(Timeline(name="Changed project"), None)
    assert not preview_path.exists()
    assert panel.player.source().isEmpty()

    panel.close()


def test_render_panel_disables_preview_without_visual_items(application) -> None:
    from aesthetic_studio.gui.render_panel import RenderSettingsPanel

    panel = RenderSettingsPanel()
    panel.set_project(Timeline(name="Empty project"), None)

    assert not panel.preview_button.isEnabled()
    panel.start_preview()
    assert "Add visual clips" in panel.status_label.text()

    panel.close()



def test_timeline_panel_loads_and_caches_soundtrack_waveform(
    application, tmp_path: Path, monkeypatch
) -> None:
    from aesthetic_studio.gui.timeline_panel import TimelineEditorPanel
    from aesthetic_studio.gui.waveform import WaveformData

    soundtrack = tmp_path / "soundtrack.wav"
    soundtrack.write_bytes(b"audio")
    waveform = WaveformData(
        peaks=(0.1, 0.4, 0.8, 0.2),
        duration_seconds=2.0,
        samples_per_second=2.0,
    )
    calls = []

    def fake_decode(path, **kwargs):
        calls.append(path)
        return waveform

    monkeypatch.setattr(
        "aesthetic_studio.gui.waveform.decode_waveform", fake_decode
    )
    panel = TimelineEditorPanel()
    timeline = Timeline(
        name="Waveform project",
        items=[
            TimelineItem(
                source_path=str(tmp_path / "visual.png"),
                kind=TimelineItemKind.IMAGE,
                start_seconds=0,
                duration_seconds=4,
            )
        ],
        audio_tracks=[
            AudioTrack(
                source_path=str(soundtrack),
                start_seconds=1,
                source_in_seconds=0.5,
                duration_seconds=2,
            )
        ],
    )

    panel.set_timeline(timeline)
    deadline = time.monotonic() + 2
    while "waveform ready" not in panel.waveform_status.text() and time.monotonic() < deadline:
        application.processEvents()
        time.sleep(0.01)

    assert "waveform ready" in panel.waveform_status.text()
    assert panel.timeline_canvas.waveform_data is waveform
    assert panel.timeline_canvas.timeline is timeline
    assert calls == [str(soundtrack)]

    panel.set_timeline(timeline)
    assert panel.timeline_canvas.waveform_data is waveform
    assert calls == [str(soundtrack)]

    panel.wait_for_waveform()
    application.processEvents()
    panel.close()


def test_timeline_panel_explains_when_no_soundtrack_is_assigned(application) -> None:
    from aesthetic_studio.gui.timeline_panel import TimelineEditorPanel

    panel = TimelineEditorPanel()
    panel.set_timeline(Timeline(name="No soundtrack"))

    assert "No soundtrack" in panel.waveform_status.text()
    assert panel.timeline_canvas.waveform_data is None

    panel.close()


def test_graphical_timeline_scales_clips_and_selects_them(application) -> None:
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QSignalSpy, QTest

    from aesthetic_studio.gui.timeline_canvas import TimelineCanvas

    timeline = Timeline(
        name="Graphical timeline",
        items=[
            TimelineItem(
                source_path="first.png",
                kind=TimelineItemKind.IMAGE,
                start_seconds=0,
                duration_seconds=3,
            ),
            TimelineItem(
                source_path="second.mp4",
                kind=TimelineItemKind.VIDEO,
                start_seconds=3,
                duration_seconds=2,
            ),
        ],
        audio_tracks=[
            AudioTrack(
                source_path="music.wav",
                start_seconds=1,
                source_in_seconds=0.25,
                duration_seconds=4,
            )
        ],
    )
    canvas = TimelineCanvas()
    selected = QSignalSpy(canvas.clip_selected)
    canvas.set_timeline(timeline)
    canvas.show()
    application.processEvents()

    first = canvas.clip_geometry(timeline.items[0].item_id)
    second = canvas.clip_geometry(timeline.items[1].item_id)
    assert first is not None
    assert second is not None
    assert first[0] < second[0]
    assert first[0] + first[2] == second[0]
    audio_start_x = canvas.LEFT_GUTTER + round(
        timeline.audio_tracks[0].start_seconds * canvas._scale
    )
    assert first[0] < audio_start_x < second[0]

    x, y, width, height = second
    QTest.mouseClick(
        canvas,
        Qt.MouseButton.LeftButton,
        pos=QPoint(x + width // 2, y + height // 2),
    )
    assert selected.count() == 1
    assert selected.at(0)[0] == timeline.items[1].item_id
    canvas.close()


def test_timeline_text_overlay_hover_shows_full_content_and_timing(application) -> None:
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    from aesthetic_studio.gui.timeline_canvas import TimelineCanvas

    overlay = TextOverlay(
        text="A complete lyric line that cannot fit inside the block",
        start_seconds=1.0,
        duration_seconds=0.25,
    )
    canvas = TimelineCanvas()
    canvas.set_timeline(
        Timeline(
            name="Overlay hover",
            items=[
                TimelineItem(
                    source_path="background.png",
                    kind=TimelineItemKind.IMAGE,
                    start_seconds=0,
                    duration_seconds=4,
                )
            ],
            text_overlays=[overlay],
        )
    )
    canvas.show()
    application.processEvents()

    geometry = canvas.text_overlay_geometry(overlay.overlay_id)
    assert geometry is not None
    left, top, width, height = geometry
    QTest.mouseMove(
        canvas,
        QPoint(left + width // 2, top + height // 2),
    )
    application.processEvents()

    tooltip = canvas.toolTip()
    assert overlay.text in tooltip
    assert "Start: 1.000 s" in tooltip
    assert "Duration: 0.250 s" in tooltip
    assert "End: 1.250 s" in tooltip
    assert canvas.cursor().shape() == Qt.CursorShape.PointingHandCursor

    canvas.close()


def test_graphical_timeline_drag_emits_reorder_and_resize_requests(application) -> None:
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QSignalSpy, QTest

    from aesthetic_studio.gui.timeline_canvas import TimelineCanvas

    timeline = Timeline(
        name="Direct manipulation",
        items=[
            TimelineItem(
                source_path="first.png",
                kind=TimelineItemKind.IMAGE,
                start_seconds=0,
                duration_seconds=2,
            ),
            TimelineItem(
                source_path="second.png",
                kind=TimelineItemKind.IMAGE,
                start_seconds=2,
                duration_seconds=2,
            ),
        ],
    )
    canvas = TimelineCanvas()
    canvas.set_timeline(timeline)
    canvas.show()
    application.processEvents()

    reordered = QSignalSpy(canvas.clips_reorder_requested)
    duration_changed = QSignalSpy(canvas.clip_duration_requested)
    start_changed = QSignalSpy(canvas.clip_start_requested)
    first = canvas.clip_geometry(timeline.items[0].item_id)
    second = canvas.clip_geometry(timeline.items[1].item_id)
    assert first is not None and second is not None

    start = QPoint(first[0] + first[2] // 2, first[1] + first[3] // 2)
    end = QPoint(second[0] + second[2] // 2 + 20, second[1] + second[3] // 2)
    QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(canvas, end, 50)
    QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=end)
    assert reordered.count() == 1
    assert reordered.at(0)[0] == [timeline.items[1].item_id, timeline.items[0].item_id]

    right_edge = QPoint(first[0] + first[2] - 2, first[1] + first[3] // 2)
    wider_edge = QPoint(right_edge.x() + round(canvas._scale * 0.5), right_edge.y())
    QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=right_edge)
    QTest.mouseMove(canvas, wider_edge, 50)
    QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=wider_edge)
    assert duration_changed.count() == 1
    assert duration_changed.at(0) == [timeline.items[0].item_id, 2.5]

    left_edge = QPoint(second[0] + 2, second[1] + second[3] // 2)
    earlier_edge = QPoint(left_edge.x() - round(canvas._scale * 0.5), left_edge.y())
    QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=left_edge)
    QTest.mouseMove(canvas, earlier_edge, 50)
    QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=earlier_edge)
    assert start_changed.count() == 1
    assert start_changed.at(0) == [timeline.items[1].item_id, 1.5]
    canvas.close()


def test_graphical_timeline_edits_preserve_locked_clip_boundaries(application) -> None:
    from aesthetic_studio.gui.timeline_panel import TimelineEditorPanel

    items = [
        TimelineItem(
            source_path=f"clip-{index}.png",
            kind=TimelineItemKind.IMAGE,
            start_seconds=index * 2,
            duration_seconds=2,
            locked=index == 2,
        )
        for index in range(3)
    ]
    panel = TimelineEditorPanel()
    panel.set_timeline(Timeline(name="Locked boundary", items=items))

    panel._apply_canvas_duration(items[1].item_id, 3.0)
    assert panel.timeline.items[1].duration_seconds == 2
    assert "locked" in panel.status.text().lower()

    panel._apply_canvas_start_time(items[1].item_id, 2.5)
    assert panel.timeline.items[1].start_seconds == 2
    assert "locked" in panel.status.text().lower()

    panel._apply_drag_order(
        [items[1].item_id, items[0].item_id, items[2].item_id], items[1].item_id
    )
    assert [clip.item_id for clip in panel.timeline.items] == [
        items[1].item_id, items[0].item_id, items[2].item_id
    ]
    assert panel.timeline.items[2].locked

    panel._apply_drag_order(
        [items[1].item_id, items[2].item_id, items[0].item_id], items[0].item_id
    )
    assert [clip.item_id for clip in panel.timeline.items] == [
        items[1].item_id, items[0].item_id, items[2].item_id
    ]
    assert "fixed boundaries" in panel.status.text().lower()
    panel.close()


def test_graphical_timeline_zoom_and_playhead_are_time_scaled(application) -> None:
    from aesthetic_studio.gui.timeline_canvas import TimelineCanvas

    timeline = Timeline(
        name="Zoom and playhead",
        items=[
            TimelineItem(
                source_path="clip.mp4",
                kind=TimelineItemKind.VIDEO,
                start_seconds=0,
                duration_seconds=20,
            )
        ],
    )
    canvas = TimelineCanvas()
    canvas.set_timeline(timeline)
    original_scale = canvas._scale
    canvas.set_zoom(2.0)
    assert canvas._scale == original_scale * 2
    canvas.set_playhead_seconds(5.0)
    assert canvas.playhead_seconds == 5.0
    canvas.set_playhead_seconds(50.0)
    assert canvas.playhead_seconds == timeline.duration_seconds
    canvas.set_zoom(100.0)
    assert canvas.zoom == canvas.MAX_ZOOM
    canvas.close()


def test_graphical_timeline_click_requests_preview_seek(application) -> None:
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QSignalSpy, QTest

    from aesthetic_studio.gui.timeline_canvas import TimelineCanvas

    timeline = Timeline(
        name="Seek timeline",
        items=[
            TimelineItem(
                source_path="clip.mp4",
                kind=TimelineItemKind.VIDEO,
                start_seconds=0,
                duration_seconds=10,
            )
        ],
    )
    canvas = TimelineCanvas()
    canvas.set_timeline(timeline)
    canvas.show()
    application.processEvents()
    requested = QSignalSpy(canvas.timeline_seek_requested)
    target_seconds = 4.0
    x = canvas._time_x(target_seconds)
    QTest.mouseClick(
        canvas,
        Qt.MouseButton.LeftButton,
        pos=QPoint(x, canvas.TOP + 5),
    )
    assert requested.count() == 1
    assert requested.at(0)[0] == pytest.approx(target_seconds)
    canvas.close()


def test_timeline_panel_forwards_seek_and_controls_zoom(application) -> None:
    from PySide6.QtTest import QSignalSpy

    from aesthetic_studio.gui.timeline_panel import TimelineEditorPanel

    panel = TimelineEditorPanel()
    panel.set_timeline(
        Timeline(
            name="Panel navigation",
            items=[
                TimelineItem(
                    source_path="clip.mp4",
                    kind=TimelineItemKind.VIDEO,
                    start_seconds=0,
                    duration_seconds=30,
                )
            ],
        )
    )
    seek = QSignalSpy(panel.preview_seek_requested)
    panel._on_canvas_seek_requested(7.5)
    assert seek.count() == 1
    assert seek.at(0)[0] == pytest.approx(7.5)
    assert panel.timeline_canvas.playhead_seconds == pytest.approx(7.5)
    panel._change_zoom(1.25)
    assert panel.timeline_canvas.zoom > 1.0
    panel.resize(1100, 700)
    panel.show()
    application.processEvents()
    panel.fit_timeline()
    assert panel.timeline_canvas.zoom <= 1.0
    assert panel.timeline_canvas.width() <= panel.timeline_scroll.viewport().width()
    panel.close()



def test_selecting_table_clip_scrolls_it_into_timeline_view(application) -> None:
    from aesthetic_studio.gui.timeline_panel import TimelineEditorPanel

    panel = TimelineEditorPanel()
    panel.set_timeline(
        Timeline(
            name="Reveal selected clip",
            items=[
                TimelineItem(
                    source_path="opening.mp4",
                    kind=TimelineItemKind.VIDEO,
                    start_seconds=0,
                    duration_seconds=20,
                ),
                TimelineItem(
                    source_path="ending.png",
                    kind=TimelineItemKind.IMAGE,
                    start_seconds=20,
                    duration_seconds=3,
                ),
            ],
        )
    )
    panel.resize(800, 600)
    panel.show()
    application.processEvents()

    scrollbar = panel.timeline_scroll.horizontalScrollBar()
    assert scrollbar.value() == 0
    panel.table.selectRow(1)
    application.processEvents()

    geometry = panel.timeline_canvas.clip_geometry(panel.timeline.items[1].item_id)
    assert geometry is not None
    left, _top, width, _height = geometry
    viewport_width = panel.timeline_scroll.viewport().width()
    assert scrollbar.value() > 0
    assert left - scrollbar.value() >= 0
    assert left + width - scrollbar.value() <= viewport_width

    panel.close()


def test_canvas_clip_selection_scrolls_table_row_into_view(application) -> None:
    from aesthetic_studio.gui.timeline_panel import TimelineEditorPanel

    panel = TimelineEditorPanel()
    items = [
        TimelineItem(
            source_path=f"clip-{index}.png",
            kind=TimelineItemKind.IMAGE,
            start_seconds=index * 2,
            duration_seconds=2,
        )
        for index in range(30)
    ]
    panel.set_timeline(Timeline(name="Table selection visibility", items=items))
    panel.resize(900, 600)
    panel.show()
    application.processEvents()

    selected_id = items[-1].item_id
    panel._select_item(selected_id)
    application.processEvents()

    selected_rows = panel.table.selectionModel().selectedRows()
    assert len(selected_rows) == 1
    assert selected_rows[0].row() == len(items) - 1
    selected_cell = panel.table.item(len(items) - 1, 0)
    assert panel.table.visualItemRect(selected_cell).intersects(
        panel.table.viewport().rect()
    )

    panel.close()


def test_focusing_text_overlay_synchronizes_selection_and_reveals_minimally(
    application,
) -> None:
    from aesthetic_studio.gui.timeline_panel import TimelineEditorPanel
    from aesthetic_studio.project.models import TextOverlay

    first = TextOverlay(
        text="Opening line",
        start_seconds=1,
        duration_seconds=1,
    )
    last = TextOverlay(
        text="Closing line",
        start_seconds=20,
        duration_seconds=1,
    )
    panel = TimelineEditorPanel()
    panel.set_timeline(
        Timeline(
            name="Text overlay navigation",
            items=[
                TimelineItem(
                    source_path="long-background.png",
                    kind=TimelineItemKind.IMAGE,
                    start_seconds=0,
                    duration_seconds=21,
                )
            ],
            text_overlays=[first, last],
        )
    )
    panel.resize(900, 600)
    panel.show()
    application.processEvents()

    panel.table.selectRow(0)
    application.processEvents()
    assert panel.timeline_canvas.selected_item_id is not None

    scrollbar = panel.timeline_scroll.horizontalScrollBar()
    scroll_before_focus = scrollbar.value()
    assert panel.focus_text_overlay(first.overlay_id)
    application.processEvents()
    assert panel.timeline_canvas.selected_item_id is None
    assert panel.timeline_canvas.selected_text_overlay_id == first.overlay_id
    first_scroll = scrollbar.value()
    assert first_scroll < scroll_before_focus
    first_geometry = panel.timeline_canvas.text_overlay_geometry(first.overlay_id)
    assert first_geometry is not None
    assert first_geometry[0] - first_scroll >= 0
    assert first_geometry[0] + first_geometry[2] - first_scroll <= (
        panel.timeline_scroll.viewport().width()
    )

    assert panel.focus_text_overlay(last.overlay_id)
    application.processEvents()
    assert panel.timeline_canvas.selected_text_overlay_id == last.overlay_id
    assert scrollbar.value() > first_scroll

    panel.close()


def test_fit_selection_zoom_centers_selected_clip_in_viewport(application) -> None:
    from aesthetic_studio.gui.timeline_panel import TimelineEditorPanel

    items = [
        TimelineItem(
            source_path="opening.png",
            kind=TimelineItemKind.IMAGE,
            start_seconds=0,
            duration_seconds=50,
        ),
        TimelineItem(
            source_path="selected.png",
            kind=TimelineItemKind.IMAGE,
            start_seconds=50,
            duration_seconds=10,
        ),
        TimelineItem(
            source_path="ending.png",
            kind=TimelineItemKind.IMAGE,
            start_seconds=60,
            duration_seconds=40,
        ),
    ]
    panel = TimelineEditorPanel()
    panel.set_timeline(Timeline(name="Fit selected clip", items=items))
    panel.resize(900, 600)
    panel.show()
    application.processEvents()

    assert not panel.zoom_selection_button.isEnabled()
    panel.table.selectRow(1)
    application.processEvents()
    assert panel.zoom_selection_button.isEnabled()

    panel.zoom_selection_button.click()
    application.processEvents()

    geometry = panel.timeline_canvas.clip_geometry(items[1].item_id)
    assert geometry is not None
    left, _top, width, _height = geometry
    scroll = panel.timeline_scroll.horizontalScrollBar().value()
    viewport_width = panel.timeline_scroll.viewport().width()
    assert left - scroll >= 0
    assert left + width - scroll <= viewport_width
    assert panel.timeline_canvas.zoom > 0.1

    panel.close()


def test_timeline_shift_wheel_scrolls_horizontally(application) -> None:
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent

    from aesthetic_studio.gui.timeline_panel import TimelineEditorPanel

    panel = TimelineEditorPanel()
    panel.set_timeline(
        Timeline(
            name="Horizontal wheel navigation",
            items=[
                TimelineItem(
                    source_path="clip.mp4",
                    kind=TimelineItemKind.VIDEO,
                    start_seconds=0,
                    duration_seconds=30,
                )
            ],
        )
    )
    panel.resize(800, 600)
    panel.show()
    application.processEvents()

    scrollbar = panel.timeline_scroll.horizontalScrollBar()
    assert scrollbar.maximum() > 0
    scrollbar.setValue(300)

    event = QWheelEvent(
        QPointF(120, 40),
        QPointF(120, 40),
        QPoint(0, 0),
        QPoint(0, 120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.ShiftModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    panel.timeline_canvas.wheelEvent(event)

    assert event.isAccepted()
    assert scrollbar.value() == 240
    panel.close()



def test_render_panel_seeks_loaded_preview_and_emits_position(application) -> None:
    from PySide6.QtCore import QUrl
    from PySide6.QtTest import QSignalSpy

    from aesthetic_studio.gui.render_panel import RenderSettingsPanel

    class FakePlayer:
        def __init__(self) -> None:
            self.position = 0

        def duration(self) -> int:
            return 20000

        def source(self):
            return QUrl.fromLocalFile("preview.mp4")

        def setPosition(self, position: int) -> None:
            self.position = position

    panel = RenderSettingsPanel()
    fake_player = FakePlayer()
    panel.player = fake_player
    changed = QSignalSpy(panel.preview_position_changed)
    panel.seek_preview(6.25)
    assert fake_player.position == 6250
    assert changed.count() == 1
    assert changed.at(0)[0] == pytest.approx(6.25)
    panel.close()


def test_audio_sync_event_editor_adds_corrects_and_deletes_events(application) -> None:
    from aesthetic_studio.audio import (
        AudioAnalysis,
        SyncEvent,
        SyncEventSource,
        SyncEventType,
    )
    from aesthetic_studio.gui.audio_sync_panel import AudioSyncEventEditorPanel

    panel = AudioSyncEventEditorPanel()
    original = SyncEvent(
        time_seconds=1.25,
        event_type=SyncEventType.BEAT,
        strength=0.8,
    )
    panel.analysis = AudioAnalysis(
        source_path="song.wav",
        duration_seconds=10.0,
        events=[original],
        tempo_bpm=120.0,
    )
    panel._populate()
    panel.table.selectRow(0)
    panel.event_time.setValue(1.5)
    panel.apply_correction()
    corrected = panel.analysis.events[0]
    assert corrected.event_id == original.event_id
    assert corrected.source is SyncEventSource.DETECTED
    assert corrected.time_seconds == pytest.approx(1.5)

    panel.event_time.setValue(3.0)
    panel.event_type.setCurrentIndex(panel.event_type.findData(SyncEventType.ONSET))
    panel.add_manual_event()
    manual = next(
        event
        for event in panel.analysis.events
        if event.source is SyncEventSource.MANUAL
    )
    assert manual.time_seconds == pytest.approx(3.0)

    manual_row = next(
        row for row in range(panel.table.rowCount())
        if panel.table.item(row, 0).data(256) == manual.event_id
    )
    panel.table.selectRow(manual_row)
    panel.delete_selected()
    assert all(event.event_id != manual.event_id for event in panel.analysis.events)
    panel.close()


def test_audio_sync_event_editor_saves_and_loads_analysis_document(
    application, tmp_path: Path
) -> None:
    from aesthetic_studio.audio import AudioAnalysis, SyncEvent, SyncEventType
    from aesthetic_studio.gui.audio_sync_panel import AudioSyncEventEditorPanel

    source = tmp_path / "song.wav"
    analysis_path = tmp_path / "song.analysis.json"
    analysis = AudioAnalysis(
        source_path=str(source),
        duration_seconds=12.0,
        events=[SyncEvent(time_seconds=2.0, event_type=SyncEventType.BEAT)],
    )
    analysis.save(analysis_path)

    panel = AudioSyncEventEditorPanel()
    panel.analysis = AudioAnalysis.load(analysis_path)
    panel.analysis_path = analysis_path
    panel._populate()
    assert panel.table.rowCount() == 1
    assert panel.analysis.source_path == str(source)
    panel.close()


def test_generation_panel_accepts_corrected_analysis_for_matching_track(
    application, tmp_path: Path, monkeypatch
) -> None:
    from aesthetic_studio.audio import AudioAnalysis, SyncEvent, SyncEventType

    music_path = tmp_path / "song.wav"
    analysis_path = tmp_path / "song.analysis.json"
    AudioAnalysis(
        source_path=str(music_path),
        duration_seconds=10.0,
        events=[SyncEvent(time_seconds=1.5, event_type=SyncEventType.BEAT)],
    ).save(analysis_path)
    panel = GenerationSettingsPanel(tmp_path / "missing-library.json")
    panel.music_path.setText(str(music_path))
    panel.analysis_path.setText(str(analysis_path))
    panel.sync_to_audio.setChecked(True)
    panel.duration.setValue(8.0)
    monkeypatch.setattr(
        "aesthetic_studio.gui.generation_panel.load_music_asset",
        lambda path: type("Asset", (), {"duration_seconds": 10.0, "path": str(music_path)})(),
    )
    monkeypatch.setattr(
        "aesthetic_studio.gui.generation_panel.create_soundtrack_track",
        lambda *args, **kwargs: None,
    )
    called = {}
    monkeypatch.setattr(
        panel,
        "_complete_generation",
        lambda *args: called.setdefault("args", args),
    )
    panel.generate()
    assert called["args"][2].events[0].time_seconds == pytest.approx(1.5)
    panel.close()



def test_render_panel_restores_and_persists_audio_reactive_project_settings(application) -> None:
    from aesthetic_studio.gui.render_panel import RenderSettingsPanel

    timeline = Timeline(
        name="Reactive project",
        audio_reactive_motion=True,
        audio_reactive_color=True,
        audio_reactive_strength=1.35,
        audio_reactive_sensitivity=1.5,
        audio_reactive_sync_mode="combined",
        audio_reactive_brightness=0.12,
        audio_reactive_saturation=0.45,
    )
    timeline.audio_tracks = [
        AudioTrack(source_path="track.mp3", start_seconds=0, duration_seconds=4)
    ]
    panel = RenderSettingsPanel()
    changes = []
    panel.project_settings_changed.connect(changes.append)
    panel.set_project(timeline, None)

    assert panel.audio_reactive.isChecked()
    assert panel.color_reactive.isChecked()
    assert panel.motion_strength.value() == 135
    assert panel.motion_sensitivity.value() == 1.5
    assert panel.motion_sync_mode.currentData() == "combined"
    assert panel.color_brightness.value() == 12
    assert panel.color_saturation.value() == 45
    assert changes == []

    panel.motion_sync_mode.setCurrentIndex(2)
    assert timeline.audio_reactive_sync_mode == "events"
    assert changes == [timeline]
    panel.audio_reactive.setChecked(False)
    assert timeline.audio_reactive_motion is False
    assert len(changes) == 2


def test_generation_profile_controls_round_trip_audio_reactive_options(
    application, tmp_path
) -> None:
    from aesthetic_studio.gui.generation_panel import GenerationSettingsPanel

    panel = GenerationSettingsPanel(tmp_path / "library.json")
    panel.audio_reactive_motion.setChecked(True)
    panel.audio_reactive_color.setChecked(True)
    panel.audio_reactive_strength.setValue(1.4)
    panel.audio_reactive_sensitivity.setValue(1.5)
    panel.audio_reactive_sync_mode.setCurrentIndex(1)
    panel.audio_reactive_brightness.setValue(0.12)
    panel.audio_reactive_saturation.setValue(0.45)

    profile = panel._current_profile("Reactive style")
    assert profile.settings.audio_reactive_motion is True
    assert profile.settings.audio_reactive_color is True
    assert profile.settings.audio_reactive_strength == pytest.approx(1.4)
    assert profile.settings.audio_reactive_sensitivity == pytest.approx(1.5)
    assert profile.settings.audio_reactive_sync_mode == "combined"
    assert profile.settings.audio_reactive_brightness == pytest.approx(0.12)
    assert profile.settings.audio_reactive_saturation == pytest.approx(0.45)

    panel.save_profile("Reactive style")
    panel.audio_reactive_motion.setChecked(False)
    panel.apply_selected_profile()
    assert panel.audio_reactive_motion.isChecked()



def test_generation_panel_exposes_mutually_exclusive_audio_cut_modes(
    application, tmp_path: Path
) -> None:
    panel = GenerationSettingsPanel(tmp_path / "library.json")
    assert not panel.beat_aware_durations.isChecked()
    assert panel.beat_aware_durations.isEnabled()
    panel.beat_aware_durations.setChecked(True)
    assert panel.beat_aware_durations.isChecked()
    assert not panel.sync_to_audio.isChecked()
    assert panel.sync_event_mode.isEnabled()
    panel.sync_to_audio.setChecked(True)
    assert panel.sync_to_audio.isChecked()
    assert not panel.beat_aware_durations.isChecked()
    panel.close()



def test_launcher_panels_expose_vertical_scroll_areas(application) -> None:
    from PySide6.QtWidgets import QScrollArea

    window = MainWindow()
    for panel in (
        window.generation_panel,
        window.audio_sync_panel,
        window.timeline_panel,
        window.text_panel,
        window.lyrics_panel,
        window.render_panel,
    ):
        assert panel.findChild(QScrollArea) is not None
    window.close()


def test_render_launcher_exposes_seeded_variant_controls(application) -> None:
    window = MainWindow()
    panel = window.render_panel
    assert panel.variant_count.minimum() == 1
    assert panel.variant_count.maximum() == 100
    assert "random seed" in panel.variant_seed_note.text().lower()
    window.close()


def test_bulk_variant_seeds_are_random_unique_signed_32_bit_values() -> None:
    from aesthetic_studio.gui.render_panel import _random_variant_seeds

    seeds = _random_variant_seeds(100)

    assert len(seeds) == 100
    assert len(set(seeds)) == 100
    assert all(-(2**31) <= seed < 2**31 for seed in seeds)
    assert len(_random_variant_seeds(1)) == 1
    with pytest.raises(ValueError, match="positive integer"):
        _random_variant_seeds(0)


def test_render_output_filename_is_separate_from_directory_and_mp4_extension(
    application, tmp_path: Path
) -> None:
    from aesthetic_studio.gui.render_panel import (
        RenderSettingsPanel,
        _mp4_output_path,
    )

    panel = RenderSettingsPanel()
    panel.set_project(Timeline(name="Night Drive"), None)

    assert panel.output_directory.text() == ".local/renders"
    assert panel.output_name.text() == "Night-Drive"
    panel.output_name.setText("summer-evening")
    assert _mp4_output_path(tmp_path, panel.output_name.text()) == (
        tmp_path / "summer-evening.mp4"
    )
    assert _mp4_output_path(tmp_path, "summer-evening.mp4") == (
        tmp_path / "summer-evening.mp4"
    )
    with pytest.raises(ValueError, match="valid output filename"):
        _mp4_output_path(tmp_path, ".mp4")
    panel.close()


def test_render_output_auto_numbering_preserves_existing_files(tmp_path: Path) -> None:
    from aesthetic_studio.gui.render_panel import _next_available_output_path

    original = tmp_path / "final.mp4"
    original.write_bytes(b"original")
    assert _next_available_output_path(original) == tmp_path / "final (1).mp4"

    first_copy = tmp_path / "final (1).mp4"
    first_copy.write_bytes(b"first copy")
    assert _next_available_output_path(original) == tmp_path / "final (2).mp4"
    assert original.read_bytes() == b"original"
    assert first_copy.read_bytes() == b"first copy"


def test_render_thread_auto_numbers_existing_output_without_overwriting(
    application, tmp_path: Path, monkeypatch
) -> None:
    from aesthetic_studio.gui.render_panel import RenderThread
    from aesthetic_studio.rendering import FFmpegRenderResult

    original = tmp_path / "final-001-seed-42.mp4"
    original.write_bytes(b"keep")
    rendered_paths = []

    def fake_render(timeline, output_path, **kwargs):
        destination = Path(output_path)
        rendered_paths.append(destination)
        destination.write_bytes(b"new render")
        return FFmpegRenderResult(
            output_path=str(destination),
            duration_seconds=2,
            file_size_bytes=10,
            width=640,
            height=360,
            has_audio=False,
            command=("ffmpeg",),
        )

    monkeypatch.setattr("aesthetic_studio.gui.render_panel.render_timeline", fake_render)
    thread = RenderThread(
        Timeline(name="Test"),
        str(tmp_path / "final.mp4"),
        overwrite=False,
        auto_rename=True,
        variant_seeds=(42,),
        timeout_seconds=None,
    )
    thread.run()

    assert rendered_paths == [tmp_path / "final-001 (1)-seed-42.mp4"]
    assert original.read_bytes() == b"keep"
    assert rendered_paths[0].read_bytes() == b"new render"
    assert len(thread.results) == 1



def test_fresh_library_generates_video_cover_in_background(application, tmp_path):
    import shutil
    import subprocess

    from PySide6.QtTest import QTest

    executable = shutil.which("ffmpeg")
    if executable is None:
        pytest.skip("FFmpeg unavailable")
    video = tmp_path / "fresh.mp4"
    subprocess.run(
        [executable, "-v", "error", "-f", "lavfi", "-i", "color=c=red:s=64x64:d=1",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", str(video)],
        check=True, capture_output=True,
    )
    library_path = tmp_path / "fresh.json"
    library = MediaLibrary()
    library.add_assets([_asset("fresh", video, MediaKind.VIDEO, duration=1)])
    library.save(library_path)
    browser = MediaLibraryBrowser(library_path, tmp_path / "covers")
    try:
        for _ in range(250):
            application.processEvents()
            if not browser.asset_list.item(0).icon().isNull():
                break
            QTest.qWait(20)
        assert not browser.asset_list.item(0).icon().isNull()
        assert (tmp_path / "covers" / "fresh_320x320.jpg").is_file()
    finally:
        browser.close()
