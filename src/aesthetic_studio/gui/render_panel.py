"""Desktop controls for rendering the active timeline to MP4."""

from __future__ import annotations

import math
import random
import re
import tempfile
import threading
from copy import deepcopy
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QUrl, Signal, Slot
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from aesthetic_studio.audio import (
    SyncEventType,
    analyze_audio_energy,
    analyze_audio_visuals,
)
from aesthetic_studio.generation import (
    ImageMotionCurve,
    SequenceSettings,
    VisualEffectCurve,
    generate_visual_variants,
    map_emphasis_to_image_motion,
    map_emphasis_to_visual_effects,
    plan_visual_emphasis,
)
from aesthetic_studio.media.library import MediaLibrary
from aesthetic_studio.project.models import Timeline, TimelineItemKind, VisualEffectLayer
from aesthetic_studio.rendering import (
    FFmpegRenderCancelled,
    FFmpegRenderResult,
    render_timeline,
)
from aesthetic_studio.text.hooks import HookLibrary
from aesthetic_studio.text.post_export import FolderPostManifest, queued_output_path


def _random_variant_seeds(count: int) -> tuple[int, ...]:
    """Return unique, independently randomized signed 32-bit seeds."""
    if isinstance(count, bool) or not isinstance(count, int) or count < 1:
        raise ValueError("Variant seed count must be a positive integer.")
    return tuple(random.SystemRandom().sample(range(-(2**31), 2**31), count))


def _mp4_output_path(directory: str | Path, filename: str) -> Path:
    """Build an MP4 destination from a folder and an extension-free filename."""
    name = Path(filename.strip()).name
    if name.casefold().endswith(".mp4"):
        name = name[:-4]
    if not name or name in {".", ".."}:
        raise ValueError("Enter a valid output filename.")
    return Path(directory).expanduser() / f"{name}.mp4"


def _next_available_output_path(path: str | Path, *, seed_last: bool = False) -> Path:
    """Return path if free, otherwise append the first available numbered suffix."""
    destination = Path(path)
    if not destination.exists():
        return destination
    for number in range(1, 100000):
        name = destination.stem
        if seed_last and "-seed-" in name:
            prefix, seed = name.rsplit("-seed-", 1)
            name = f"{prefix} ({number})-seed-{seed}"
        else:
            name = f"{name} ({number})"
        candidate = destination.with_name(f"{name}{destination.suffix}")
        if not candidate.exists():
            return candidate
    raise FileExistsError(f"Could not find an available filename for {destination.name}.")


def _build_audio_emphasis_plan(
    timeline: Timeline,
    *,
    sync_mode: str,
    emphasis_plan=None,
):
    """Return one reusable emphasis plan, decoding the soundtrack only when needed."""
    if sync_mode not in {"energy", "combined", "events"}:
        raise ValueError("sync_mode must be 'energy', 'combined' or 'events'.")
    if len(timeline.audio_tracks) != 1:
        raise ValueError("Audio-reactive rendering requires exactly one soundtrack.")
    if emphasis_plan is not None:
        return emphasis_plan

    soundtrack_path = timeline.audio_tracks[0].source_path
    events = ()
    event_types = None
    energy_weight = 1.0
    event_weight = 0.0
    if sync_mode in {"combined", "events"}:
        visual_analysis = analyze_audio_visuals(soundtrack_path)
        envelope = visual_analysis.energy
        events = visual_analysis.sync.events
        event_types = (SyncEventType.BEAT, SyncEventType.ONSET)
        energy_weight, event_weight = (
            (0.55, 0.45) if sync_mode == "combined" else (0.0, 1.0)
        )
    else:
        envelope = analyze_audio_energy(soundtrack_path)
    return plan_visual_emphasis(
        envelope,
        events,
        event_types=event_types,
        energy_weight=energy_weight,
        event_weight=event_weight,
    )


def _scale_curve(curve, *, strength: float, sensitivity: float):
    """Apply shared strength and sensitivity controls to a normalized curve."""
    points = tuple(
        type(point)(
            time_seconds=point.time_seconds,
            intensity=min(1.0, strength * point.intensity ** (1.0 / sensitivity)),
        )
        for point in curve.points
    )
    return type(curve)(
        item_id=curve.item_id,
        duration_seconds=curve.duration_seconds,
        points=points,
    )


def build_audio_reactive_curves(
    timeline: Timeline,
    *,
    strength: float = 1.0,
    sensitivity: float = 1.0,
    sync_mode: str = "energy",
    emphasis_plan=None,
) -> dict[str, ImageMotionCurve]:
    """Build complete soundtrack-driven curves for moving image clips."""
    if not math.isfinite(strength) or not 0 <= strength <= 2:
        raise ValueError("Audio-reactive motion strength must be between 0 and 2.")
    if not math.isfinite(sensitivity) or not 0.25 <= sensitivity <= 3:
        raise ValueError("Audio-reactive motion sensitivity must be between 0.25 and 3.")

    moving_items = {
        item.item_id: item
        for item in timeline.items
        if item.kind is TimelineItemKind.IMAGE and item.image_motion != "static"
    }
    if not moving_items:
        raise ValueError(
            "Audio-reactive motion requires at least one image clip with zoom or pan motion."
        )
    emphasis = _build_audio_emphasis_plan(
        timeline, sync_mode=sync_mode, emphasis_plan=emphasis_plan
    )
    mapped_curves = map_emphasis_to_image_motion(timeline, emphasis)
    curves: dict[str, ImageMotionCurve] = {}
    for curve in mapped_curves:
        item = moving_items.get(curve.item_id)
        if item is None:
            continue
        if not math.isclose(curve.duration_seconds, item.duration_seconds, abs_tol=1e-6):
            continue
        if (
            not math.isclose(curve.points[0].time_seconds, 0.0, abs_tol=1e-6)
            or not math.isclose(curve.points[-1].time_seconds, item.duration_seconds, abs_tol=1e-6)
        ):
            continue
        curves[curve.item_id] = _scale_curve(
            curve, strength=strength, sensitivity=sensitivity
        )
    if not curves:
        raise ValueError(
            "No moving image clip is fully covered by the soundtrack. "
            "Check the soundtrack start, source in-point and clip timing."
        )
    return curves


