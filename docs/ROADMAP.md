# Product Roadmap

## 1. Product vision

Aesthetic Studio is a local-first desktop application for producing music-led visual videos from a personal library of mixed media. It should reduce repetitive editing work while retaining enough control to make the output intentional and aesthetically coherent.

The initial target user is a music creator who wants reusable visual backdrops for instrumental and vocal releases, long-form YouTube videos and vertical short-form content.

### Core workflow

1. Import source videos, photographs, illustrations and supported animated images into a media library.
2. Organize assets into collections and optional mood/theme categories.
3. Import a music track.
4. Configure a visual generation profile: media mix, segment durations, repetition rules, transitions, aspect ratio and output quality.
5. Generate a sequence/timeline automatically.
6. Review the result, regenerate selected sections, lock preferred clips or make manual adjustments.
7. Add title cards, text overlays and/or synchronized lyrics.
8. Render the final video with the selected music track and export preset.

## 2. Agreed functional scope

### A. Media library and asset management

- Import individual files and folders.
- Support common video formats through FFmpeg/FFprobe.
- Support still images such as JPEG, PNG and WebP; consider GIF and other animated formats as a later extension.
- Extract metadata such as duration, dimensions, frame rate, codec and file size where applicable.
- Generate thumbnails and lightweight preview proxies.
- Enable/disable assets for generation and organize them into named collections.
- Support optional tags such as nature, urban, nostalgic, dreamy, night, warm, calm or energetic.
- Keep original media in user-managed locations; do not commit source media or generated renders to Git.

### B. Mixed-media sequence generation

- Treat video clips and still images as visual assets in one sequencing system.
- For videos, select both a source asset and a random valid in-point, then extract a configurable duration.
- Support configurable minimum and maximum video segment durations; the initial example discussed was approximately 0.5–2 seconds.
- Give still images their own configurable display-duration range, independent of video segment duration.
- Configure the image/video proportion (for example 80/20, 50/50 or 20/80) or use unconstrained random selection.
- Avoid excessive immediate repetition, with configurable no-repeat windows and reuse limits.
- Use a reproducible random seed so a generated sequence can be recreated.
- Allow users to lock selected sequence items and regenerate the rest.
- Support full-project or selected-range regeneration.
- Match the generated sequence to the imported music duration, with explicit handling of the final partial segment.

### C. Image motion and visual treatment

- Allow still images to remain static or receive subtle motion.
- Initial motion options: Ken Burns-style zoom, horizontal/vertical pan and subtle rotation.
- Keep parallax as a later, more advanced effect requiring layered depth information.
- Normalize media to the chosen output frame using configurable crop, fit/letterbox and positioning policies.
- Optional visual treatments may include color adjustments, blur, grain and light-leak overlays.
- Effects must be individually configurable and disabled by default unless a preset enables them.

### D. Transitions and visual continuity

- Support hard cuts and fades/crossfades.
- Keep transition duration configurable and prevent transitions from unintentionally changing the requested total runtime.
- Later, explore palette/mood-aware sequencing to reduce jarring visual changes.
- Optional mood collections and asset tags should influence selection without making results deterministic or overly repetitive.

### E. Music and audio

- Import common audio files such as WAV and MP3.
- Read duration and basic metadata; use the music duration as the default target video duration.
- Mute or discard source-video audio by default.
- Use the imported music as the final soundtrack.
- Preserve sensible audio quality and provide configurable output audio settings.
- Audio waveform display and beat/onset analysis are potential later enhancements, not prerequisites for the first working generator.

### F. Text, titles and subtitles

- Add editable text overlays such as artist name, track title, release information and short quotes.
- Support multiple text layers with configurable content, timing, position, font, size, color, opacity, alignment, letter spacing, shadow/outline and background treatment.
- Support simple animations such as fade in/out and typewriter effects.
- Provide subtitle/lyric display modes, including line-by-line and word-by-word presentation.
- Offer two lyric workflows:
  1. Import or paste user-provided lyrics and synchronize/correct their timing.
  2. Optionally transcribe vocals from the mixed music track using a speech-recognition model such as Whisper.
- Treat automatic transcription as an assistive draft: singing, rap, effects, backing vocals and instrumental interference can reduce accuracy. Provide a correction/review step before final rendering.
- Keep transcription dependencies optional and isolate them from the core application.

