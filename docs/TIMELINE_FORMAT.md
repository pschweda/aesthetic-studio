# Timeline project format

Aesthetic Studio stores the editable composition as a versioned JSON document. The project file describes source references and timeline decisions; it does not contain copies of the media files.

## Python API

The initial domain API is available from `aesthetic_studio.project`:

- `Timeline`: project identity, output dimensions, frame rate and timeline elements.
- `TimelineItem`: one image or video source placed at a timeline position.
- `AudioTrack`: a soundtrack segment with source trim, volume and fades.
- `TextOverlay`: timed text with normalized position, typography, optional outline/shadow and optional background-box styling.
- `TimelineValidationError`: invalid or unsupported timeline data.
- `TimelineFileError`: project file read/write failure.

A project can be created, saved and reopened:

```python
from aesthetic_studio.project import Timeline, TimelineItem, TimelineItemKind

timeline = Timeline(
    name="Night Drive",
    width=1920,
    height=1080,
    items=[
        TimelineItem(
            source_path="E:/Aesthetic/material/clip.mp4",
            kind=TimelineItemKind.VIDEO,
            start_seconds=0.0,
            duration_seconds=1.5,
            source_in_seconds=3.0,
        )
    ],
)

timeline.save(".local/projects/night-drive.json")
reopened = Timeline.load(".local/projects/night-drive.json")
```

## Document structure

The root document contains a schema version, stable project ID, name, output settings, visual items, audio tracks, text overlays and an optional lyric document.

```json
{
  "schema_version": 2,
  "project_id": "project-uuid",
  "name": "Night Drive",
  "settings": {
    "width": 1920,
    "height": 1080,
    "frame_rate": 30.0,
    "transition_duration_seconds": 0.0,
    "color_brightness": 0.0,
    "color_contrast": 1.0,
    "color_saturation": 1.0,
    "color_gamma": 1.0,
    "blur_sigma": 0.0,
    "grain_strength": 0.0,
    "audio_reactive_motion": false,
    "audio_reactive_color": false,
    "audio_reactive_strength": 1.0,
    "audio_reactive_sensitivity": 1.0,
    "audio_reactive_sync_mode": "energy",
    "audio_reactive_brightness": 0.08,
    "audio_reactive_saturation": 0.2
  },
  "items": [
    {
      "source_path": "media/clip.mp4",
      "kind": "video",
      "start_seconds": 0.0,
      "duration_seconds": 1.5,
      "asset_id": null,
      "source_in_seconds": 3.0,
      "item_id": "item-uuid",
      "locked": false,
      "fit_mode": "cover"
    }
  ],
  "audio_tracks": [
    {
      "source_path": "audio/night-drive.mp3",
      "start_seconds": 0.0,
      "duration_seconds": 180.0,
      "source_in_seconds": 0.0,
      "track_id": "audio-track-uuid",
      "volume": 1.0,
      "fade_in_seconds": 0.0,
      "fade_out_seconds": 0.0
    }
  ],
  "text_overlays": [],
  "lyrics": null
}
```

## Timing and validation rules

