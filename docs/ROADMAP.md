# Product Roadmap

## 1. Product vision
Aesthetic Studio is a local-first desktop application for producing music-led visual videos from a personal media library. It reduces repetitive editing work while retaining enough control to make the output intentional and aesthetically coherent.

The target workflow is a music creator producing visual backdrops, lyric videos, long-form YouTube videos and vertical short-form content.

### Core workflow
1. Import and organize source videos, photographs and illustrations.
2. Select a soundtrack and configure a generation profile.
3. Generate a mixed-media sequence with reproducible settings.
4. Review the sequence, refine clips and regenerate selected sections.
5. Add titles, text overlays and synchronized lyrics.
6. Preview and render the final video.

## 2. Current implementation status
The original MVP and most of the core creative workflow are implemented. The remaining work is concentrated in deeper media organization, more intentional visual sequencing, timeline usability, additional transitions/effects, and release engineering.

| Area | Status | Current position |
|---|---|---|
| M0 - Project foundation | Complete | Package structure, CLI, project documentation, automated tests and CI |
| M1 - Media ingestion | Core complete | Image/video/audio metadata, scanning, library persistence, thumbnails and lightweight validation |
| M2 - Sequence engine | Core complete | Deterministic mixed-media generation, duration and ratio controls, valid video in-points, reuse limits and selected-range regeneration |
| M3 - Audio integration | Complete | Soundtrack mapping, duration handling, volume and fades; source-video audio is muted |
| M4 - Rendering MVP | Core complete | FFmpeg MP4 rendering, normalization, hard cuts, fades through black, soundtrack mapping and output validation |
| M5 - Desktop GUI | Core workflow implemented | Project management, media browser, generation, render, preview and timeline interfaces |
| M6 - Text and lyrics | Core workflow implemented | Timed text layers, styling and animation, lyric import, optional word alignment, manual correction and word overlays |
| M7 - Visual polish | Partially complete | Still-image motion and audio-reactive visual responses; crossfades, broader effects and reusable effect profiles remain |
| M8 - Review and editing | Core workflow implemented | Clip selection, locking, replacement, reordering, timing edits, range regeneration, timeline navigation and preview synchronization |
| M9 - Optimization and distribution | Not complete | Performance, reliability, packaging, clean-machine installation and release process |
| M10 - Audio synchronization | Substantial implementation; refinement remains | Event model and editor, beat/onset analysis, lyric timing, RMS analysis and audio-driven visual responses |

“Complete” refers to the documented project scope at the current stage, not a claim that every possible enhancement is finished. Optional capabilities such as librosa analysis and WhisperX alignment remain optional dependencies.

## 3. Implemented capabilities

### Media library
- Scan folders and persist a media library with stable asset IDs and normalized metadata.
- Generate and cache image/video thumbnails.
- Filter the desktop library by visual media type, category and enabled/disabled status; combine these filters with one or more collection selections using any/all membership matching.
- Search filenames, paths, categories, tags and stored technical metadata with multi-term AND matching.
- Validate missing/empty files and detect selected metadata or file-size inconsistencies.
- Keep source media and generated output outside version control.
- User-managed tags and filename/tag search are available in the desktop browser.
- Persist named collections with stable IDs and asset membership; schema version 1 libraries migrate automatically when loaded.
- Set relative generation-selection weights per asset or apply one weight to multiple selected assets in the desktop browser; weights persist across rescans and influence seeded generation.
- Manage collections in the desktop browser: create, rename, delete, assign multiple selected assets and filter by collection.

Collection filtering supports explicit any/all membership matching across multiple selected collections in both the browser and generation source selection. Generation can be restricted by multiple collections and multiple tags simultaneously. Tag matching supports AND (all selected tags) and OR (any selected tag), and the collection filter intersects with the tag result. Visual metadata analysis is available through the `analyze-visuals` CLI command: average luminance, five dominant colors and a normalized eight-hue-plus-neutral distribution are stored on each asset. The analysis samples a representative midpoint frame for video and is versioned/cached. Preview proxies are not yet part of the complete library workflow. Validation is intentionally lightweight and does not fully decode every source file.