### G. Preview, editing and export

- Provide a preview of the generated sequence before final rendering.
- Allow users to lock, replace, reorder or regenerate individual items or selected ranges.
- Provide a basic timeline view; a full nonlinear video editor is not required for the initial release.
- Initial target formats: 16:9 YouTube and 9:16 vertical video, with custom dimensions as a later/general capability.
- Initial target resolutions: 1080p, with higher resolutions such as 1440p/4K subject to source quality and performance.
- Configure frame rate, codec, quality/bitrate and output location.
- Export a standard MP4 deliverable with the selected soundtrack.

### H. Optional media discovery

- Consider future integrations with stock-media providers (for example Pexels or Pixabay) to help users expand their libraries.
- This is not part of the initial implementation. Any integration must comply with provider API terms, attribution rules and asset-specific licensing.
- The application must not imply that arbitrary online images or videos are cleared for commercial use.

## 3. Proposed development milestones

Milestones are ordered to validate the media/rendering foundation before investing heavily in the GUI.

| Milestone | Scope | Exit criteria |
|---|---|---|
| M0 - Project foundation | Repository, package layout, coding standards, tests, architecture and roadmap | Clean install instructions, documented architecture and passing baseline checks |
| M1 - Media ingestion | Video/image/audio metadata, validation, thumbnails and persistent library records | Mixed media can be scanned, validated and represented consistently |
| M2 - Sequence engine | Random video in-points, still-image durations, media ratios, repeat controls and deterministic seeds | A reproducible mixed-media timeline can be generated from test assets |
| M3 - Audio integration | Music import, duration matching, source-audio muting and soundtrack mapping | Timeline duration follows the selected track and audio mapping is testable |
| M4 - Rendering MVP | FFmpeg-based rendering, basic cuts/fades, crop/fit policies and MP4 export | A complete music-backed video can be rendered from a generated timeline |
| M5 - Desktop GUI | PySide6 application shell, library browser, settings and generation workflow | Core workflow is usable without command-line interaction |
| M6 - Text and lyrics | Text overlays, title cards, subtitle timing, lyrics import and optional transcription | Text/lyrics can be reviewed and rendered in sync |
| M7 - Visual polish | Image motion, visual effects, transitions and reusable presets | Users can create and reuse a coherent visual style |
| M8 - Review and editing | Preview, clip locking, replacement, partial regeneration and timeline controls | Users can refine output without regenerating the entire project |
| M9 - Optimization and distribution | Performance, error handling, packaging, documentation and export profiles | Reliable installable desktop build and documented release process |
| M10 - Audio synchronization | Beat/downbeat and transient detection, word-level lyric timing, synchronization policies and manual correction | Visual events can be aligned to music structure and reviewed or adjusted before rendering |

### M5 implementation slices\n\n- **M5.1 - Desktop application shell:** implemented on `feat/gui-application-shell`. Adds an optional PySide6 entry point, a main window, New/Open/Save/Save As project actions, unsaved-change confirmation, and loading/saving of the existing timeline JSON format.
- **M5.2 - Media library browser:** implemented on `feat/gui-media-library-browser`. Displays cached thumbnails and metadata for images/videos, filters by media type, and supports selecting or refreshing a library.
- **M5.3 - Generation settings:** implemented on `feat/gui-generation-settings`. Exposes soundtrack selection, duration, media ratio and segment ranges, motion, fit mode, randomization/reuse controls, fades and output path; generated timeline becomes the active project. MP4 rendering controls are implemented in M5.4; in-app playback preview is implemented on `feat/gui-in-app-playback-preview`.\n\n### M1 implementation slices

- **M1.1 - Metadata and library foundation:** implemented on `feat/media-ingestion`. Includes normalized image/video/audio metadata, recursive scanning, stable asset IDs, JSON library persistence and a basic scan CLI.
- **M1.2 - Preview assets and validation:** implemented on `feat/media-previews-validation`. Includes cached image/video JPEG thumbnails, a CLI thumbnail workflow, lightweight source-file validation and JSON output for automation.

M1.2 validation checks file availability, empty files, file-size changes and required metadata. It intentionally does not fully decode every media file. M1 is complete.

### M3 implementation slices

