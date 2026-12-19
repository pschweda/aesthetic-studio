"""Desktop controls for generating a mixed-media timeline."""

from __future__ import annotations

import secrets
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal, Slot
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from aesthetic_studio.audio import (
    AudioAnalysis,
    AudioAnalysisDependencyError,
    AudioAnalysisFileError,
    AudioDetectionError,
    MusicIntegrationError,
    SyncEventType,
    analyze_audio_file,
    create_soundtrack_track,
    load_music_asset,
)
from aesthetic_studio.generation import (
    GenerationProfile,
    GenerationProfileError,
    GenerationProfileStore,
    SequenceGenerationError,
    SequenceSettings,
    generate_sequence,
)
from aesthetic_studio.generation.source_filter import filter_source_assets
from aesthetic_studio.media.library import MediaLibrary, MediaLibraryError
from aesthetic_studio.media.models import MediaAsset
from aesthetic_studio.project.models import TimelineFileError, TimelineValidationError
from aesthetic_studio.text import LyricDocument, LyricImportError, import_lyrics

DEFAULT_MUSIC_DIRECTORY = Path(r"E:\Aesthetic\music")


class AudioAnalysisThread(QThread):
    """Analyze one soundtrack without blocking the GUI event loop."""

    analysis_succeeded = Signal(object)
    analysis_failed = Signal(str)

    def __init__(self, music_path: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.music_path = music_path

    def run(self) -> None:
        try:
            analysis = analyze_audio_file(self.music_path)
        except Exception as exc:
            self.analysis_failed.emit(str(exc))
        else:
            self.analysis_succeeded.emit(analysis)


class GenerationSettingsPanel(QWidget):
    """Collect generation options and create a saved timeline project."""

    timeline_generated = Signal(object, str)
    soundtrack_changed = Signal(str)

    def __init__(
        self,
        library_path: str | Path = ".local/media-library.json",
        parent: QWidget | None = None,
        profile_path: str | Path | None = None,
    ) -> None:
        super().__init__(parent)
        self.library_path = Path(library_path)
        self.profile_path = (
            Path(profile_path) if profile_path is not None
            else self.library_path.parent / "generation-profiles.json"
        )
        self._profile_load_error: str | None = None
        try:
            self._profile_store = GenerationProfileStore.load(self.profile_path)
        except GenerationProfileError as exc:
            self._profile_store = GenerationProfileStore(self.profile_path)
            self._profile_load_error = str(exc)
        self._analysis_thread: AudioAnalysisThread | None = None
        self._build_layout()
        self._refresh_source_filters()
        self.music_path.textChanged.connect(self.soundtrack_changed)
        self._refresh_profiles()
        if self._profile_store.default_profile_id is not None:
            self.apply_selected_profile()
        if self._profile_load_error:
            self._report_profile_error(self._profile_load_error)

    def _build_layout(self) -> None:
        root = QVBoxLayout(self)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        content = QWidget()
        self._settings_content = content
        content_layout = QVBoxLayout(content)
        group = QGroupBox("Generate a sequence", content)
        form = QFormLayout(group)

        profile_row = QHBoxLayout()
        self.profile_combo = QComboBox(self)
        self.profile_combo.setObjectName("generationProfile")
        profile_row.addWidget(self.profile_combo, 1)
        self.save_profile_button = QPushButton("Save current…", self)
        self.save_profile_button.setEnabled(self._profile_load_error is None)
        self.save_profile_button.clicked.connect(self._prompt_save_profile)
        profile_row.addWidget(self.save_profile_button)
        self.apply_profile_button = QPushButton("Apply", self)
        self.apply_profile_button.clicked.connect(self.apply_selected_profile)
        profile_row.addWidget(self.apply_profile_button)
        self.delete_profile_button = QPushButton("Delete", self)
        self.delete_profile_button.clicked.connect(self._confirm_delete_profile)
        profile_row.addWidget(self.delete_profile_button)
        form.addRow("Generation profile", profile_row)
        self.profile_default_checkbox = QCheckBox(
            "Load this profile automatically on startup", self
        )
        self.profile_default_checkbox.setObjectName("generationProfileDefault")
        self.profile_default_checkbox.toggled.connect(self._set_default_profile)
        self.profile_combo.currentIndexChanged.connect(
            self._sync_profile_default_checkbox
        )
        form.addRow("", self.profile_default_checkbox)

        # Music is owned by the Music workspace; retain the internal path for generation.
        self.music_confirmation_required = False
        self.music_path = QLineEdit(self)
        self.music_path.hide()

        self.duration = self._double_spin(0, 0, 86400, 1)
        self.duration.setSpecialValueText("Full song (default)")
        self.duration.setToolTip(
            "Leave at zero to use the complete selected soundtrack. Enter a value only "
            "when you want a shorter timeline."
        )
        form.addRow("Target length (s)", self.duration)

        self.source_collection = QComboBox(self)
        self.source_collection.setObjectName("generationSourceCollection")
        self.source_collection.addItem("All collections", "all")
        form.addRow("Primary collection", self.source_collection)
        self.source_collections = QListWidget(self)
        self.source_collections.setObjectName("generationSourceCollections")
        self.source_collections.setMinimumHeight(65)
        self.source_collections.setMaximumHeight(105)
        form.addRow("Additional collections", self.source_collections)
        self.source_collection_mode = QComboBox(self)
        self.source_collection_mode.setObjectName("generationSourceCollectionMode")
        self.source_collection_mode.addItem("Match any selected collection", "any")
        self.source_collection_mode.addItem("Match all selected collections", "all")
        form.addRow("Collection matching", self.source_collection_mode)

        self.source_tags = QListWidget(self)
        self.source_tags.setObjectName("generationSourceTags")
        self.source_tags.setMinimumHeight(90)
        self.source_tags.setMaximumHeight(130)
        form.addRow("Source tags", self.source_tags)
        self.source_tag_mode = QComboBox(self)
        self.source_tag_mode.setObjectName("generationSourceTagMode")
        self.source_tag_mode.addItem("Match all selected tags (AND)", "all")
        self.source_tag_mode.addItem("Match any selected tag (OR)", "any")
        form.addRow("Tag matching", self.source_tag_mode)

        self.sync_to_audio = QCheckBox("Align visual cuts to selected audio events", self)
        self.beat_aware_durations = QCheckBox(
            "Choose variable clip durations near beats within the min/max ranges", self
        )
        self.beat_aware_durations.setObjectName("beatAwareDurations")
        self.beat_aware_durations.toggled.connect(self._set_sync_controls_enabled)
        self.sync_to_audio.toggled.connect(
            lambda checked: self.beat_aware_durations.setChecked(False) if checked else None
        )
        self.beat_aware_durations.toggled.connect(
            lambda checked: self.sync_to_audio.setChecked(False) if checked else None
        )
        form.addRow("Beat-aware durations", self.beat_aware_durations)
        self.sync_to_audio.setObjectName("syncToAudio")
        self.sync_to_audio.toggled.connect(self._set_sync_controls_enabled)
        form.addRow("Audio synchronization", self.sync_to_audio)

        self.sync_event_mode = QComboBox(self)
        self.sync_event_mode.setObjectName("syncEventMode")
        self.sync_event_mode.addItems(
            [
                "Beats and onsets (default)",
                "Downbeats",
                "Lyric phrases",
                "Lyric words",
                "Beats + lyric phrases",
                "Beats + lyric words",
                "All event types",
            ]
        )
        form.addRow("Sync event types", self.sync_event_mode)

        lyric_row = QHBoxLayout()
        self.lyric_path = QLineEdit(self)
        self.lyric_path.setPlaceholderText("Optional .lrc or .txt lyrics")
        lyric_row.addWidget(self.lyric_path, 1)
        browse_lyrics = QPushButton("Browse…", self)
        browse_lyrics.clicked.connect(self._choose_lyrics)
        lyric_row.addWidget(browse_lyrics)
        form.addRow("Lyrics for synchronization", lyric_row)

        analysis_row = QHBoxLayout()
        self.analysis_path = QLineEdit(self)
        self.analysis_path.setPlaceholderText("Optional corrected audio-analysis JSON")
        analysis_row.addWidget(self.analysis_path, 1)
        browse_analysis = QPushButton("Browse…", self)
        browse_analysis.clicked.connect(self._choose_analysis_document)
        analysis_row.addWidget(browse_analysis)
        form.addRow("Corrected sync analysis", analysis_row)

        self.sync_interval = self._double_spin(1.5, 0.1, 60, 0.1)
        self.sync_tolerance = self._double_spin(0.15, 0, 2, 0.05)
        self.sync_min_gap = self._double_spin(0.25, 0.05, 10, 0.05)
        form.addRow("Sync interval (s)", self.sync_interval)
        form.addRow("Sync tolerance (s)", self.sync_tolerance)
        form.addRow("Sync minimum gap (s)", self.sync_min_gap)
        self._set_sync_controls_enabled(False)

        self.output_layout = QComboBox(self)
        self.output_layout.setObjectName("generationOutputLayout")
        for label, width, height in (
            ("Landscape 16:9 (1920 × 1080)", 1920, 1080),
            ("Portrait 9:16 (1080 × 1920)", 1080, 1920),
            ("Square 1:1 (1080 × 1080)", 1080, 1080),
            ("Classic 4:3 (1440 × 1080)", 1440, 1080),
            ("Classic portrait 3:4 (1080 × 1440)", 1080, 1440),
            ("Custom", 0, 0),
        ):
            self.output_layout.addItem(label, (width, height))
        form.addRow("Video layout", self.output_layout)
        self.output_width = self._integer_spin(1920, 16, 7680)
        self.output_width.setObjectName("generationOutputWidth")
        self.output_height = self._integer_spin(1080, 16, 7680)
        self.output_height.setObjectName("generationOutputHeight")
        resolution_row = QHBoxLayout()
        resolution_row.addWidget(QLabel("Width", self))
        resolution_row.addWidget(self.output_width)
        resolution_row.addWidget(QLabel("Height", self))
        resolution_row.addWidget(self.output_height)
        form.addRow("Custom resolution (px)", resolution_row)
        self.output_layout.currentIndexChanged.connect(self._apply_output_layout_preset)
        self.output_width.valueChanged.connect(self._sync_output_layout_preset)
        self.output_height.valueChanged.connect(self._sync_output_layout_preset)

        self.video_ratio = self._double_spin(50, 0, 100, 5, 0)
        self.video_ratio.setSuffix("%")
        form.addRow("Video share", self.video_ratio)

        self.category_mix = QLineEdit(self)
        self.category_mix.setObjectName("generationCategoryMix")
        self.category_mix.setPlaceholderText("Optional: Nature=50, Abstract=30, Anime=20")
        self.category_mix.setToolTip(
            "Optional target category mix by item count. Leave empty for unrestricted selection."
        )
        form.addRow("Category mix (%)", self.category_mix)

        self.visual_coherence = self._double_spin(0, 0, 1, 0.05, 2)
        self.visual_coherence.setToolTip(
            "Prefer assets with similar brightness and color distribution to the previous clip. "
            "Requires current visual descriptors; 0 disables the feature."
        )
        form.addRow("Visual coherence", self.visual_coherence)

        self.video_min = self._double_spin(0.5, 0.01, 120, 0.1)
        self.video_max = self._double_spin(2, 0.01, 120, 0.1)
        form.addRow("Video segment min (s)", self.video_min)
        form.addRow("Video segment max (s)", self.video_max)

        self.image_min = self._double_spin(2, 0.01, 600, 0.25)
        self.image_max = self._double_spin(5, 0.01, 600, 0.25)
        form.addRow("Image duration min (s)", self.image_min)
        form.addRow("Image duration max (s)", self.image_max)

        self.motion = QComboBox(self)
        self.motion.addItems(
            [
                "static", "random", "zoom-in", "zoom-out",
                "pan-left", "pan-right", "pan-up", "pan-down",
            ]
        )
        form.addRow("Image motion", self.motion)

        self.fit_mode = QComboBox(self)
        self.fit_mode.addItems(["cover", "contain", "stretch"])
        form.addRow("Image/video fit", self.fit_mode)

        self.seed = self._integer_spin(0, -2147483648, 2147483647)
        self.fixed_seed_checkbox = QCheckBox("Keep seed fixed (reproducible)", self)
        self.fixed_seed_checkbox.setObjectName("generationFixedSeed")
        self.fixed_seed_checkbox.toggled.connect(self.seed.setEnabled)
        self.seed.setEnabled(False)
        seed_row = QHBoxLayout()
        seed_row.addWidget(self.seed)
        seed_row.addWidget(self.fixed_seed_checkbox)
        form.addRow("Random seed", seed_row)

        self.no_repeat = self._integer_spin(1, 0, 1000)
        form.addRow("No-repeat window", self.no_repeat)

        self.max_reuses = self._integer_spin(0, 0, 100000)
        self.max_reuses.setSpecialValueText("Unlimited")
        form.addRow("Max uses per asset", self.max_reuses)

        self.audio_volume = self._double_spin(1, 0, 1, 0.05, 2)
        form.addRow("Music volume", self.audio_volume)

        self.audio_fade_in = self._double_spin(0, 0, 600, 0.25)
        self.audio_fade_out = self._double_spin(0, 0, 600, 0.25)
        form.addRow("Music fade-in (s)", self.audio_fade_in)
        form.addRow("Music fade-out (s)", self.audio_fade_out)

        self.visual_fade_in = self._double_spin(0, 0, 60, 0.1)
        self.visual_fade_out = self._double_spin(0, 0, 60, 0.1)
        self.transition_duration = self._double_spin(0, 0, 2, 0.1)
        form.addRow("Visual fade-in (s)", self.visual_fade_in)
        form.addRow("Visual fade-out (s)", self.visual_fade_out)
        form.addRow("Crossfade duration (s)", self.transition_duration)

        self.color_brightness = self._double_spin(0, -1, 1, 0.05)
        self.color_contrast = self._double_spin(1, 0, 2, 0.05)
        self.color_saturation = self._double_spin(1, 0, 3, 0.05)
        self.color_gamma = self._double_spin(1, 0.1, 10, 0.05)
        self.blur_sigma = self._double_spin(0, 0, 10, 0.1)
        self.grain_strength = self._double_spin(0, 0, 100, 1)
        form.addRow("Color brightness", self.color_brightness)
        form.addRow("Color contrast", self.color_contrast)
        form.addRow("Color saturation", self.color_saturation)
        form.addRow("Color gamma", self.color_gamma)
        form.addRow("Gaussian blur (sigma)", self.blur_sigma)
        form.addRow("Film grain strength", self.grain_strength)

        self.audio_reactive_motion = QCheckBox("Enable soundtrack-driven image motion", self)
        self.audio_reactive_color = QCheckBox("Enable soundtrack-driven color effects", self)
        form.addRow("Audio-reactive motion", self.audio_reactive_motion)
        form.addRow("Audio-reactive color", self.audio_reactive_color)
        self.audio_reactive_strength = self._double_spin(1.0, 0, 2, 0.05, 2)
        self.audio_reactive_sensitivity = self._double_spin(1.0, 0.25, 3, 0.25, 2)
        self.audio_reactive_sync_mode = QComboBox(self)
        self.audio_reactive_sync_mode.addItem("Energy only", "energy")
        self.audio_reactive_sync_mode.addItem("Energy + beats and transients", "combined")
        self.audio_reactive_sync_mode.addItem("Beats and transients only", "events")
        self.audio_reactive_brightness = self._double_spin(0.08, 0, 0.2, 0.01, 2)
        self.audio_reactive_saturation = self._double_spin(0.20, 0, 1, 0.05, 2)
        form.addRow("Audio response strength", self.audio_reactive_strength)
        form.addRow("Audio response sensitivity", self.audio_reactive_sensitivity)
        form.addRow("Audio response source", self.audio_reactive_sync_mode)
        form.addRow("Reactive brightness", self.audio_reactive_brightness)
        form.addRow("Reactive saturation", self.audio_reactive_saturation)

        self.project_name = QLineEdit("Generated sequence", self)
        form.addRow("Project name", self.project_name)

        self.output_path = QLineEdit(
            ".local/projects/generated-sequence.json", self
        )
        output_row = QHBoxLayout()
        output_row.addWidget(self.output_path, 1)
        browse_output = QPushButton("Choose…", self)
        browse_output.clicked.connect(self._choose_output)
        output_row.addWidget(browse_output)
        form.addRow("Save timeline to", output_row)

        content_layout.addWidget(group)
        content_layout.addStretch(1)
        scroll.setWidget(content)
        root.addWidget(scroll, 1)

        self.generate_button = QPushButton("Generate timeline", self)
        self.generate_button.clicked.connect(self.generate)
        root.addWidget(self.generate_button)
        self.status_label = QLabel(
            "Generation creates a timeline project; video rendering is a separate step.",
            self,
        )
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)

    def _refresh_profiles(self, selected_id: str | None = None) -> None:
        """Refresh the profile selector while retaining its current selection."""
        if selected_id is None:
            selected_id = (
                self.profile_combo.currentData()
                or self._profile_store.default_profile_id
            )
        self.profile_combo.blockSignals(True)
        self.profile_combo.clear()
        self.profile_combo.addItem("No profile selected", None)
        for profile in sorted(
            self._profile_store.profiles.values(), key=lambda item: item.name.casefold()
        ):
            self.profile_combo.addItem(profile.name, profile.profile_id)
        index = self.profile_combo.findData(selected_id)
        self.profile_combo.setCurrentIndex(index if index >= 0 else 0)
        self.profile_combo.blockSignals(False)
        has_profiles = self.profile_combo.count() > 1
        self.apply_profile_button.setEnabled(has_profiles)
        self.delete_profile_button.setEnabled(has_profiles)
        self._sync_profile_default_checkbox()

    def _sync_profile_default_checkbox(self, *_args: object) -> None:
        """Reflect whether the currently selected profile is the startup default."""
        selected_id = self.profile_combo.currentData()
        self.profile_default_checkbox.blockSignals(True)
        self.profile_default_checkbox.setChecked(
            selected_id is not None and selected_id == self._profile_store.default_profile_id
        )
        self.profile_default_checkbox.setEnabled(selected_id is not None)
        self.profile_default_checkbox.blockSignals(False)

    def _set_default_profile(self, checked: bool) -> None:
        """Persist the selected profile as the optional startup default."""
        selected_id = self.profile_combo.currentData()
        if checked and selected_id is None:
            self._sync_profile_default_checkbox()
            return
        previous = self._profile_store.default_profile_id
        try:
            self._profile_store.set_default(selected_id if checked else None)
            self._profile_store.save()
        except GenerationProfileError as exc:
            self._profile_store.default_profile_id = previous
            self._sync_profile_default_checkbox()
            self._report_profile_error(str(exc))
            return
        if checked:
            profile = self._profile_store.profiles[selected_id]
            self.status_label.setText(
                f"'{profile.name}' will load automatically when Aesthetic Studio starts."
            )
        else:
            self.status_label.setText("Automatic generation-profile loading disabled.")

    def set_music_confirmation_required(self, pending: bool) -> None:
        self.music_confirmation_required = pending

    def set_analysis_path(self, path: str) -> None:
        """Use an analysis document saved from the Audio Sync workspace."""
        self.analysis_path.setText(path)

    def _selected_category_weights(self) -> tuple[tuple[str, float], ...]:
        """Parse category target percentages from the editable mix field."""
        raw = self.category_mix.text().strip()
        if not raw:
            return ()
        values: list[tuple[str, float]] = []
        for entry in raw.split(","):
            if "=" not in entry:
                raise SequenceGenerationError(
                    "Category mix entries must use CATEGORY=WEIGHT, separated by commas."
                )
            category, weight_text = entry.rsplit("=", 1)
            try:
                weight = float(weight_text.strip())
            except ValueError as exc:
                raise SequenceGenerationError(
                    f"Invalid category mix weight in '{entry}'."
                ) from exc
            values.append((category.strip(), weight))
        return tuple(values)

    def _apply_output_layout_preset(self, index: int) -> None:
        """Apply a standard output size, leaving dimensions editable for custom layouts."""
        dimensions = self.output_layout.itemData(index)
        if not dimensions or not all(dimensions):
            return
        self.output_width.blockSignals(True)
        self.output_height.blockSignals(True)
        self.output_width.setValue(dimensions[0])
        self.output_height.setValue(dimensions[1])
        self.output_width.blockSignals(False)
        self.output_height.blockSignals(False)

    def _sync_output_layout_preset(self, _value: int) -> None:
        """Select Custom whenever dimensions no longer match a named preset."""
        dimensions = (self.output_width.value(), self.output_height.value())
        matching = self.output_layout.findData(dimensions)
        custom = self.output_layout.findText("Custom")
        target = matching if matching >= 0 else custom
        if target >= 0 and self.output_layout.currentIndex() != target:
            self.output_layout.blockSignals(True)
            self.output_layout.setCurrentIndex(target)
            self.output_layout.blockSignals(False)

    def _current_profile(self, name: str) -> GenerationProfile:
        """Build a reusable profile from the current generation controls."""
        settings = SequenceSettings(
            video_min_seconds=self.video_min.value(),
            video_max_seconds=self.video_max.value(),
            image_min_seconds=self.image_min.value(),
            image_max_seconds=self.image_max.value(),
            video_ratio=self.video_ratio.value() / 100,
            visual_coherence_weight=self.visual_coherence.value(),
            category_weights=self._selected_category_weights(),
            no_repeat_window=self.no_repeat.value(),
            max_asset_reuses=self.max_reuses.value() or None,
            seed=self.seed.value(),
            width=self.output_width.value(),
            height=self.output_height.value(),
            fit_mode=self.fit_mode.currentText(),
            image_motion=self.motion.currentText(),
            transition_duration_seconds=self.transition_duration.value(),
            color_brightness=self.color_brightness.value(),
            color_contrast=self.color_contrast.value(),
            color_saturation=self.color_saturation.value(),
            color_gamma=self.color_gamma.value(),
            blur_sigma=self.blur_sigma.value(),
            grain_strength=self.grain_strength.value(),
            audio_reactive_motion=self.audio_reactive_motion.isChecked(),
            audio_reactive_color=self.audio_reactive_color.isChecked(),
            audio_reactive_strength=self.audio_reactive_strength.value(),
            audio_reactive_sensitivity=self.audio_reactive_sensitivity.value(),
            audio_reactive_sync_mode=self.audio_reactive_sync_mode.currentData(),
            audio_reactive_brightness=self.audio_reactive_brightness.value(),
            audio_reactive_saturation=self.audio_reactive_saturation.value(),
            sync_interval_seconds=self.sync_interval.value(),
            sync_tolerance_seconds=self.sync_tolerance.value(),
            sync_min_gap_seconds=self.sync_min_gap.value(),
            beat_aware_durations=self.beat_aware_durations.isChecked(),
            sync_event_types=self._selected_sync_event_types(),
            project_name=self.project_name.text().strip() or "Generated sequence",
        )
        return GenerationProfile(
            name=name,
            settings=settings,
            source_collection_id=self.source_collection.currentData() or "all",
            source_collection_ids=self._selected_additional_collections(),
            source_collection_mode=self.source_collection_mode.currentData() or "any",
            source_tag="all",
            source_tags=self._selected_source_tags(),
            source_tag_mode=self.source_tag_mode.currentData() or "all",
            sync_to_audio=self.sync_to_audio.isChecked(),
            audio_volume=self.audio_volume.value(),
            audio_fade_in_seconds=self.audio_fade_in.value(),
            audio_fade_out_seconds=self.audio_fade_out.value(),
            visual_fade_in_seconds=self.visual_fade_in.value(),
            visual_fade_out_seconds=self.visual_fade_out.value(),
            fixed_seed=self.fixed_seed_checkbox.isChecked(),
        )

    def save_profile(self, name: str) -> bool:
        """Persist the current generation controls as a named profile."""
        if self._profile_load_error is not None:
            self._report_profile_error(
                "The existing profile file could not be loaded. "
                "Resolve that file before saving profiles."
            )
            return False
        profile: GenerationProfile | None = None
        try:
            profile = self._current_profile(name)
            self._profile_store.add(profile)
            self._profile_store.save()
        except (GenerationProfileError, SequenceGenerationError, OSError, ValueError) as exc:
            if profile is not None:
                self._profile_store.delete(profile.profile_id)
            self._report_profile_error(str(exc))
            return False
        self._refresh_profiles(profile.profile_id)
        self.status_label.setText(f"Saved generation profile '{profile.name}'.")
        return True

    def _prompt_save_profile(self) -> None:
        name, accepted = QInputDialog.getText(
            self, "Save generation profile", "Profile name:"
        )
        if accepted:
            self.save_profile(name)

    def apply_selected_profile(self) -> bool:
        """Apply the selected profile without changing soundtrack or output paths."""
        profile_id = self.profile_combo.currentData()
        profile = self._profile_store.profiles.get(profile_id)
        if profile is None:
            self.status_label.setText("Select a generation profile to apply.")
            return False
        settings = profile.settings
        controls = (
            (self.video_min, settings.video_min_seconds),
            (self.video_max, settings.video_max_seconds),
            (self.image_min, settings.image_min_seconds),
            (self.image_max, settings.image_max_seconds),
            (self.video_ratio, settings.video_ratio * 100),
            (self.visual_coherence, settings.visual_coherence_weight),
            (self.no_repeat, settings.no_repeat_window),
            (self.max_reuses, settings.max_asset_reuses or 0),
            (self.seed, settings.seed),
            (self.output_width, settings.width),
            (self.output_height, settings.height),
            (self.sync_interval, settings.sync_interval_seconds),
            (self.sync_tolerance, settings.sync_tolerance_seconds),
            (self.sync_min_gap, settings.sync_min_gap_seconds),
            (self.audio_volume, profile.audio_volume),
            (self.audio_fade_in, profile.audio_fade_in_seconds),
            (self.audio_fade_out, profile.audio_fade_out_seconds),
            (self.visual_fade_in, profile.visual_fade_in_seconds),
            (self.visual_fade_out, profile.visual_fade_out_seconds),
            (self.transition_duration, settings.transition_duration_seconds),
            (self.color_brightness, settings.color_brightness),
            (self.color_contrast, settings.color_contrast),
            (self.color_saturation, settings.color_saturation),
            (self.color_gamma, settings.color_gamma),
            (self.blur_sigma, settings.blur_sigma),
            (self.grain_strength, settings.grain_strength),
            (self.audio_reactive_strength, settings.audio_reactive_strength),
            (self.audio_reactive_sensitivity, settings.audio_reactive_sensitivity),
            (self.audio_reactive_brightness, settings.audio_reactive_brightness),
            (self.audio_reactive_saturation, settings.audio_reactive_saturation),
        )
        for control, value in controls:
            control.setValue(value)
        self.category_mix.setText(", ".join(
            f"{category}={weight * 100:g}" for category, weight in settings.category_weights
        ))
        self.fit_mode.setCurrentText(settings.fit_mode)
        self.motion.setCurrentText(settings.image_motion)
        self.project_name.setText(settings.project_name)
        self.audio_reactive_motion.setChecked(settings.audio_reactive_motion)
        self.audio_reactive_color.setChecked(settings.audio_reactive_color)
        sync_mode_index = self.audio_reactive_sync_mode.findData(
            settings.audio_reactive_sync_mode
        )
        self.audio_reactive_sync_mode.setCurrentIndex(
            sync_mode_index if sync_mode_index >= 0 else 0
        )
        self.sync_to_audio.setChecked(profile.sync_to_audio)
        self.beat_aware_durations.setChecked(settings.beat_aware_durations)
        event_choices = (
            (SyncEventType.BEAT, SyncEventType.ONSET),
            (SyncEventType.DOWNBEAT,),
            (SyncEventType.LYRIC_PHRASE,),
            (SyncEventType.LYRIC_WORD,),
            (SyncEventType.BEAT, SyncEventType.ONSET, SyncEventType.LYRIC_PHRASE),
            (SyncEventType.BEAT, SyncEventType.ONSET, SyncEventType.LYRIC_WORD),
            tuple(SyncEventType),
        )
        try:
            event_index = event_choices.index(tuple(settings.sync_event_types))
        except ValueError:
            event_index = 0
        self.sync_event_mode.setCurrentIndex(event_index)
        self._refresh_source_filters()
        collection_index = self.source_collection.findData(profile.source_collection_id)
        self.source_collection.setCurrentIndex(collection_index if collection_index >= 0 else 0)
        self._set_selected_additional_collections(profile.source_collection_ids)
        collection_mode_index = self.source_collection_mode.findData(
            profile.source_collection_mode
        )
        self.source_collection_mode.setCurrentIndex(
            collection_mode_index if collection_mode_index >= 0 else 0
        )
        profile_tags = profile.source_tags or (
            (profile.source_tag,) if profile.source_tag != "all" else ()
        )
        self._set_selected_source_tags(profile_tags)
        self.fixed_seed_checkbox.setChecked(profile.fixed_seed)
        self.seed.setEnabled(profile.fixed_seed)
        mode_index = self.source_tag_mode.findData(profile.source_tag_mode)
        self.source_tag_mode.setCurrentIndex(mode_index if mode_index >= 0 else 0)
        self.status_label.setText(
            f"Applied profile '{profile.name}'. Soundtrack, lyrics, duration "
            "and output path were left unchanged."
        )
        return True

    def _confirm_delete_profile(self) -> None:
        profile_id = self.profile_combo.currentData()
        profile = self._profile_store.profiles.get(profile_id)
        if profile is None:
            return
        answer = QMessageBox.question(
            self,
            "Delete generation profile",
            f"Delete the profile '{profile.name}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.delete_profile(profile_id)

    def delete_profile(self, profile_id: str) -> bool:
        """Delete and persist one profile."""
        profile = self._profile_store.profiles.get(profile_id)
        if profile is None:
            return False
        previous_default = self._profile_store.default_profile_id
        self._profile_store.delete(profile_id)
        try:
            self._profile_store.save()
        except GenerationProfileError as exc:
            self._profile_store.profiles[profile_id] = profile
            self._profile_store.default_profile_id = previous_default
            self._report_profile_error(str(exc))
            return False
        self._refresh_profiles()
        self.status_label.setText("Generation profile deleted.")
        return True

    def _report_profile_error(self, message: str) -> None:
        self.status_label.setText(f"Generation profile error: {message}")
        QMessageBox.critical(self, "Generation profile error", message)

    def _selected_source_tags(self) -> tuple[str, ...]:
        """Return checked source tags in stable display order."""
        return tuple(
            self.source_tags.item(index).data(Qt.ItemDataRole.UserRole)
            for index in range(self.source_tags.count())
            if self.source_tags.item(index).checkState() == Qt.CheckState.Checked
        )

    def _selected_additional_collections(self) -> tuple[str, ...]:
        """Return checked additional collection IDs in stable display order."""
        return tuple(
            self.source_collections.item(index).data(Qt.ItemDataRole.UserRole)
            for index in range(self.source_collections.count())
            if self.source_collections.item(index).checkState() == Qt.CheckState.Checked
        )

    def _set_selected_additional_collections(
        self, collection_ids: tuple[str, ...] | list[str]
    ) -> None:
        """Check requested additional collection IDs, ignoring missing collections."""
        selected = set(collection_ids)
        for index in range(self.source_collections.count()):
            item = self.source_collections.item(index)
            item.setCheckState(
                Qt.CheckState.Checked
                if item.data(Qt.ItemDataRole.UserRole) in selected
                else Qt.CheckState.Unchecked
            )

    def _set_selected_source_tags(self, tags: tuple[str, ...] | list[str]) -> None:
        """Check the requested tags, ignoring tags absent from the current library."""
        selected = {tag.strip().casefold() for tag in tags}
        for index in range(self.source_tags.count()):
            item = self.source_tags.item(index)
            value = item.data(Qt.ItemDataRole.UserRole)
            item.setCheckState(
                Qt.CheckState.Checked if value in selected else Qt.CheckState.Unchecked
            )

    def _refresh_source_filters(self, library: MediaLibrary | None = None) -> None:
        """Populate collection and tag selectors from the current media library."""
        if library is None:
            try:
                library = MediaLibrary.load(self.library_path)
            except MediaLibraryError:
                library = MediaLibrary()

        selected_collection = self.source_collection.currentData()
        selected_collections = self._selected_additional_collections()
        selected_tags = self._selected_source_tags()
        self.source_collection.blockSignals(True)
        self.source_collections.blockSignals(True)
        self.source_tags.blockSignals(True)
        self.source_collection.clear()
        self.source_collection.addItem("All collections", "all")
        for collection in sorted(
            library.collections.values(), key=lambda item: item.name.casefold()
        ):
            self.source_collection.addItem(collection.name, collection.collection_id)
        collection_index = self.source_collection.findData(selected_collection)
        self.source_collection.setCurrentIndex(
            collection_index if collection_index >= 0 else 0
        )
        self.source_collections.clear()
        for collection in sorted(
            library.collections.values(), key=lambda item: item.name.casefold()
        ):
            item = QListWidgetItem(collection.name, self.source_collections)
            item.setData(Qt.ItemDataRole.UserRole, collection.collection_id)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)

        tags: dict[str, str] = {}
        for asset in library.assets.values():
            for tag in asset.tags:
                normalized = tag.strip()
                if normalized:
                    tags.setdefault(normalized.casefold(), normalized)
        self.source_tags.clear()
        for key, label in sorted(tags.items(), key=lambda item: item[1].casefold()):
            item = QListWidgetItem(label, self.source_tags)
            item.setData(Qt.ItemDataRole.UserRole, key)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
        self._set_selected_additional_collections(selected_collections)
        self._set_selected_source_tags(selected_tags)
        self.source_collection.blockSignals(False)
        self.source_collections.blockSignals(False)
        self.source_tags.blockSignals(False)

    def _select_source_assets(self, library: MediaLibrary) -> list[MediaAsset]:
        """Apply the shared collection and multi-tag source filters."""
        selected_assets = filter_source_assets(
            library,
            collection=self.source_collection.currentData(),
            collections=self._selected_additional_collections(),
            collection_mode=self.source_collection_mode.currentData() or "any",
            tags=self._selected_source_tags(),
            tag_mode=self.source_tag_mode.currentData() or "all",
        )
        if not selected_assets:
            raise SequenceGenerationError(
                "The selected collection and tag combination contains no media assets. "
                "Choose different filters or clear some selected tags."
            )
        return selected_assets

    def _set_sync_controls_enabled(self, _enabled: bool = False) -> None:
        """Enable shared event-analysis controls when either sync mode is active."""
        enabled = self.sync_to_audio.isChecked() or self.beat_aware_durations.isChecked()
        for control in (
            self.sync_event_mode,
            self.lyric_path,
            self.sync_interval,
            self.sync_tolerance,
            self.sync_min_gap,
            self.analysis_path,
        ):
            control.setEnabled(enabled)

    @staticmethod
    def _double_spin(
        value: float,
        minimum: float,
        maximum: float,
        step: float,
        decimals: int = 2,
    ) -> QDoubleSpinBox:
        widget = QDoubleSpinBox()
        widget.setRange(minimum, maximum)
        widget.setSingleStep(step)
        widget.setDecimals(decimals)
        widget.setValue(value)
        return widget

    @staticmethod
    def _integer_spin(value: int, minimum: int, maximum: int) -> QSpinBox:
        widget = QSpinBox()
        widget.setRange(minimum, maximum)
        widget.setValue(value)
        return widget

    def _choose_music(self) -> None:
        current = self.music_path.text().strip()
        start = Path(current).expanduser() if current else DEFAULT_MUSIC_DIRECTORY
        selected, _ = QFileDialog.getOpenFileName(
            self,
            "Choose soundtrack",
            str(start),
            "Audio files (*.mp3 *.wav *.m4a *.aac *.flac *.ogg);;All files (*)",
        )
        if selected:
            self.music_path.setText(selected)

    def _choose_lyrics(self) -> None:
        current = self.lyric_path.text().strip()
        start = Path(current).expanduser().parent if current else Path.cwd()
        selected, _ = QFileDialog.getOpenFileName(
            self,
            "Choose lyrics",
            str(start),
            "Lyric files (*.lrc *.txt);;All files (*)",
        )
        if selected:
            self.lyric_path.setText(selected)

    def _selected_sync_event_types(self) -> tuple[SyncEventType, ...]:
        choices = (
            (SyncEventType.BEAT, SyncEventType.ONSET),
            (SyncEventType.DOWNBEAT,),
            (SyncEventType.LYRIC_PHRASE,),
            (SyncEventType.LYRIC_WORD,),
            (SyncEventType.BEAT, SyncEventType.ONSET, SyncEventType.LYRIC_PHRASE),
            (SyncEventType.BEAT, SyncEventType.ONSET, SyncEventType.LYRIC_WORD),
            tuple(SyncEventType),
        )
        return choices[self.sync_event_mode.currentIndex()]

    @staticmethod
    def _has_selected_lyric_timestamps(
        lyrics: LyricDocument, event_types: tuple[SyncEventType, ...]
    ) -> bool:
        if SyncEventType.LYRIC_PHRASE in event_types and any(
            line.start_seconds is not None for line in lyrics.lines
        ):
            return True
        return SyncEventType.LYRIC_WORD in event_types and any(
            word.start_seconds is not None
            for line in lyrics.lines
            for word in line.words
        )

    def _choose_analysis_document(self) -> None:
        selected, _ = QFileDialog.getOpenFileName(
            self,
            "Choose corrected audio analysis",
            self.analysis_path.text().strip(),
            "Audio analysis (*.json);;All files (*)",
        )
        if selected:
            self.analysis_path.setText(selected)

    def _choose_output(self) -> None:
        selected, _ = QFileDialog.getSaveFileName(
            self,
            "Save generated timeline",
            self.output_path.text(),
            "Aesthetic Studio project (*.json)",
        )
        if selected:
            self.output_path.setText(selected)

    def generate(self) -> None:
        """Validate inputs, then analyze audio asynchronously when requested."""
        if self._analysis_thread is not None:
            return
        self.generate_button.setEnabled(False)
        try:
            if self.music_confirmation_required:
                raise MusicIntegrationError(
                    "Confirm the music selection in Music before generating."
                )
            music_path = self.music_path.text().strip()
            if (
                self.sync_to_audio.isChecked() or self.beat_aware_durations.isChecked()
            ) and not music_path:
                raise MusicIntegrationError(
                    "Choose a soundtrack before enabling audio synchronization."
                )

            music_asset = load_music_asset(music_path) if music_path else None
            lyric_path = self.lyric_path.text().strip()
            lyric_document = None
            if lyric_path:
                lyric_document = import_lyrics(
                    Path(lyric_path).expanduser().read_text(encoding="utf-8-sig")
                )
            sync_event_types = self._selected_sync_event_types()
            lyric_event_types = {
                SyncEventType.LYRIC_PHRASE,
                SyncEventType.LYRIC_WORD,
            }
            if self.sync_to_audio.isChecked() and any(
                event_type in lyric_event_types for event_type in sync_event_types
            ):
                if lyric_document is None:
                    raise LyricImportError(
                        "Choose an LRC or timestamped lyrics file for lyric synchronization."
                    )
                if not self._has_selected_lyric_timestamps(
                    lyric_document, sync_event_types
                ):
                    raise LyricImportError(
                        "The selected lyrics contain no timestamps for the chosen lyric "
                        "event type. Use LRC for phrase sync or align words in the "
                        "Lyrics tab first."
                    )
            if music_asset is not None:
                target_duration = (
                    music_asset.duration_seconds
                    if self.duration.value() == 0
                    else self.duration.value()
                )
                soundtrack = create_soundtrack_track(
                    music_asset,
                    duration_seconds=target_duration,
                    volume=self.audio_volume.value(),
                    fade_in_seconds=self.audio_fade_in.value(),
                    fade_out_seconds=self.audio_fade_out.value(),
                )
            else:
                target_duration = self.duration.value()
                soundtrack = None
                if target_duration <= 0:
                    raise MusicIntegrationError(
                        "Choose a soundtrack or enter a target duration."
                    )

            if self.video_min.value() > self.video_max.value():
                raise SequenceGenerationError(
                    "Video minimum duration cannot exceed its maximum."
                )
            if self.image_min.value() > self.image_max.value():
                raise SequenceGenerationError(
                    "Image minimum duration cannot exceed its maximum."
                )

            if self.sync_to_audio.isChecked() or self.beat_aware_durations.isChecked():
                analysis_path = self.analysis_path.text().strip()
                if analysis_path:
                    audio_analysis = AudioAnalysis.load(Path(analysis_path).expanduser())
                    analysis_source = Path(audio_analysis.source_path).expanduser().resolve()
                    selected_source = Path(music_path).expanduser().resolve()
                    if analysis_source != selected_source:
                        raise ValueError(
                            "The corrected analysis belongs to a different soundtrack. "
                            "Choose the matching audio file or analyze this soundtrack again."
                        )
                    if audio_analysis.duration_seconds < target_duration:
                        raise ValueError(
                            "The corrected analysis is shorter than the requested "
                            "timeline duration."
                        )
                    if lyric_document is not None:
                        audio_analysis = lyric_document.add_to_analysis(audio_analysis)
                    self._complete_generation(
                        target_duration, soundtrack, audio_analysis, lyric_document
                    )
                    return
                self._settings_content.setEnabled(False)
                self.status_label.setText(
                    "Analyzing soundtrack beats and onsets in the background…"
                )
                thread = AudioAnalysisThread(music_path, self)
                self._analysis_thread = thread
                thread.analysis_succeeded.connect(self._on_audio_analysis_succeeded)
                thread.analysis_failed.connect(self._on_audio_analysis_failed)
                thread.finished.connect(self._on_audio_analysis_finished)
                self._pending_generation = (target_duration, soundtrack, lyric_document)
                thread.start()
                return

            self._complete_generation(
                target_duration, soundtrack, None, lyric_document
            )
        except (
            MediaLibraryError,
            AudioAnalysisDependencyError,
            AudioDetectionError,
            AudioAnalysisFileError,
            MusicIntegrationError,
            SequenceGenerationError,
            TimelineFileError,
            TimelineValidationError,
            LyricImportError,
            OSError,
            ValueError,
        ) as exc:
            self._report_generation_error(str(exc))
        finally:
            if self._analysis_thread is None:
                self.generate_button.setEnabled(True)

    @Slot(object)
    def _on_audio_analysis_succeeded(self, analysis: AudioAnalysis) -> None:
        target_duration, soundtrack, lyric_document = self._pending_generation
        try:
            if lyric_document is not None:
                analysis = lyric_document.add_to_analysis(analysis)
        except ValueError as exc:
            self._report_generation_error(str(exc))
            return
        self._complete_generation(
            target_duration, soundtrack, analysis, lyric_document
        )

    @Slot(str)
    def _on_audio_analysis_failed(self, message: str) -> None:
        self._report_generation_error(message)

    @Slot()
    def _on_audio_analysis_finished(self) -> None:
        thread = self._analysis_thread
        self._analysis_thread = None
        self._settings_content.setEnabled(True)
        self.generate_button.setEnabled(True)
        if thread is not None:
            thread.deleteLater()

    def _complete_generation(
        self,
        target_duration: float,
        soundtrack,
        audio_analysis: AudioAnalysis | None,
        lyric_document: LyricDocument | None = None,
    ) -> None:
        """Generate, persist and publish the timeline after optional analysis."""
        try:
            library = MediaLibrary.load(self.library_path)
            self._refresh_source_filters(library)
            source_assets = self._select_source_assets(library)
            generation_seed = (
                self.seed.value()
                if self.fixed_seed_checkbox.isChecked()
                else secrets.randbits(32) - (2**31)
            )
            self.seed.setValue(generation_seed)
            settings = SequenceSettings(
                video_min_seconds=self.video_min.value(),
                video_max_seconds=self.video_max.value(),
                image_min_seconds=self.image_min.value(),
                image_max_seconds=self.image_max.value(),
                video_ratio=self.video_ratio.value() / 100,
                visual_coherence_weight=self.visual_coherence.value(),
                category_weights=self._selected_category_weights(),
                no_repeat_window=self.no_repeat.value(),
                max_asset_reuses=self.max_reuses.value() or None,
                seed=generation_seed,
                width=self.output_width.value(),
                height=self.output_height.value(),
                fit_mode=self.fit_mode.currentText(),
                image_motion=self.motion.currentText(),
                transition_duration_seconds=self.transition_duration.value(),
                color_brightness=self.color_brightness.value(),
                color_contrast=self.color_contrast.value(),
                color_saturation=self.color_saturation.value(),
                color_gamma=self.color_gamma.value(),
                blur_sigma=self.blur_sigma.value(),
                grain_strength=self.grain_strength.value(),
                audio_reactive_motion=self.audio_reactive_motion.isChecked(),
                audio_reactive_color=self.audio_reactive_color.isChecked(),
                audio_reactive_strength=self.audio_reactive_strength.value(),
                audio_reactive_sensitivity=self.audio_reactive_sensitivity.value(),
                audio_reactive_sync_mode=self.audio_reactive_sync_mode.currentData(),
                audio_reactive_brightness=self.audio_reactive_brightness.value(),
                audio_reactive_saturation=self.audio_reactive_saturation.value(),
                sync_interval_seconds=self.sync_interval.value(),
                sync_tolerance_seconds=self.sync_tolerance.value(),
                sync_min_gap_seconds=self.sync_min_gap.value(),
                beat_aware_durations=self.beat_aware_durations.isChecked(),
                sync_event_types=self._selected_sync_event_types(),
                project_name=self.project_name.text().strip(),
            )
            timeline = generate_sequence(
                source_assets, target_duration, settings,
                audio_analysis=audio_analysis,
            )
            timeline.lyrics = lyric_document
            timeline.items = [
                replace(
                    item,
                    fade_in_seconds=self.visual_fade_in.value(),
                    fade_out_seconds=self.visual_fade_out.value(),
                )
                for item in timeline.items
            ]
            if soundtrack is not None:
                timeline.audio_tracks.append(soundtrack)

            destination_text = self.output_path.text().strip()
            if not destination_text:
                raise TimelineFileError("Choose an output path for the generated timeline.")
            destination = Path(destination_text).expanduser()
            timeline.save(destination)
            sync_summary = ""
            if audio_analysis is not None:
                tempo = (
                    f"{audio_analysis.tempo_bpm:.1f} BPM"
                    if audio_analysis.tempo_bpm
                    else "unknown tempo"
                )
                sync_summary = (
                    f" Audio sync: {tempo}; {len(audio_analysis.events)} event(s)."
                )
            self.status_label.setText(
                f"Generated {len(timeline.items)} visual item(s), "
                f"{target_duration:.2f} seconds. Seed: {generation_seed}.{sync_summary} "
                f"Saved to {destination}"
            )
            self.timeline_generated.emit(timeline, str(destination.resolve()))
        except (
            MediaLibraryError,
            AudioAnalysisDependencyError,
            AudioDetectionError,
            MusicIntegrationError,
            SequenceGenerationError,
            TimelineFileError,
            TimelineValidationError,
            LyricImportError,
            OSError,
            ValueError,
        ) as exc:
            self._report_generation_error(str(exc))

    def _report_generation_error(self, message: str) -> None:
        QMessageBox.critical(self, "Could not generate timeline", message)
        self.status_label.setText(f"Generation failed: {message}")

    def wait_for_analysis(self) -> None:
        """Wait for audio analysis before the owning window is destroyed."""
        thread = self._analysis_thread
        if thread is not None and thread.isRunning():
            self.status_label.setText(
                "Waiting for soundtrack analysis to finish before closing…"
            )
            thread.wait()
            self._analysis_thread = None
            thread.deleteLater()
            self._settings_content.setEnabled(True)
            self.generate_button.setEnabled(True)

