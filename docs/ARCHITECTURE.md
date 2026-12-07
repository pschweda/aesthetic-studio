# Architecture

## 1. Architectural direction

Aesthetic Studio should be a local-first Python desktop application with a timeline-centric rendering pipeline.

The application should separate decisions about *what appears and when* from the technical process of *rendering those decisions*. The sequence generator creates a serializable project/timeline representation; the renderer consumes it and produces the final media file.

## 2. Proposed technology choices

| Concern | Initial choice | Notes |
|---|---|---|
| Runtime | Python 3.11+ | Use a supported, reproducible environment |
| Desktop GUI | PySide6 | Build after the core pipeline is validated |
| Media probing | FFprobe | Read metadata without decoding entire files |
| Video/audio rendering | FFmpeg invoked as a subprocess | Prefer explicit command construction and logged stderr |
| Image handling | Pillow | Metadata, thumbnails and image preparation |
| Data/configuration | JSON initially | Version project files; introduce a schema library if complexity warrants it |
| Tests | pytest | Unit and integration tests with small fixtures |
| Quality | Ruff | Formatting/linting; add type checking as the codebase matures |
| Audio analysis | Optional librosa or a focused beat-tracking adapter | Used for beat, downbeat and onset analysis; never required for basic generation/rendering |
| Speech recognition / alignment | Optional WhisperX forced-alignment adapter | Aligns user-supplied lyrics to audio and produces editable word timestamps; isolated from the core workflow |

Do not make MoviePy a core dependency by default. FFmpeg is the primary media engine; Python should orchestrate jobs, validate inputs and build render plans.

## 3. Package boundaries

- `media`: asset models, import/scanning, metadata probing, thumbnails and library operations.
- `generation`: deterministic random selection, duration policies, repetition constraints and timeline construction.
- `audio`: music metadata, soundtrack configuration and optional analysis/transcription adapters.
- `text`: title/overlay models, subtitle/lyric data and timing.
- `rendering`: render-plan compilation, FFmpeg command construction, job execution and export validation.
- `gui`: PySide6 windows, widgets, view models/controllers and user interaction.
- `project`: validated project/timeline domain models, JSON serialization, schema versioning and project-file persistence.

Avoid circular imports. Lower-level domain modules should not depend on the GUI.

## 4. Core domain concepts

### MediaAsset

A normalized record describing a source asset, including:
- Stable asset ID and source path.
- Media kind (video, still image, animated image, audio).
- Duration when applicable.
- Width, height, frame rate and other relevant metadata when applicable.
- One primary visual category, optional descriptive tags, collection membership and enabled/disabled state.
- Optional thumbnail/proxy locations.

The media-library JSON schema is version 3. Older schema versions 1 and 2 are migrated on load; assets without an explicit category are assigned `Uncategorized`. Categories are user-editable single-value classifications (for example `Nature`, `Abstract` or `Anime`); tags remain multi-value descriptive labels. Rescanning preserves user-assigned categories, tags, enabled state and selection weights.

### TimelineItem

Implemented in `aesthetic_studio.project.models`. A visual item placed on the output timeline:
- Source asset ID/path.
- Output start and duration.
- For video: source in-point and source duration.
- For still images: image transform/motion settings.
- Crop/fit and positioning policy.
- Transition/effect references.
- Lock state and provenance (including generator seed/selection metadata where useful).

### AudioTrack

The selected soundtrack, timeline start, source trim, volume and fade settings.

### TextOverlay / SubtitleCue

Text content, timing, style and normalized frame positioning. The initial `TextOverlay` model supports line-level timed text; dedicated subtitle cues and word-level timing can be added later.

### SyncEvent / AudioAnalysis

Implemented in `aesthetic_studio.audio.analysis` as a standalone, versioned JSON document. A `SyncEvent` carries a timestamp, event type (beat, downbeat, onset/transient, lyric word or phrase), origin (detected, imported or manual), optional confidence and optional associated text. An `AudioAnalysis` groups events with source path, duration, optional tempo and analysis-method metadata. The records are validated, serializable and editable so later detection and GUI workflows can correct events and reuse the same analysis across visual generations. The analysis document is deliberately separate from the visual timeline and adds no mandatory audio-analysis dependency.

### Project / RenderPlan

A versioned, serializable description of output settings, assets, timeline items, audio, text and render configuration. The render plan should be validated before FFmpeg is invoked.

## 5. Sequence generation