- **M3.1 - Music duration and soundtrack mapping:** implemented on `feat/music-duration-soundtrack`. Probes a selected audio file, defaults the sequence duration to its measured length, attaches a deterministic `AudioTrack`, and supports source trimming, volume and fade metadata. Audio looping remains out of scope for the initial rendering milestone.

### M4 implementation slices

- **M4.1 - FFmpeg command construction:** implemented on `feat/ffmpeg-render-command-builder`. Compiles contiguous image/video timeline items into normalized streams joined with hard cuts, supports `cover`/`contain`/`stretch`, maps one optional soundtrack with volume/fades, and excludes source-video audio. The builder validates source files and rejects unsupported timeline shapes.
- **M4.2 - Render execution and CLI:** implemented on `feat/ffmpeg-render-execution`. Executes FFmpeg, captures errors and supports an optional timeout, validates output streams/dimensions/duration with FFprobe, atomically replaces output files, protects existing renders unless overwrite is explicit, and exposes `aesthetic-studio render`.
- **M4.3 - Visual fades:** implemented on `feat/visual-fade-transitions`. Adds validated per-item fade-in/fade-out settings, preserves older timeline JSON through zero-value defaults, applies FFmpeg fades to/from black without changing item or project duration, and exposes `--visual-fade-in` / `--visual-fade-out` on `generate`. These are fades through black, not overlapping crossfades. True crossfades remain planned.
- **M7.1 - Still-image motion:** implemented on `feat/ken-burns-image-motion`, with directional pan extensions on `feat/directional-image-panning`. Adds opt-in centered zoom-in/zoom-out and left/right/up/down pan motion for image timeline items using FFmpeg `zoompan`; movement is interpolated over the image segment duration. A seeded `random` generation mode can assign varied motion to individual stills reproducibly. Static images and video clips remain unchanged by default.

### M2 implementation slices

- **M2.1 - Timeline domain models and serialization:** implemented on `feat/timeline-domain-models`. Establishes validated visual items, audio tracks, text overlays, project settings, duration calculation and versioned JSON persistence.
- **M2.2 - Sequence generation:** implemented on `feat/sequence-generation`. Generates a reproducible mixed-media timeline from enabled, existing library assets; supports target video share, separate image/video duration ranges, no-repeat windows, valid randomized video in-points and exact target-duration trimming.
- **M2.3 - Generation constraints and refinement:** implemented on `feat/per-asset-reuse-limits`. Adds an optional hard per-asset reuse cap (`max_asset_reuses`) alongside the existing soft no-repeat window. The cap is deterministic, generation switches to the other media type when the preferred pool is exhausted, and fails clearly if all eligible assets are exhausted. Weighted selection and reusable generation profiles remain planned.
- **M2.4 - Sequence inspection and editing:** CLI foundation implemented across `feat/timeline-inspection`, `feat/timeline-clip-replacement`, `feat/timeline-clip-lock-controls` and `feat/selected-range-regeneration`. Includes project inspection, non-destructive single-item replacement, explicit lock/unlock controls, and selected-range regeneration. Range regeneration preserves the selected time span, uses locked items as fixed anchors, and retains soundtrack, text overlays and project settings. Commands write a separate project by default. GUI-based review remains planned. Basic GUI reordering of unlocked adjacent clips is implemented on `feat/gui-timeline-reordering`; locked clips act as fixed boundaries. Direct start-time editing is implemented on `feat/gui-timeline-start-time-editing` by adjusting the preceding clip's duration and rippling subsequent clips, preserving a contiguous visual sequence. Edits are disabled if the ripple would move a locked clip. Drag-and-drop clip reordering is implemented on `feat/gui-timeline-drag-drop-reordering`; direct graphical manipulation, zoom, playhead display and preview seeking are implemented on `feat/gui-timeline-canvas-manipulation` and `feat/gui-timeline-zoom-playhead-preview-sync`.


### M6.2 — GUI text overlay editing

Implemented on `feat/gui-text-overlay-editor`: adds a Text tab for creating, selecting, editing and removing timed text layers on the active project. Exposes text content, start/duration, normalized position, font family, font size, color, opacity and horizontal alignment. Validates that overlays remain within the visual timeline duration, preserves stable overlay IDs when editing, and synchronizes edits with the Timeline and Render tabs. Live still-frame preview is implemented on `feat/gui-live-text-preview`; title presets and a native color picker are implemented on `feat/gui-text-presets-color-picker`; outline, shadow and background-box styling is implemented on `feat/gui-text-outline-shadow-background`. Text animation and lyric workflows remain planned.