def build_audio_reactive_effect_curves(
    timeline: Timeline,
    *,
    strength: float = 1.0,
    sensitivity: float = 1.0,
    sync_mode: str = "energy",
    emphasis_plan=None,
) -> dict[str, VisualEffectCurve]:
    """Build soundtrack-driven brightness/saturation curves for covered visual clips."""
    if not math.isfinite(strength) or not 0 <= strength <= 2:
        raise ValueError("Audio-reactive effect strength must be between 0 and 2.")
    if not math.isfinite(sensitivity) or not 0.25 <= sensitivity <= 3:
        raise ValueError("Audio-reactive effect sensitivity must be between 0.25 and 3.")
    emphasis = _build_audio_emphasis_plan(
        timeline, sync_mode=sync_mode, emphasis_plan=emphasis_plan
    )
    mapped_curves = map_emphasis_to_visual_effects(timeline, emphasis)
    curves = {
        curve.item_id: _scale_curve(curve, strength=strength, sensitivity=sensitivity)
        for curve in mapped_curves
    }
    if not curves:
        raise ValueError(
            "No visual clip is fully covered by the soundtrack. "
            "Check the soundtrack start, source in-point and clip timing."
        )
    return curves


class RenderThread(QThread):
    """Execute one render in a dedicated thread and report its outcome."""

    render_succeeded = Signal()
    render_failed = Signal(str)
    render_cancelled = Signal()
    status_changed = Signal(str)
    result: FFmpegRenderResult | None = None

    def __init__(
        self,
        timeline: Timeline,
        output_path: str,
        *,
        overwrite: bool,
        auto_rename: bool = False,
        timeout_seconds: float | None,
        audio_reactive: bool = False,
        color_reactive: bool = False,
        brightness_amount: float = 0.08,
        saturation_amount: float = 0.20,
        motion_strength: float = 1.0,
        motion_sensitivity: float = 1.0,
        motion_sync_mode: str = "energy",
        variant_count: int = 1,
        variant_seeds: tuple[int, ...] | None = None,
        hook_library: HookLibrary | None = None,
        hook_compatibility: bool = False,
        is_preview: bool = False,
        library_path: str | Path = ".local/media-library.json",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.timeline = timeline
        self.output_path = output_path
        self.overwrite = overwrite
        self.auto_rename = auto_rename
        self.timeout_seconds = timeout_seconds
        self.audio_reactive = audio_reactive
        self.color_reactive = color_reactive
        self.brightness_amount = brightness_amount
        self.saturation_amount = saturation_amount
        self.motion_strength = motion_strength
        self.motion_sensitivity = motion_sensitivity
        self.motion_sync_mode = motion_sync_mode
        self.variant_count = variant_count
        self.variant_seeds = variant_seeds
        self.hook_library = deepcopy(hook_library)
        self.hook_compatibility = hook_compatibility
        self.is_preview = is_preview
        self.manifest_path: Path | None = None
        self.manifest_batch: int | None = None
        self.library_path = Path(library_path)
        self.results: tuple[FFmpegRenderResult, ...] = ()
        self.motion_curve_count = 0
        self.effect_curve_count = 0
        self._cancel_event = threading.Event()
        self.last_render_progress = ""

    def cancel(self) -> None:
        """Request cancellation of soundtrack preparation or FFmpeg rendering."""
        self._cancel_event.set()

    def run(self) -> None:
        try:
            if self.hook_library is not None:
                self.hook_library.validate_selection()
            if self.variant_count < 1:
                raise ValueError("Variant count must be at least one.")
            if self._cancel_event.is_set():
                raise FFmpegRenderCancelled("Render was cancelled.")

            if self.variant_count == 1:
                seed = (self.variant_seeds or _random_variant_seeds(1))[0]
                variants = ((seed, self.timeline),)
            else:
                self.status_changed.emit("Preparing seeded visual variants…")
                library = MediaLibrary.load(self.library_path)
                seeds = self.variant_seeds or _random_variant_seeds(self.variant_count)
                if len(seeds) != self.variant_count or len(set(seeds)) != len(seeds):
                    raise ValueError(
                        "Bulk variant seeds must be unique and match the variant count."
                    )
                generated = generate_visual_variants(
                    self.timeline,
                    library.assets.values(),
                    seeds,
                    SequenceSettings(seed=seeds[0], no_repeat_window=1),
                )
                variants = tuple(zip(seeds, generated, strict=True))

            posts = [None] * len(variants)
            if self.hook_library is not None:
                posts = self.hook_library.resolve_posts(tuple(seed for seed, _ in variants))

            emphasis = None
            if self.audio_reactive or self.color_reactive:
                self.status_changed.emit("Analyzing soundtrack for visual effects…")
                emphasis = _build_audio_emphasis_plan(
                    self.timeline, sync_mode=self.motion_sync_mode
                )

            results: list[FFmpegRenderResult] = []
            base_output = Path(self.output_path)
            manifest = None if self.is_preview else FolderPostManifest(base_output.parent)
            for index, (seed, timeline) in enumerate(variants, start=1):
                if self._cancel_event.is_set():
                    raise FFmpegRenderCancelled("Render was cancelled.")
                output = base_output if self.is_preview else queued_output_path(
                    base_output, index, seed
                )
                if self.auto_rename:
                    output = _next_available_output_path(output, seed_last=not self.is_preview)
                motion_curves = None
                effect_curves = None
                if self.audio_reactive:
                    motion_curves = build_audio_reactive_curves(
                        timeline,
                        strength=self.motion_strength,
                        sensitivity=self.motion_sensitivity,
                        sync_mode=self.motion_sync_mode,
                        emphasis_plan=emphasis,
                    )
                    self.motion_curve_count = max(
                        self.motion_curve_count, len(motion_curves)
                    )
                if self.color_reactive:
                    effect_curves = build_audio_reactive_effect_curves(
                        timeline,
                        strength=self.motion_strength,
                        sensitivity=self.motion_sensitivity,
                        sync_mode=self.motion_sync_mode,
                        emphasis_plan=emphasis,
                    )
                    self.effect_curve_count = max(
                        self.effect_curve_count, len(effect_curves)
                    )
                self.status_changed.emit(
                    f"Rendering variant {index}/{len(variants)}"
                    + (f" (seed {seed})…" if seed is not None else "…")
                )
                def report_progress(message: str, *, variant=index) -> None:
                    self.last_render_progress = message
                    self.status_changed.emit(f"Variant {variant}/{len(variants)} · {message}")

                render_options = {
                    "overwrite": self.overwrite,
                    "timeout_seconds": self.timeout_seconds,
                    "cancel_check": self._cancel_event.is_set,
                    "progress_callback": report_progress,
                }
                if motion_curves is not None:
                    render_options["image_motion_curves"] = motion_curves
                if effect_curves is not None:
                    render_options["visual_effect_curves"] = effect_curves
                    render_options["brightness_amount"] = self.brightness_amount
                    render_options["saturation_amount"] = self.saturation_amount
                post = posts[index - 1]
                if self.hook_library is not None and post is not None:
                    with_hook = self.hook_library.apply(timeline, post.text)
                    if with_hook is timeline:
                        post = None  # The configured hook is outside the visual duration.
                    timeline = with_hook
                if self.hook_compatibility:
                    render_options["hook_compatibility"] = True
                rendered = render_timeline(timeline, str(output), **render_options)
                results.append(rendered)
                self.results = tuple(results)
                self.result = results[0]
                if manifest is not None:
                    manifest.append({
                        "queue_number": index, "filename": Path(rendered.output_path).name,
                        "seed": seed, "hook": post.text if post else "",
                        "caption": post.caption if post else "",
                        "hashtags": " ".join(post.hashtags) if post else "",
                    })
                    self.manifest_path = manifest.path
                    self.manifest_batch = manifest.batch_number
                if rendered.startup_recovered:
                    # Avoid paying the startup watchdog cost again for every variant.
                    self.hook_compatibility = True
            self.results = tuple(results)
            self.result = results[0] if results else None
        except FFmpegRenderCancelled:
            self.render_cancelled.emit()
        except Exception as exc:
            self.render_failed.emit(str(exc))
        else:
            self.render_succeeded.emit()


class RenderSettingsPanel(QWidget):
    """Render the active project and report verified output metadata."""

    render_completed = Signal(object)
    render_failed = Signal(str)
    render_cancelled = Signal()
    preview_ready = Signal(str)
    preview_failed = Signal(str)
    preview_position_changed = Signal(float)
    project_settings_changed = Signal(object)
    hooks_enabled_changed = Signal(bool)

    def __init__(
        self,
        parent: QWidget | None = None,
        library_path: str | Path = ".local/media-library.json",
    ) -> None:
        super().__init__(parent)
        self.library_path = Path(library_path)
        self.timeline: Timeline | None = None
        self.hook_library: HookLibrary | None = None
        self.project_path: Path | None = None
        self._output_name_customized = False
        self._output_directory_customized = False
        self._thread: RenderThread | None = None
        self._thread_mode: str | None = None
        self._project_revision = 0
        self._preview_revision = 0
        self._preview_directory: tempfile.TemporaryDirectory | None = None
        self._build_layout()

    def _build_layout(self) -> None:
        outer = QVBoxLayout(self)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        content = QWidget(self)
        root = QVBoxLayout(content)
        outer.addWidget(scroll)
        scroll.setWidget(content)
        form = QFormLayout()

        location_row = QHBoxLayout()
        self.output_directory = QLineEdit(".local/renders", self)
        self.output_directory.textEdited.connect(self._mark_output_directory_customized)
        location_row.addWidget(self.output_directory, 1)
        browse_location = QPushButton("Browse…", self)
        browse_location.clicked.connect(self._choose_output_directory)
        location_row.addWidget(browse_location)
        form.addRow("Save location", location_row)

        self.output_name = QLineEdit("untitled-project", self)
        self.output_name.setPlaceholderText("Video name (without .mp4)")
        self.output_name.textEdited.connect(self._mark_output_name_customized)
        form.addRow("File name", self.output_name)

        self.artist_name = QLineEdit(self)
        self.artist_name.setPlaceholderText("e.g. nuv.paul")
        self.artist_name.setToolTip("Overrides [artist name] for this render and preview.")
        form.addRow("Artist name", self.artist_name)
        self.song_title = QLineEdit(self)
        self.song_title.setPlaceholderText("e.g. Greed")
        self.song_title.setToolTip("Overrides [song title] for this render and preview.")
        form.addRow("Song name", self.song_title)
        track_note = QLabel(
            "Used in hooks and captions. Blank fields use a single checked library value; "
            "enter a name if there are several.",
            self,
        )
        track_note.setWordWrap(True)
        form.addRow("", track_note)

        self.audio_reactive = QCheckBox(
            "Use soundtrack energy to drive image zoom and pan", self
        )
        self.audio_reactive.toggled.connect(self._update_audio_reactive_controls)
        form.addRow("Audio-reactive motion", self.audio_reactive)

        self.color_reactive = QCheckBox(
            "Modulate brightness and saturation across image and video clips", self
        )
        self.color_reactive.toggled.connect(self._update_audio_reactive_controls)
        form.addRow("Audio-reactive color", self.color_reactive)

        self.color_brightness = QSpinBox(self)
        self.color_brightness.setRange(0, 20)
        self.color_brightness.setValue(8)
        self.color_brightness.setSingleStep(1)
        self.color_brightness.setSuffix(" %")
        self.color_brightness.setToolTip(
            "Maximum positive brightness adjustment at full audio emphasis."
        )
        self.color_brightness.setEnabled(False)
        form.addRow("Maximum brightness", self.color_brightness)

        self.color_saturation = QSpinBox(self)
        self.color_saturation.setRange(0, 100)
        self.color_saturation.setValue(20)
        self.color_saturation.setSingleStep(5)
        self.color_saturation.setSuffix(" %")
        self.color_saturation.setToolTip(
            "Maximum saturation increase at full audio emphasis."
        )
        self.color_saturation.setEnabled(False)
        form.addRow("Maximum saturation increase", self.color_saturation)

        self.motion_strength = QSpinBox(self)
        self.motion_strength.setRange(0, 200)
        self.motion_strength.setValue(100)
        self.motion_strength.setSingleStep(5)
        self.motion_strength.setSuffix(" %")
        self.motion_strength.setEnabled(False)
        form.addRow("Response strength", self.motion_strength)

        self.motion_sensitivity = QDoubleSpinBox(self)
        self.motion_sensitivity.setRange(0.25, 3.0)
        self.motion_sensitivity.setValue(1.0)
        self.motion_sensitivity.setSingleStep(0.25)
        self.motion_sensitivity.setDecimals(2)
        self.motion_sensitivity.setSuffix("×")
        self.motion_sensitivity.setEnabled(False)
        form.addRow("Response sensitivity", self.motion_sensitivity)

        self.motion_sync_mode = QComboBox(self)
        self.motion_sync_mode.addItem("Energy only", "energy")
        self.motion_sync_mode.addItem("Energy + beats and transients", "combined")
        self.motion_sync_mode.addItem("Beats and transients only", "events")
        self.motion_sync_mode.setEnabled(False)
        form.addRow("Audio response", self.motion_sync_mode)

        for control in (
            self.audio_reactive, self.color_reactive, self.color_brightness,
            self.color_saturation, self.motion_strength, self.motion_sensitivity,
        ):
            signal = control.toggled if isinstance(control, QCheckBox) else control.valueChanged
            signal.connect(self._sync_audio_reactive_settings)
        self.motion_sync_mode.currentIndexChanged.connect(
            self._sync_audio_reactive_settings
        )

        effects_heading = QLabel("Visual effect layers", self)
        effects_heading.setStyleSheet("font-weight: 600;")
        root.addWidget(effects_heading)
        effects_note = QLabel(
            "Layers are applied in list order. Footage effects run before lyrics; "
            "composition effects run after text so the treatment also reaches the typography.",
            self,
        )
        effects_note.setWordWrap(True)
        root.addWidget(effects_note)
        effect_form = QFormLayout()
        self.effect_type = QComboBox(self)
        self.effect_type.addItem("Film grain", "grain")
        self.effect_type.addItem("Soft vignette", "vignette")
        self.effect_type.addItem("Scanlines", "scanlines")
        self.effect_type.addItem("Chromatic aberration", "chromatic-aberration")
        effect_form.addRow("Effect", self.effect_type)
        self.effect_scope = QComboBox(self)
        self.effect_scope.addItem("Footage only (before text)", "footage")
        self.effect_scope.addItem("Full composition (including text)", "composition")
        self.effect_scope.setCurrentIndex(1)
        effect_form.addRow("Apply to", self.effect_scope)
        self.effect_intensity = QDoubleSpinBox(self)
        self.effect_intensity.setRange(0.0, 1.0)
        self.effect_intensity.setSingleStep(0.05)
        self.effect_intensity.setDecimals(2)
        self.effect_intensity.setValue(0.25)
        effect_form.addRow("Intensity", self.effect_intensity)
        root.addLayout(effect_form)
        effect_actions = QHBoxLayout()
        self.add_effect_button = QPushButton("Add effect layer", self)
        self.add_effect_button.clicked.connect(self._add_visual_effect_layer)
        effect_actions.addWidget(self.add_effect_button)
        self.toggle_effect_button = QPushButton("Enable / disable", self)
        self.toggle_effect_button.clicked.connect(self._toggle_visual_effect_layer)
        effect_actions.addWidget(self.toggle_effect_button)
        self.move_effect_up_button = QPushButton("Move up", self)
        self.move_effect_up_button.clicked.connect(lambda: self._move_visual_effect_layer(-1))
        effect_actions.addWidget(self.move_effect_up_button)
        self.move_effect_down_button = QPushButton("Move down", self)
        self.move_effect_down_button.clicked.connect(lambda: self._move_visual_effect_layer(1))
        effect_actions.addWidget(self.move_effect_down_button)
        self.remove_effect_button = QPushButton("Remove selected", self)
        self.remove_effect_button.clicked.connect(self._remove_visual_effect_layer)
        effect_actions.addWidget(self.remove_effect_button)
        root.addLayout(effect_actions)
        self.effect_layers_list = QListWidget(self)
        self.effect_layers_list.setMaximumHeight(120)
        root.addWidget(self.effect_layers_list)

        self.timeout = QSpinBox(self)
        self.timeout.setRange(0, 86400)
        self.timeout.setValue(0)
        self.timeout.setSpecialValueText("No time limit")
        self.timeout.setSuffix(" s")
        form.addRow("Render timeout", self.timeout)
        self.hook_compatibility = QCheckBox("Hook compatibility mode", self)
        self.hook_compatibility.setToolTip(
            "Use one worker and uncached hook masks from the start. "
            "Preserves text and effects; use when the first frame stalls."
        )
        form.addRow(self.hook_compatibility)

        self.variant_count = QSpinBox(self)
        self.variant_count.setRange(1, 100)
        self.variant_count.setValue(1)
        self.variant_count.setToolTip(
            "Render multiple versions with identical clip timing and text, "
            "but different seeded visuals."
        )
        form.addRow("Visual variants", self.variant_count)

        self.variant_seed_note = QLabel("A fresh random seed is generated for every variant.", self)
        self.variant_seed_note.setWordWrap(True)
        form.addRow("Variant seeds", self.variant_seed_note)
        self.include_hooks = QCheckBox("Include selected hooks", self)
        self.include_hooks.setEnabled(False)
        self.include_hooks.toggled.connect(self.hooks_enabled_changed.emit)
        form.addRow("Text hooks", self.include_hooks)
        self.hook_note = QLabel("Hook library disabled", self)
        self.hook_note.setWordWrap(True)
        form.addRow("", self.hook_note)

        root.addLayout(form)
        self.project_label = QLabel("No active project", self)
        self.project_label.setWordWrap(True)
        root.addWidget(self.project_label)

        preview_heading = QLabel("Playback preview", self)
        preview_heading.setStyleSheet("font-weight: 600;")
        root.addWidget(preview_heading)

        self.video_widget = QVideoWidget(self)
        self.video_widget.setMinimumHeight(220)
        self.video_widget.setStyleSheet("background: #111;")
        root.addWidget(self.video_widget)

        self.audio_output = QAudioOutput(self)
        self.player = QMediaPlayer(self)
        self.player.setAudioOutput(self.audio_output)
        self.player.setVideoOutput(self.video_widget)
        self.player.playbackStateChanged.connect(self._on_playback_state_changed)
        self.player.positionChanged.connect(self._update_preview_position)
        self.player.durationChanged.connect(self._update_preview_duration)
        self.player.errorOccurred.connect(self._on_preview_player_error)

        controls = QHBoxLayout()
        self.play_button = QPushButton("Play", self)
        self.play_button.clicked.connect(self._toggle_preview_playback)
        self.play_button.setEnabled(False)
        controls.addWidget(self.play_button)
        self.stop_button = QPushButton("Stop", self)
        self.stop_button.clicked.connect(self.player.stop)
        self.stop_button.setEnabled(False)
        controls.addWidget(self.stop_button)
        self.preview_seek = QSlider(Qt.Orientation.Horizontal, self)
        self.preview_seek.setRange(0, 0)
        self.preview_seek.setEnabled(False)
        self.preview_seek.sliderMoved.connect(self.player.setPosition)
        controls.addWidget(self.preview_seek, 1)
        self.preview_time = QLabel("00:00 / 00:00", self)
        controls.addWidget(self.preview_time)
        root.addLayout(controls)

        self.preview_button = QPushButton("Generate and play preview", self)
        self.preview_button.clicked.connect(self.start_preview)
        self.preview_button.setEnabled(False)
        root.addWidget(self.preview_button)
        self.preview_note = QLabel(
            "Preview generation renders a temporary video at the project resolution. "
            "It may take as long as a final render and is deleted when the project changes "
            "or the application closes.",
            self,
        )
        self.preview_note.setWordWrap(True)
        root.addWidget(self.preview_note)

        self.render_button = QPushButton("Render MP4", self)
        self.render_button.clicked.connect(self.start_render)
        root.addWidget(self.render_button)
        self.cancel_button = QPushButton("Cancel render", self)
        self.cancel_button.clicked.connect(self.cancel_render)
        self.cancel_button.hide()
        root.addWidget(self.cancel_button)

        self.progress = QProgressBar(self)
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.hide()
        root.addWidget(self.progress)

        self.status_label = QLabel(
            "Rendering runs in the background. The indicator shows activity, "
            "not a percentage estimate.",
            self,
        )
        self.status_label.setWordWrap(True)
        self.status_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        root.addWidget(self.status_label)
        root.addStretch(1)
        self.artist_name.textChanged.connect(self._track_metadata_changed)
        self.song_title.textChanged.connect(self._track_metadata_changed)

    def _render_hook_library(self) -> HookLibrary | None:
        if self.hook_library is None:
            return None
        return self.hook_library.with_track_metadata(
            artist_name=self.artist_name.text(), song_title=self.song_title.text()
        )

    def _track_metadata_changed(self, _text: str) -> None:
        self._project_revision += 1
        if self._thread_mode != "preview":
            self._clear_preview()
        self._refresh_hook_note()

    def set_hook_library(self, library: HookLibrary) -> None:
        """Snapshot the selected hook pool without modifying the project."""
        self.hook_library = deepcopy(library)
        self._project_revision += 1
        if self._thread_mode != "preview":
            self._clear_preview()
        self.include_hooks.blockSignals(True)
        self.include_hooks.setEnabled(True)
        self.include_hooks.setChecked(library.enabled)
        self.include_hooks.blockSignals(False)
        self._refresh_hook_note()

    @staticmethod
    def _validate_render_hook_library(library: HookLibrary) -> None:
        if not library.enabled:
            return
        references = {name for hook in library.selected for name in hook.references}
        active = library.active_variables
        for name, label in (("artist name", "Artist name"), ("song title", "Song name")):
            if name in references and len(active.get(name, [])) != 1:
                raise ValueError(
                    f"Enter {label} in Render, or check exactly one [{name}] value in Variables."
                )
        library.validate_selection()

    def _refresh_hook_note(self) -> None:
        library = self._render_hook_library()
        if library is None:
            return
        count = len(library.selected)
        for name, control in (("artist name", self.artist_name), ("song title", self.song_title)):
            values = self.hook_library.active_variables.get(name, [])
            control.setPlaceholderText(
                f"Library: {values[0]}" if len(values) == 1 else "Enter current track details"
            )
        try:
            self._validate_render_hook_library(library)
        except ValueError as exc:
            self.hook_note.setText(str(exc))
            return
        if not count:
            self.hook_note.setText("No hooks selected. Choose hooks in the Hooks tab.")
        elif not library.enabled:
            self.hook_note.setText(f"{count} selected hook(s), but rendering is disabled.")
        else:
            timing = "full video" if library.full_video else "custom timing"
            self.hook_note.setText(f"{count} selected hook(s) — randomized per output · {timing}")

    def _hooks_ready(self) -> bool:
        library = self._render_hook_library()
        if library is not None:
            try:
                self._validate_render_hook_library(library)
            except ValueError as exc:
                self.status_label.setText(str(exc))
                return False
        return True

    def set_project(self, timeline: Timeline, path: str | Path | None) -> None:
        """Set the project that the next render action will use."""
        self._project_revision += 1
        if self._thread_mode != "preview":
            self._clear_preview()
        self.timeline = timeline
        self.project_path = Path(path) if path is not None else None
        settings = (
            (self.audio_reactive, timeline.audio_reactive_motion),
            (self.color_reactive, timeline.audio_reactive_color),
            (self.color_brightness, round(timeline.audio_reactive_brightness * 100)),
            (self.color_saturation, round(timeline.audio_reactive_saturation * 100)),
            (self.motion_strength, round(timeline.audio_reactive_strength * 100)),
            (self.motion_sensitivity, timeline.audio_reactive_sensitivity),
        )
        for control, value in settings:
            control.blockSignals(True)
            control.setChecked(value) if isinstance(control, QCheckBox) else control.setValue(value)
            control.blockSignals(False)
        sync_index = self.motion_sync_mode.findData(timeline.audio_reactive_sync_mode)
        self.motion_sync_mode.blockSignals(True)
        self.motion_sync_mode.setCurrentIndex(sync_index if sync_index >= 0 else 0)
        self.motion_sync_mode.blockSignals(False)
        self._update_audio_reactive_controls(False)
        self.effect_layers_list.clear()
        for layer in timeline.visual_effect_layers:
            state = "On" if layer.enabled else "Off"
            self.effect_layers_list.addItem(
                f"{state} · {layer.effect.replace('-', ' ').title()} · "
                f"{layer.scope} · {layer.intensity:.2f}"
            )
        self.remove_effect_button.setEnabled(self.effect_layers_list.count() > 0)
        self.preview_button.setEnabled(bool(timeline.items) and self._thread is None)
        has_single_soundtrack = len(timeline.audio_tracks) == 1
        self.audio_reactive.setEnabled(has_single_soundtrack)
        self.color_reactive.setEnabled(has_single_soundtrack)
        if not has_single_soundtrack:
            self.audio_reactive.setToolTip(
                "Add exactly one soundtrack to enable audio-reactive image motion."
            )
            self.color_reactive.setToolTip(
                "Add exactly one soundtrack to enable audio-reactive color effects."
            )
        else:
            self.audio_reactive.setToolTip(
                "Drive moving still-image zoom and pan with the soundtrack."
            )
            self.color_reactive.setToolTip(
                "Drive brightness and saturation on fully soundtrack-covered image and video clips."
            )
        self.project_label.setText(
            f"{timeline.name}: {len(timeline.items)} visual item(s), "
            f"{timeline.duration_seconds:.2f} seconds, "
            f"{timeline.width} × {timeline.height} at {timeline.frame_rate:g} fps"
        )
        if not self._output_name_customized:
            if self.project_path is not None:
                stem = self.project_path.stem
            else:
                stem = re.sub(r"[^A-Za-z0-9._-]+", "-", timeline.name).strip("-")
                stem = stem or "untitled-project"
            self.output_name.setText(stem)

    def _add_visual_effect_layer(self) -> None:
        """Append a persistent effect layer to the active timeline."""
        if self.timeline is None:
            return
        layer = VisualEffectLayer(
            effect=str(self.effect_type.currentData()),
            scope=str(self.effect_scope.currentData()),
            intensity=self.effect_intensity.value(),
            seed=len(self.timeline.visual_effect_layers) * 101,
        )
        self.timeline.visual_effect_layers.append(layer)
        self.effect_layers_list.addItem(
            f"On · {layer.effect.replace('-', ' ').title()} · "
            f"{layer.scope} · {layer.intensity:.2f}"
        )
        self.effect_layers_list.setCurrentRow(self.effect_layers_list.count() - 1)
        self.remove_effect_button.setEnabled(True)
        self.project_settings_changed.emit(self.timeline)

    def _toggle_visual_effect_layer(self) -> None:
        """Toggle the selected effect layer without deleting its settings."""
        if self.timeline is None:
            return
        index = self.effect_layers_list.currentRow()
        if not 0 <= index < len(self.timeline.visual_effect_layers):
            return
        layer = self.timeline.visual_effect_layers[index]
        layer.enabled = not layer.enabled
        state = "On" if layer.enabled else "Off"
        self.effect_layers_list.item(index).setText(
            f"{state} · {layer.effect.replace('-', ' ').title()} · "
            f"{layer.scope} · {layer.intensity:.2f}"
        )
        self.project_settings_changed.emit(self.timeline)

    def _move_visual_effect_layer(self, offset: int) -> None:
        """Move the selected effect layer up or down in the processing stack."""
        if self.timeline is None:
            return
        index = self.effect_layers_list.currentRow()
        target = index + offset
        layers = self.timeline.visual_effect_layers
        if not 0 <= index < len(layers) or not 0 <= target < len(layers):
            return
        layers[index], layers[target] = layers[target], layers[index]
        item = self.effect_layers_list.takeItem(index)
        self.effect_layers_list.insertItem(target, item)
        self.effect_layers_list.setCurrentRow(target)
        self.project_settings_changed.emit(self.timeline)

    def _remove_visual_effect_layer(self) -> None:
        """Remove the selected effect layer without changing the others."""
        if self.timeline is None:
            return
        index = self.effect_layers_list.currentRow()
        if not 0 <= index < len(self.timeline.visual_effect_layers):
            return
        self.timeline.visual_effect_layers.pop(index)
        self.effect_layers_list.takeItem(index)
        self.remove_effect_button.setEnabled(self.effect_layers_list.count() > 0)
        self.project_settings_changed.emit(self.timeline)

    def _update_audio_reactive_controls(self, _enabled: bool) -> None:
        has_single_soundtrack = self.timeline is not None and len(self.timeline.audio_tracks) == 1
        enabled = has_single_soundtrack and (
            self.audio_reactive.isChecked() or self.color_reactive.isChecked()
        )
        self.motion_strength.setEnabled(enabled)
        self.motion_sensitivity.setEnabled(enabled)
        self.motion_sync_mode.setEnabled(enabled)
        color_enabled = has_single_soundtrack and self.color_reactive.isChecked()
        self.color_brightness.setEnabled(color_enabled)
        self.color_saturation.setEnabled(color_enabled)

    def _sync_audio_reactive_settings(self, _value=None) -> None:
        """Persist render-panel audio-reactive controls in the active project model."""
        if self.timeline is None:
            return
        values = {
            "audio_reactive_motion": self.audio_reactive.isChecked(),
            "audio_reactive_color": self.color_reactive.isChecked(),
            "audio_reactive_strength": self.motion_strength.value() / 100,
            "audio_reactive_sensitivity": self.motion_sensitivity.value(),
            "audio_reactive_sync_mode": self.motion_sync_mode.currentData(),
            "audio_reactive_brightness": self.color_brightness.value() / 100,
            "audio_reactive_saturation": self.color_saturation.value() / 100,
        }
        if any(getattr(self.timeline, name) != value for name, value in values.items()):
            for name, value in values.items():
                setattr(self.timeline, name, value)
            self.project_settings_changed.emit(self.timeline)

    def _mark_output_name_customized(self, _text: str) -> None:
        self._output_name_customized = True

    def _mark_output_directory_customized(self, _text: str) -> None:
        self._output_directory_customized = True

    def _choose_output_directory(self) -> None:
        selected = QFileDialog.getExistingDirectory(
            self,
            "Choose render location",
            self.output_directory.text() or ".",
        )
        if selected:
            self.output_directory.setText(selected)
            self._output_directory_customized = True

    def _choose_output_conflict_mode(self, existing: list[Path]) -> str | None:
        """Ask whether to replace existing exports or preserve them with a suffix."""
        message = QMessageBox(self)
        message.setWindowTitle("File already exists")
        message.setIcon(QMessageBox.Icon.Warning)
        detail = (
            existing[0].name
            if len(existing) == 1
            else f"{len(existing)} output files already exist"
        )
        message.setText(f"The render destination already contains {detail}.")
        message.setInformativeText(
            "Replace the existing file(s), or keep them and save this render "
            "using the next available number, such as (1) or (2)?"
        )
        replace_button = message.addButton(
            "Replace", QMessageBox.ButtonRole.DestructiveRole
        )
        keep_button = message.addButton(
            "Keep both (add number)", QMessageBox.ButtonRole.AcceptRole
        )
        message.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        message.setDefaultButton(keep_button)
        message.exec()
        clicked = message.clickedButton()
        if clicked is replace_button:
            return "replace"
        if clicked is keep_button:
            return "number"
        return None

    def start_render(self) -> None:
        """Start a background render for the currently selected project."""
        if self._thread is not None:
            return
        if self.timeline is None:
            self.status_label.setText("There is no active project to render.")
            return

        if not self._hooks_ready():
            return

        if not self.output_directory.text().strip():
            self.status_label.setText("Choose a save location before rendering.")
            return
        try:
            output_path = _mp4_output_path(
                self.output_directory.text(), self.output_name.text()
            )
        except ValueError as exc:
            self.status_label.setText(str(exc))
            return

        variant_count = self.variant_count.value()
        variant_seeds = _random_variant_seeds(variant_count)
        planned_outputs = [
            queued_output_path(output_path, index, seed)
            for index, seed in enumerate(variant_seeds, 1)
        ]
        existing_outputs = [path for path in planned_outputs if path.exists()]
        conflict_mode = "number"
        if existing_outputs:
            conflict_mode = self._choose_output_conflict_mode(existing_outputs)
            if conflict_mode is None:
                self.status_label.setText("Render cancelled. Existing files were not changed.")
                return

        overwrite = conflict_mode == "replace"
        auto_rename = not overwrite
        timeout = self.timeout.value() or None

        self._clear_preview()
        self.render_button.setEnabled(False)
        self.preview_button.setEnabled(False)
        self._thread_mode = "render"
        self.progress.show()
        has_single_soundtrack = len(self.timeline.audio_tracks) == 1
        audio_reactive = has_single_soundtrack and self.audio_reactive.isChecked()
        color_reactive = has_single_soundtrack and self.color_reactive.isChecked()
        self.status_label.setText(
            "Preparing audio-reactive render…"
            if audio_reactive or color_reactive
            else "Rendering MP4… This may take a while."
        )
        self._thread = RenderThread(
            self.timeline,
            str(output_path),
            overwrite=overwrite,
            auto_rename=auto_rename,
            timeout_seconds=timeout,
            audio_reactive=audio_reactive,
            color_reactive=color_reactive,
            brightness_amount=self.color_brightness.value() / 100,
            saturation_amount=self.color_saturation.value() / 100,
            motion_strength=self.motion_strength.value() / 100,
            motion_sensitivity=self.motion_sensitivity.value(),
            motion_sync_mode=self.motion_sync_mode.currentData(),
            variant_count=self.variant_count.value(),
            variant_seeds=variant_seeds,
            hook_library=self._render_hook_library(),
            hook_compatibility=self.hook_compatibility.isChecked(),
            library_path=self.library_path,
            parent=self,
        )
        self._thread.render_succeeded.connect(self._on_render_succeeded)
        self._thread.render_failed.connect(self._on_render_failed)
        self._thread.render_cancelled.connect(self._on_render_cancelled)
        self._thread.status_changed.connect(self.status_label.setText)
        self._thread.finished.connect(self._on_thread_finished)
        self.cancel_button.setText("Cancel render")
        self.cancel_button.show()
        self._thread.start()

    def cancel_render(self) -> None:
        """Request cancellation of the active render or preview task."""
        if self._thread is not None:
            self.cancel_button.setEnabled(False)
            self.status_label.setText("Cancelling… waiting for FFmpeg to stop safely.")
            self._thread.cancel()

    @staticmethod
    def _format_time(milliseconds: int) -> str:
        total_seconds = max(0, milliseconds // 1000)
        hours, remainder = divmod(total_seconds, 3600)
        minutes, seconds = divmod(remainder, 60)
        if hours:
            return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
        return f"{minutes:02d}:{seconds:02d}"

    def _toggle_preview_playback(self) -> None:
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        else:
            self.player.play()

    @Slot(object)
    def _on_playback_state_changed(self, state) -> None:
        playing = state == QMediaPlayer.PlaybackState.PlayingState
        self.play_button.setText("Pause" if playing else "Play")
        self.stop_button.setEnabled(state != QMediaPlayer.PlaybackState.StoppedState)

    def seek_preview(self, seconds: float) -> None:
        """Seek the loaded playback preview to a project-time position."""
        if self.player.duration() <= 0 or self.player.source().isEmpty():
            return
        position = min(self.player.duration(), max(0, round(float(seconds) * 1000)))
        self.player.setPosition(position)
        self._update_preview_position(position)

    @Slot(int)
    def _update_preview_position(self, position: int) -> None:
        self.preview_position_changed.emit(max(0, position) / 1000.0)
        self.preview_seek.blockSignals(True)
        self.preview_seek.setValue(position)
        self.preview_seek.blockSignals(False)
        self.preview_time.setText(
            f"{self._format_time(position)} / "
            f"{self._format_time(self.player.duration())}"
        )

    @Slot(int)
    def _update_preview_duration(self, duration: int) -> None:
        self.preview_seek.setRange(0, max(0, duration))
        self.preview_seek.setEnabled(duration > 0)
        self._update_preview_position(self.player.position())

    @Slot(object, str)
    def _on_preview_player_error(self, _error, message: str) -> None:
        if message:
            self.status_label.setText(f"Preview playback error: {message}")

    def _clear_preview(self) -> None:
        self.player.stop()
        self.player.setSource(QUrl())
        self.play_button.setEnabled(False)
        self.stop_button.setEnabled(False)
        self.preview_seek.setEnabled(False)
        self.preview_seek.setRange(0, 0)
        self.preview_time.setText("00:00 / 00:00")
        if self._preview_directory is not None:
            self._preview_directory.cleanup()
            self._preview_directory = None

    def start_preview(self) -> None:
        """Render the active timeline to a temporary MP4 and play it in the GUI."""
        if self._thread is not None:
            return
        if self.timeline is None or not self.timeline.items:
            self.status_label.setText("Add visual clips before generating a preview.")
            return

        if not self._hooks_ready():
            return

        self._clear_preview()
        self._preview_directory = tempfile.TemporaryDirectory(
            prefix="aesthetic-studio-preview-"
        )
        output = str(Path(self._preview_directory.name) / "preview.mp4")
        self._preview_revision = self._project_revision
        self.render_button.setEnabled(False)
        self.preview_button.setEnabled(False)
        self.progress.show()
        has_single_soundtrack = len(self.timeline.audio_tracks) == 1
        audio_reactive = has_single_soundtrack and self.audio_reactive.isChecked()
        color_reactive = has_single_soundtrack and self.color_reactive.isChecked()
        self.status_label.setText(
            "Preparing audio-reactive preview…"
            if audio_reactive or color_reactive
            else "Generating playback preview…"
        )
        self._thread_mode = "preview"
        self._thread = RenderThread(
            self.timeline,
            output,
            overwrite=False,
            timeout_seconds=self.timeout.value() or None,
            audio_reactive=audio_reactive,
            color_reactive=color_reactive,
            brightness_amount=self.color_brightness.value() / 100,
            saturation_amount=self.color_saturation.value() / 100,
            motion_strength=self.motion_strength.value() / 100,
            motion_sensitivity=self.motion_sensitivity.value(),
            motion_sync_mode=self.motion_sync_mode.currentData(),
            hook_library=self._render_hook_library(),
            hook_compatibility=self.hook_compatibility.isChecked(),
            is_preview=True,
            parent=self,
        )
        self._thread.render_succeeded.connect(self._on_preview_render_succeeded)
        self._thread.render_failed.connect(self._on_preview_render_failed)
        self._thread.render_cancelled.connect(self._on_render_cancelled)
        self._thread.status_changed.connect(self.status_label.setText)
        self._thread.finished.connect(self._on_thread_finished)
        self.cancel_button.setText("Cancel preview")
        self.cancel_button.setEnabled(True)
        self.cancel_button.show()
        self._thread.start()

    @Slot()
    def _on_preview_render_succeeded(self) -> None:
        thread = self._thread
        result = thread.result if thread is not None else None
        if result is None:
            self._on_preview_render_failed(
                "The preview renderer finished without a result."
            )
            return
        if self._preview_revision != self._project_revision:
            self._clear_preview()
            self.status_label.setText(
                "The project changed while the preview was rendering. Generate a new preview."
            )
            return
        self.player.setSource(QUrl.fromLocalFile(result.output_path))
        self.play_button.setEnabled(True)
        self.stop_button.setEnabled(True)
        self.player.play()
        if result.startup_recovered:
            self.hook_compatibility.setChecked(True)
        self.status_label.setText(
            "Preview ready. This temporary video is not saved to the export destination."
            + (" Recovered using hook compatibility mode." if result.startup_recovered else "")
        )
        self.preview_ready.emit(result.output_path)

    @Slot(str)
    def _on_preview_render_failed(self, message: str) -> None:
        self.status_label.setText(f"Preview failed: {message}")
        self.preview_failed.emit(message)
        if self._preview_directory is not None:
            self._preview_directory.cleanup()
            self._preview_directory = None

    @Slot()
    def _on_render_succeeded(self) -> None:
        thread = self._thread
        result = thread.result if thread is not None else None
        if result is None:
            self._on_render_failed("The render thread finished without a result.")
            return
        size_mib = result.file_size_bytes / (1024 * 1024)
        soundtrack = "with soundtrack" if result.has_audio else "without soundtrack"
        effect_notes = []
        if thread is not None and thread.motion_curve_count:
            effect_notes.append(f"motion on {thread.motion_curve_count} image clip(s)")
        if thread is not None and thread.effect_curve_count:
            effect_notes.append(f"color effects on {thread.effect_curve_count} visual clip(s)")
        effect_note = f" · audio-reactive {', '.join(effect_notes)}" if effect_notes else ""
        results = thread.results if thread is not None and thread.results else (result,)
        if len(results) == 1:
            summary = (
                f"Render complete: {result.output_path}{effect_note}\n"
                f"{result.duration_seconds:.2f} s · {result.width} × {result.height} · "
                f"{size_mib:.1f} MiB · {soundtrack}"
            )
        else:
            output_lines = "\n".join(item.output_path for item in results)
            total_mib = sum(item.file_size_bytes for item in results) / (1024 * 1024)
            summary = (
                f"Rendered {len(results)} seeded variants{effect_note}\n"
                f"{result.duration_seconds:.2f} s · {result.width} × {result.height} · "
                f"{total_mib:.1f} MiB total · soundtrack preserved\n{output_lines}"
            )
        if any(item.startup_recovered for item in results):
            self.hook_compatibility.setChecked(True)
            summary += "\nRecovered from hook initialization stall using compatibility mode."
        if thread is not None and thread.manifest_path is not None:
            summary += (
                f"\nHooks & captions (batch {thread.manifest_batch}): {thread.manifest_path}"
            )
        self.status_label.setText(summary)
        self.render_completed.emit(result)

    @Slot(str)
    def _on_render_failed(self, message: str) -> None:
        self.status_label.setText(f"Render failed: {message}")
        self.render_failed.emit(message)

    @Slot()
    def _on_render_cancelled(self) -> None:
        was_preview = self._thread_mode == "preview"
        if was_preview and self._preview_directory is not None:
            self._preview_directory.cleanup()
            self._preview_directory = None
        last_progress = self._thread.last_render_progress if self._thread is not None else ""
        thread = self._thread
        summary = (
            "Preview generation cancelled. No export file was created."
            if was_preview else "Render cancelled."
        )
        if not was_preview and thread is not None and thread.manifest_path is not None:
            summary += (
                f" {len(thread.results)} completed video(s) kept."
                f"\nHooks & captions (batch {thread.manifest_batch}): {thread.manifest_path}"
            )
        self.status_label.setText(
            summary + (f"\nLast status: {last_progress}" if last_progress else "")
        )
        self.render_cancelled.emit()

    @Slot()
    def _on_thread_finished(self) -> None:
        thread = self._thread
        self._thread = None
        if thread is not None:
            thread.deleteLater()
        self.progress.hide()
        self.render_button.setEnabled(True)
        self.preview_button.setEnabled(bool(self.timeline and self.timeline.items))
        self.cancel_button.hide()
        self.cancel_button.setEnabled(True)
        self._thread_mode = None

    def wait_for_render(self) -> None:
        """Wait for an active render before the owning window is destroyed."""
        thread = self._thread
        if thread is not None and thread.isRunning():
            self.status_label.setText(
                "Waiting for the current render to finish before closing…"
            )
            thread.wait()
            self._thread = None
            thread.deleteLater()
            self.progress.hide()
            self.render_button.setEnabled(True)
            self.preview_button.setEnabled(bool(self.timeline and self.timeline.items))
            self._thread_mode = None
        self._clear_preview()