### Sequence generation and refinement
- Generate deterministic mixed-media timelines from enabled library assets, optionally restricted by multiple selected collections and multiple tags using any/all and AND/OR matching.
- Choose random valid in-points for video clips and independent duration ranges for images and videos.
- Configure target video share, no-repeat windows and optional per-asset reuse limits.
- Match the sequence to the requested duration, including final partial segments.
- Lock clips, replace individual items, reorder clips and regenerate selected ranges.
- Preserve locked items and project settings during supported regeneration operations.
Reusable generation profiles can be saved, applied and deleted from the generation panel; profile data is stored separately in a versioned local JSON file. Each media asset also has a persistent relative selection weight that influences seeded sequence generation.

### Audio and rendering
- Attach a soundtrack with source trimming, volume and fade metadata.
- Exclude source-video audio from the final soundtrack mix.
- Render normalized image/video sequences to MP4 through FFmpeg.
- Support cover, contain and stretch fit modes.
- Apply per-item fades through black without changing project duration.
- Validate rendered output with FFprobe and protect existing output files unless overwrite is explicit.
- Run rendering and preview playback in background workers and support cancellation.
True overlapping crossfades are supported through an optional project-level duration. Incoming clips use an additional source handle for the overlap, per-boundary transitions are shortened when a segment is too brief, and the final visual duration and soundtrack alignment remain unchanged.

### Image motion and audio-reactive visuals
- Apply opt-in Ken Burns zoom and directional pan to still images.
- Assign seeded random motion reproducibly.
- Analyze relative RMS energy and beat/onset events.
- Build visual emphasis cues and map them to image-motion curves.
- Apply audio-reactive motion and subtle color responses where supported.
- Expose audio-reactive rendering controls in the GUI.

### Text, lyrics and synchronization
- Create and edit multiple timed text overlays.
- Configure typography, position, opacity, alignment, outline, shadow and background boxes.
- Use title/caption presets and a live still-frame preview.
- Render fade, slide, scale and typewriter text animations.
- Import TXT and LRC lyric documents.
- Optionally align supplied lyric words with WhisperX and manually correct word timings.
- Generate editable word-synchronized text overlays.
- Store lyric documents in project files and preserve stable IDs.
- Analyze, inspect, correct and save reusable audio synchronization events.
Automatic word alignment is a timing aid, not transcription or verification of lyric correctness. Review remains necessary, particularly for rap, singing and processed vocals. The current beat/onset workflow should not be assumed to provide reliable downbeat identification.

### Desktop workflow and timeline
- Create, open and save projects.
- Browse the media library and configure generation.
- Render and play previews inside the application.
- Inspect visual clips, automatically stacked overlapping text/lyric overlays and soundtrack waveform on aligned timeline tracks.
- Zoom, fit, seek and follow the playback playhead.
- Reorder clips and adjust timing through supported table and graphical interactions.
- Respect clip locks during editing.
- Click a text/lyric block to seek the preview, open the Text tab and select the corresponding overlay.
The timeline is a focused sequence editor, not a full nonlinear video editor. Text overlay blocks are currently indicators; their content and timing are edited through the Text and Lyrics workflows.

## 4. Remaining roadmap and priorities
The following order is a proposed development sequence. Individual items should be broken into small, independently testable increments after inspecting the current implementation.

### Priority 1 - Complete and validate the editing workflow
- Improve selection and visual feedback across timeline tracks and editor panels.
- Review edge cases in clip dragging, duration changes, ripple behavior and locked boundaries.
- Improve visual clip readability when projects contain many short clips.
- Continue refining timeline readability and interaction for dense word-level overlays.

### Priority 2 - Improve media organization
- Extend filtering and search across collections and additional metadata fields.
- Extend generation source filters to support more advanced multi-tag rules. (Implemented: multiple checked tags with AND/OR matching and saved-profile support.)
- Keep organization metadata persistent and non-destructive.