- **M10.2 - Lyric import foundation:** implemented on `feat/lyric-import-model`. Adds reusable lyric line/word models and imports plain text or LRC timestamps into the shared sync-event representation. LRC phrase timestamps are retained as phrase events; word timestamps remain unset until supplied by a future alignment or manual-editing workflow. Supports timestamp offsets and millisecond precision.

### M10 - Audio synchronization

Audio synchronization makes visual timing respond to musical structure and vocal delivery. It is intentionally separated from the renderer: analysis produces reusable, editable timing events, while generation and rendering decide how to use them.


- **M10.3 - Optional word-level forced alignment:** implemented on `feat/whisperx-lyric-alignment`.

- **M10.4 - Lyric project persistence:** implemented on `feat/project-lyric-persistence`. Embeds the reusable lyric document in timeline project JSON, preserves stable document/line/word IDs and optional phrase/word timestamps, and upgrades schema version 1 projects to version 2 when loaded. Adds a lazy-loaded WhisperX adapter that aligns supplied lyric tokens against an audio analysis, preserves document/word IDs, retains missing timestamps as missing, and rejects token-sequence or timestamp mismatches instead of applying partial results. The dependency is isolated in the optional `lyric-alignment` extra; no transcription is performed.

- **M10.5 - Word-synchronized lyric overlays:** implemented on `feat/lyric-word-overlay-generation`. Converts each fully timed lyric word into a normal timed text overlay, translates source-audio timestamps to project time using the soundtrack segment's start and source in-point, rejects out-of-range words, skips words without complete timings, and refreshes generated lyric overlays without deleting manually authored text layers. The Lyrics tab exposes the action; generated layers remain editable in the Text tab and render through the existing FFmpeg renderer.

- **M10.1 - Reusable synchronization event model:** implemented on `feat/audio-sync-event-model`. Adds versioned, standalone JSON analysis documents and validated `SyncEvent` records for beats, downbeats, onsets, lyric words and lyric phrases. Events retain detected/imported/manual provenance, strength, confidence and optional text labels. Analysis files store source audio path/duration, optional tempo and analysis-method metadata. The model is independent of the visual timeline and has no mandatory analysis dependency.
- **M10.6 - GUI synchronization-event correction:** implemented on `feat/gui-audio-sync-event-editor`. Adds an Audio sync tab to analyze or open a standalone analysis document, review events, correct timestamps and metadata, add manual markers, delete events and save corrections. The Generate tab can consume a corrected analysis after verifying its soundtrack path and duration, avoiding redundant analysis.

Planned capabilities:

- **Beat and downbeat detection:** estimate tempo and beat positions; distinguish downbeats where supported.
- **Transient/onset detection:** identify sharp percussive events and strong musical hits that may not align perfectly to a regular beat grid.
- **Word-level lyric alignment:** accept imported lyrics and estimate word timestamps from the audio; treat automatic alignment as a draft that can be corrected.
- **Synchronization policies:** optionally align clip boundaries, still-image changes, zoom/pan emphasis, transitions and selected effects to beats, downbeats, transients or lyric events.
- **Manual correction:** provide a way to move, add or remove detected events and adjust lyric timing before rendering.
- **Intensity controls:** let users choose how strongly visual changes follow detected events, including softer modes that avoid cutting on every beat.
- **Relative audio-energy envelope:** implemented on `feat/audio-energy-envelope`. Adds optional short-time RMS sampling normalized within the source track, separate from beat/onset and lyric event timestamps. This is analysis data only; visual motion and emphasis integration remains planned.
- **Single-pass visual-response analysis:** implemented on `perf/single-pass-audio-visual-analysis`. Computes relative RMS energy and beat/onset events from one decoded waveform for combined/event-only reactive rendering; standalone analyzers remain available.
- **Audio-reactive visual color treatment:** implemented on `feat/audio-reactive-color-pulses`. Maps emphasis to complete image and video clips and applies a subtle, frame-varying brightness/saturation response in FFmpeg. Partial soundtrack coverage is excluded; curves are transient render inputs.
- **Visual emphasis planning:** implemented on `feat/visual-emphasis-planning`. Combines relative RMS samples with selected beat/onset/lyric events into normalized, decaying emphasis cues. Audio-driven image-motion mapping is implemented on `feat/audio-driven-image-motion-curves`; FFmpeg rendering consumes per-image curves. The Render tab exposes optional soundtrack-energy-driven motion with strength and sensitivity controls (`feat/gui-audio-reactive-rendering`), and can combine or replace RMS energy with detected beat/onset events (`feat/beat-reactive-image-motion`).