Implemented in `aesthetic_studio.generation.sequence`:
1. Filter out disabled, missing and unusable visual assets.
2. Select image or video items toward the configured video-duration share.
3. Draw each item's duration from its independent media-kind range.
4. Select a valid random in-point for every video segment.
5. Avoid reusing assets within the configured recent-selection window when alternatives exist.
6. Optionally enforce a hard maximum number of uses per source asset; when the preferred media type reaches its cap, use the other media type if eligible assets remain. If all eligible assets are exhausted, fail with an actionable error rather than silently violating the cap.
7. Trim the final item to meet the exact target duration.
7. Derive stable project and item identifiers from the seed so the same inputs/settings produce the same serialized timeline.

The generator creates visual timeline data. The `audio.music` module probes a selected audio file through the existing FFprobe boundary and creates a deterministic `AudioTrack`. The CLI uses the probed music duration as the default target duration, supports trimming to a shorter target, and stores volume/fade settings in the timeline. Audio looping is not implemented. Future beat/onset analysis and lyric alignment belong behind separate optional adapters in the audio package; they should produce editable `SyncEvent` data rather than making render-time random or opaque decisions.

The `rendering.ffmpeg` module exposes `build_ffmpeg_command()` and `render_timeline()`. The builder validates contiguous visual items and source files, compiles image/video inputs into normalized streams, concatenates them, applies optional per-item fades from/to black without changing segment timing, and optionally maps one soundtrack with volume and fade filters. It deliberately rejects text overlays, multiple soundtracks, timeline gaps and unsupported audio placement. Source-video audio is never mapped. The execution layer runs FFmpeg with captured diagnostics and an optional timeout, probes the output, checks dimensions/duration/audio presence, and atomically replaces the final destination only after validation. The CLI exposes this through `aesthetic-studio render`.

## 6. Rendering pipeline

1. Validate project settings and source paths.
2. Resolve asset metadata and timeline references.
3. Build a deterministic render plan.
4. Prepare video segments and image frames/motion sequences.
5. Normalize visual streams to output dimensions and frame rate.
6. Apply transitions and text overlays.
7. Map the selected soundtrack and disable source audio unless explicitly requested.
8. Encode the final output.
9. Validate output existence, duration, streams and basic metadata.
10. Report progress, logs and actionable errors to the caller/GUI.

Long-running rendering should eventually run outside the GUI thread, with cancellation and progress reporting.

### Initial FFmpeg command-builder boundary

The initial implementation supports contiguous image/video sequences, `cover`/`contain`/`stretch` scaling, a single soundtrack beginning at zero, and MP4/H.264/AAC output. Rendering uses a temporary sibling file and validates it with FFprobe before replacing the destination. Existing outputs are protected unless overwrite is explicitly requested, and a failed replacement leaves the previous output intact. Unit tests mock the process/probe boundaries, so FFmpeg is not required in CI. Crossfades, text rendering, audio-driven event synchronization, gaps/overlaps, progress reporting and cancellation are not implemented yet. Visual fade-in/out durations are stored on each `TimelineItem`, default to zero for backward compatibility, and are validated so their combined duration does not exceed the item duration. Still-image motion is stored per item as `image_motion` (`static`, `zoom-in`, `zoom-out`, `pan-left`, `pan-right`, `pan-up` or `pan-down`); the generation setting also accepts `random`, which resolves to one of the six motion effects per image using the generation seed, so the saved timeline contains concrete reproducible modes. The default is static, and FFmpeg applies `zoompan` only to image inputs. Zoom motion interpolates between 1.0x and 1.22x across the actual image segment frame count. Directional pans use a fixed 1.22x framing and move the viewport horizontally or vertically across the available crop over the segment duration. Video clips are unaffected.

## 7. Repository and data policy

- Keep application source, tests, docs and small configuration examples in Git.
- Do not commit personal media libraries, licensed stock assets, large generated renders, caches, thumbnails or local project data.
- Use ignored local directories for temporary artifacts and generated output.
- Never overwrite source assets.
- Treat external FFmpeg/FFprobe executables as runtime dependencies and provide clear installation/version diagnostics.

## 8. Testing strategy

- Unit-test metadata normalization, duration selection, valid video in-points, media ratios, repeat avoidance and timeline duration calculations.
- Verify deterministic output for a fixed random seed.
- Test project serialization and validation.
- Test FFmpeg command construction independently from process execution.
- Add small integration tests using generated test media where practical.
- Keep speech-recognition and optional audio-analysis tests isolated so their absence does not break the core test suite.