### Priority 3 - Make generation more intentional
- Explore lightweight visual descriptors such as brightness, dominant color and color distribution. (Initial deterministic, versioned analysis and library persistence implemented; sequence-aware use remains.)
- Use those descriptors to support more coherent sequencing and avoid abrupt visual changes. (Implemented: optional seeded brightness/color-distribution-aware candidate weighting, project comparison and reproducible CLI weight sweeps.)
- Make any automated visual scoring explainable and optional; retain deterministic generation through explicit seeds.

### Priority 4 - Expand transitions and visual treatments
- Implement true overlapping crossfades while preserving exact project duration and soundtrack alignment. (Implemented: optional project-level crossfades with adaptive boundary durations.)
- Add configurable color adjustments, blur and grain. (Implemented: project-level brightness, contrast, saturation, gamma, Gaussian blur and temporal grain controls.)
- Evaluate light-leak overlays and additional restrained effects.
- Introduce reusable effect/style profiles.
- Consider parallax only after a practical layered-image workflow exists.

### Priority 5 - Refine audio synchronization
- Evaluate beat tracking and downbeat estimation against representative music.
- Improve transient/event classification and expose uncertainty where useful.
- Refine synchronization policies for cuts, transitions, motion and emphasis.
- Provide sensible intensity controls that avoid excessive visual changes.
- Continue to treat automatic analysis as editable guidance rather than ground truth.

### Priority 6 - Reliability, performance and distribution
- Test with larger and more diverse real-world media libraries and long projects.
- Profile memory, CPU and rendering performance before optimizing bottlenecks.
- Improve recovery and diagnostics for missing media, unsupported codecs, invalid project data and interrupted operations.
- Review project portability when media paths move between machines.
- Define supported Windows/Python/FFmpeg configurations.
- Build a packaged Windows application and test installation and launch on a clean environment.
- Document installation, optional dependencies, troubleshooting, backup and release procedures.

## 5. Deferred and out of scope
- Full professional nonlinear editing comparable to Premiere Pro or DaVinci Resolve.
- AI-generated video or image creation.
- Automatic scraping of arbitrary online media.
- Stock-media provider integrations before licensing, attribution and provider terms are addressed.
- Guaranteed-perfect automatic lyric transcription.
- Advanced semantic scene understanding or automatic aesthetic scoring.
- Cloud rendering, collaboration or account-based services.
- Parallax as a core requirement; it remains a possible later enhancement.

## 6. Engineering principles
- **Modular boundaries:** media ingestion, sequence generation, audio, text, rendering and GUI remain independently testable.
- **Timeline-first design:** generation produces a serializable project/timeline; rendering consumes it rather than making random decisions.
- **Determinism:** random generation accepts and records a seed.
- **Non-destructive workflow:** source files are never modified.
- **Explicit configuration:** durations, media ratios, output settings and effects use validated project data.
- **Graceful optional features:** speech alignment and advanced audio analysis are not required for basic generation or rendering.
- **Resource awareness:** avoid unnecessary full-resolution media loading; use efficient media operations.
- **Testability:** use synthetic fixtures and mocked external-process boundaries where practical.
- **Licensing awareness:** users are responsible for rights to imported media; future provider integrations must respect licensing and attribution requirements.

## 7. Definition of release readiness
- The documented core workflow works from library import through MP4 export.
- Representative projects can be saved, reopened and rendered without losing supported edits.
- Missing or moved source files and unsupported media produce actionable diagnostics.
- Rendering and preview cancellation leave project files and previous exports in a consistent state.
- Performance is acceptable for a documented, realistic project size.
- Installation and launch work on a clean supported Windows environment without requiring a development checkout.
- Optional dependencies are clearly separated from the basic installation.
- User documentation explains setup, media requirements, project handling, export settings and known limitations.
- Automated CI is green, and a manual end-to-end release checklist has been completed.