A likely implementation path is to begin with optional beat/onset analysis (for example through librosa or a focused beat-tracking library), then add lyric alignment as a separate optional capability. Word timestamps should be stored in a common timing representation so user-supplied lyrics and automatically aligned lyrics use the same downstream workflow. No analysis package should become mandatory for basic media generation or rendering.

## 4. Initial MVP boundary

The first end-to-end MVP should be deliberately narrow:

- Load a folder of videos and still images.
- Load one music file.
- Generate a mixed-media sequence with configurable video and image durations.
- Select random valid video in-points and random still images.
- Avoid immediate repetition and support a reproducible seed.
- Render a basic 16:9 MP4 with source audio muted and the selected music track.
- Provide a small command-line entry point and automated tests before building the full GUI.

Text, transcription, advanced effects, stock-media integrations and a sophisticated timeline editor should follow after this pipeline works reliably.

## 5. Engineering principles

- Modular boundaries: media ingestion, sequence generation, audio, text, rendering and GUI should remain independently testable.
- Timeline-first design: generation should produce a serializable project/timeline representation; rendering should consume it rather than make random decisions itself.
- Determinism: random generation must accept and record a seed.
- Non-destructive workflow: source files are never modified.
- Explicit configuration: durations, media ratios, output settings and effects should be represented in validated project settings.
- Graceful optional features: speech recognition and advanced analysis must not be required to use the core generator.
- Resource awareness: avoid loading full-resolution source media into memory unnecessarily; use FFmpeg for efficient media operations.
- Testability: use small synthetic fixtures and mocked external-process boundaries where possible.
- Licensing awareness: users are responsible for rights to imported media; document the requirements for any future provider integrations.

## 6. Out of scope for the initial MVP

- A full professional nonlinear editor comparable to Premiere Pro or DaVinci Resolve.
- AI-generated video or image creation.
- Automatic online scraping of arbitrary media.
- Guaranteed-perfect automatic lyric transcription.
- Advanced semantic scene understanding or automatic aesthetic scoring.
- Cloud rendering, collaboration or account-based services.

These may be reconsidered after the local desktop workflow is proven reliable.


### M5.4 — Desktop rendering controls

Implemented on `feat/gui-render-controls`: adds a Render tab for the active timeline, MP4 destination selection, explicit overwrite protection, optional timeout and background FFmpeg execution. Displays an indeterminate activity indicator and verified output metadata or actionable errors. In-app playback preview is implemented on `feat/gui-in-app-playback-preview`; cooperative FFmpeg render and preview cancellation is implemented on `feat/gui-render-cancellation`.


### M5.5 — Timeline overview and duration editing

Implemented on `feat/gui-timeline-overview-and-duration-editing`: adds a Timeline tab with an ordered clip table and selected-clip inspector. Users can change a clip's duration; later visual clips ripple by the same time difference. The active project and render panel stay synchronized, and edits are marked unsaved. Drag-and-drop reordering is implemented on `feat/gui-timeline-drag-drop-reordering`, and direct start-time editing is implemented on `feat/gui-timeline-start-time-editing`. In-app playback preview is implemented on `feat/gui-in-app-playback-preview`; soundtrack waveform display is implemented on `feat/gui-audio-waveform-display`.


### M5.7 — Graphical timeline overview

Implemented on `feat/gui-graphical-timeline-overview`: adds a horizontally scrollable graphical timeline with a shared time ruler, time-scaled visual clip blocks and soundtrack waveform on aligned tracks. Clicking a visual clip selects it in the existing inspector; the table remains available for exact timing, reordering and lock controls.


### M5.8 — Direct graphical clip manipulation