- All timeline times are expressed in seconds.
- Timeline start positions and source in-points must be zero or greater.
- Timeline item, audio track and text overlay durations must be greater than zero.
- Image items cannot specify a source in-point; video items can.
- Audio volume and text opacity use normalized values from 0.0 to 1.0.
- Audio fades must be non-negative and their combined duration cannot exceed the audio track duration.
- A soundtrack track references its original source file; a shorter timeline duration trims the source from its in-point. The initial CLI does not loop music when the target duration exceeds the source duration.
- Text positions use normalized frame coordinates: (0, 0) is top-left and (1, 1) is bottom-right. Text overlays are rendered with FFmpeg `drawtext`; `x` and `y` identify the text anchor position, with horizontal alignment applied around the x coordinate. The renderer supports font family, font size, color and opacity, plus optional outline, shadow and background-box settings. All optional styling is disabled by default.
- Text alignment is `left`, `center` or `right`.
- Text fade-in and fade-out durations are non-negative seconds and their sum cannot exceed the overlay duration. Both default to zero, so older project files render as before. FFmpeg applies opacity animation only when at least one fade duration is non-zero.
- Text entrance and exit animations accept `none`, `slide-left`, `slide-right`, `slide-up`, `slide-down` or `scale`; entrance animations also accept `typewriter`. Animation durations default to 0.5 seconds and cannot exceed the overlay duration when enabled. Slide distance defaults to 120 pixels and is constrained to 1–1000 pixels. Typewriter progressively reveals characters over the entrance duration and is limited to 200 characters per layer. Missing fields in older project files use neutral `none` modes.
- Text outline width is an integer from 0 to 20 pixels; zero disables the outline. Shadow offsets are integers from 0 to 50 pixels; both zero disables the shadow. A background box is controlled by `box_enabled`, with opacity from 0.0 to 1.0 and padding from 0 to 100 pixels. Missing styling fields in older project files use neutral defaults.
- Image fit mode is `cover`, `contain` or `stretch`.
- `transition_duration_seconds` is an optional project-level maximum crossfade duration between adjacent visual items. It defaults to zero for older projects. Each boundary is capped at half the duration of its adjacent items, so short segments do not collapse and total project duration remains unchanged.
- Audio-reactive render settings are stored with the project: motion and color modulation enable flags, response strength (0–2), sensitivity (0.25–3), sync source (`energy`, `combined` or `events`), maximum brightness (0–0.2) and maximum saturation increase (0–1). Missing fields in older projects use disabled effects and the previous render-panel defaults. The Render tab edits these project settings; save the project to retain changes. Generation profiles also preserve these values for reuse.\n- Project-wide visual treatments are optional: `color_brightness` (-1 to 1, neutral 0), `color_contrast` (0 to 2, neutral 1), `color_saturation` (0 to 3, neutral 1), `color_gamma` (0.1 to 10, neutral 1), `blur_sigma` (0 to 10, neutral 0) and `grain_strength` (0 to 100, neutral 0). The renderer applies color adjustment, Gaussian blur and temporal grain to every visual item. Missing fields in older project files use neutral values.
- Still-image motion is `static`, `zoom-in`, `zoom-out`, `pan-left`, `pan-right`, `pan-up` or `pan-down`; it defaults to `static` for older project files and is not valid for video items. The generation CLI also accepts `random`, which resolves to a concrete per-image motion mode using the generation seed.
- Element IDs must be unique within a timeline.
- The derived timeline duration is the latest end time of any visual, audio or text element.
- The current schema version is 2. Version 1 projects remain loadable and are upgraded in memory; saving them writes version 2. Unknown schema versions are rejected rather than silently interpreted.
- `lyrics` is either `null` or a lyric document containing its stable document ID, source format, import offset, ordered lines and ordered words. Each line and word retains a stable ID, original text and optional start/end timestamps. Missing timestamps remain `null`; line timestamps are not expanded into guessed word timings.

Source paths are stored as supplied. Relative paths are allowed, but path resolution and project portability policies will be handled in a later project-management slice. The timeline model does not probe media or guarantee that a referenced source file exists; those checks belong to the media validation and future project validation layers.

## Embedded lyric document

A project may embed one optional lyric document in its `lyrics` field. This keeps imported lyrics and word-level alignment alongside the visual project when it is saved, reopened, edited or regenerated. The lyric document retains source order, source format, import offset, stable line/word IDs and any available phrase/word timestamps. Unavailable timestamps remain unset.

The same lyric document model can also be used independently through `aesthetic_studio.text.lyrics`. No WhisperX or other optional analysis dependency is required to load or save project lyrics.

## Audio synchronization analysis documents

Audio timing analysis is stored separately from the visual timeline as a versioned JSON document. This keeps beat/lyric event data reusable across multiple generated projects and allows corrections without modifying the soundtrack track or rerunning analysis.

The public API is available from `aesthetic_studio.audio`:

- `SyncEvent`: one timestamped beat, downbeat, onset, lyric word or lyric phrase.
- `SyncEventType`: supported event categories.
- `SyncEventSource`: `detected`, `imported` or `manual` provenance.
- `AudioAnalysis`: source audio path/duration, optional tempo, analysis method and ordered event records.
- `AudioAnalysisValidationError` and `AudioAnalysisFileError`: validation and persistence errors.

Example:

```python
from aesthetic_studio.audio import AudioAnalysis, SyncEvent, SyncEventType

analysis = AudioAnalysis(
    source_path="E:/Aesthetic/music/demo.mp3",
    duration_seconds=180.0,
    tempo_bpm=92.0,
    analysis_method="manual",
    events=[
        SyncEvent(time_seconds=0.65, event_type=SyncEventType.DOWNBEAT),
        SyncEvent(
            time_seconds=2.1,
            event_type=SyncEventType.LYRIC_WORD,
            label="hello",
        ),
    ],
)
analysis.save(".local/analysis/demo-sync.json")
reopened = AudioAnalysis.load(".local/analysis/demo-sync.json")
```

All event timestamps are seconds from the beginning of the source audio and must fall within its duration. Strength and confidence use normalized values from 0.0 to 1.0. Lyric-word and lyric-phrase events require a non-empty label. Event IDs are unique within an analysis document. The document currently defines the shared data contract; beat detection, lyric alignment, synchronization policies and GUI correction are subsequent slices. No optional analysis package is required to create, load or edit these records.