Implemented on `feat/gui-timeline-canvas-manipulation`: dragging an unlocked clip body reorders it on the graphical timeline; dragging its left edge adjusts the preceding clip boundary, and dragging its right edge changes its duration. Existing ripple and reorder logic remains the source of truth, and operations that would move or ripple a locked clip are rejected. No project schema change.

### M5.9 — Timeline navigation and preview synchronization

Implemented on `feat/gui-timeline-zoom-playhead-preview-sync`: adds zoom in/out controls and fit-to-view, a visible playhead, click-to-seek from the ruler and track lanes, and bidirectional synchronization between the graphical playhead and the Render-tab playback preview. Zooming preserves the approximate center of the visible timeline. No project schema change.

### M5.10 — Timeline text and lyric overlay track

Implemented on `feat/gui-timeline-text-overlay-track`: displays timed text overlays, including generated lyric-word overlays, as purple blocks on a dedicated track between visual clips and the soundtrack waveform. The track is read-only; existing Text and Lyrics tabs remain the editing surfaces. No project schema change.

### M5.11 — Timeline-to-text editor selection

Implemented on `feat/gui-select-text-from-timeline`: clicking a timed text or lyric overlay block seeks the preview to that time, opens the Text tab and selects the corresponding overlay in the editor. Overlay timing remains editable through the existing Text and Lyrics workflows; no project schema change.

### M5.6 — GUI clip lock controls

Implemented on `feat/gui-timeline-clip-lock-controls`: adds a selected-clip Lock/Unlock control to the Timeline tab. Lock state is reflected in the clip table, emitted as an updated project, and persisted through the existing timeline format. The existing selected-range regeneration engine already treats locked clips as fixed anchors.

### M6.1 — FFmpeg text overlay rendering

Implemented on `feat/ffmpeg-text-overlay-rendering`: renders existing timed `TextOverlay` layers after visual sequence concatenation using FFmpeg `drawtext`. Supports multiple ordered layers, start/end timing, normalized position, left/center/right alignment, font family, size, color and opacity. Text is escaped for filter syntax and empty overlays are ignored. Overlays must fit within the visual timeline duration. GUI authoring controls are implemented in M6.2. Title-card presets and color selection are implemented in M6.3; outline/shadow/background styling is implemented in M6.4. Text animation and lyric alignment remain future slices.




### M6.3 — Text style presets and color selection

Implemented on `feat/gui-text-presets-color-picker`: adds four non-destructive style presets (centered title, lower third, top-left label and soft caption) and a native color picker to the Text tab. Presets update the draft position, size, color, opacity and alignment without changing text content or timing; changes are committed only when the user adds or updates the text layer. The live preview reflects these draft values immediately.


### M6.4 — Advanced text styling

Implemented on `feat/gui-text-outline-shadow-background`: adds optional outline width/color, shadow offsets/color, and a background box with color, opacity and padding to the `TextOverlay` model. Older project files receive defaults that leave these effects disabled. FFmpeg renders the settings through `drawtext`; the Text tab exposes the controls and the live preview approximates their appearance.


### M6.5 — Timed text fade animations

Implemented on `feat/gui-text-fade-animations`: adds independent fade-in and fade-out durations to `TextOverlay`, validates that both are non-negative and fit within the overlay duration, renders opacity animation with FFmpeg `drawtext`, exposes the settings in the Text tab, and reflects the selected animation time in the live preview. Missing fields in older project files default to zero. Typewriter animation remains a follow-up slice.

### M6.6 — Text slide and scale animations

Implemented on `feat/gui-text-slide-scale-animation`: adds optional directional slide and scale entrance/exit animations, independent animation durations and configurable slide distance. The settings are validated and serialized in the existing timeline format, rendered through FFmpeg `drawtext`, exposed in the Text tab and approximated in the live preview. Older projects retain neutral animation defaults.

### M6.7 — Typewriter text entrance animation

Implemented on `feat/gui-text-typewriter-animation`: adds an entrance-only typewriter reveal to timed text overlays. FFmpeg renders progressive text prefixes as transparent overlay stages; the GUI preview displays the corresponding visible prefix at the selected timestamp. The mode uses the existing entrance-duration setting and is limited to 200 characters per layer to bound filter-graph complexity.
