# Aesthetic Studio

Aesthetic Studio is a local-first desktop application for creating music videos from mixed visual media, music and text.

It is designed to combine:
- Short randomized segments extracted from user-provided videos.
- Still photographs, illustrations and other image assets, optionally animated with slow zoom/pan effects.
- A configurable music track that determines the target video duration.
- Text overlays, title cards, imported lyrics and optional automatically transcribed subtitles.
- Reusable visual presets, preview, selective regeneration and export profiles.

The goal is to automate repetitive visual editing while preserving control over the final sequence.

## Project status

**Current state:** The CLI supports media scanning, validation and thumbnails; versioned timeline projects; deterministic mixed image/video generation with reuse limits; soundtrack integration; FFmpeg MP4 rendering; per-image zoom and pan motion; timeline inspection; clip replacement and locking; and selected-range regeneration that preserves locked clips. The current renderer supports hard cuts, fades through black, optional duration-preserving overlapping crossfades and text overlays. The initial PySide6 desktop shell now supports project creation and opening/saving timeline JSON files. Media browsing, generation controls, visual preview, lyric rendering and audio-driven synchronization remain planned.

Start here:
- [Product roadmap](docs/ROADMAP.md)
- [Architecture overview](docs/ARCHITECTURE.md)
- [Timeline project format](docs/TIMELINE_FORMAT.md)
- [Sequence generation](docs/SEQUENCE_GENERATION.md)
- [Desktop GUI](docs/GUI.md)
- [Hook variables and import formats](docs/HOOK_VARIABLES.md)
- [Asset Source Finder](docs/ASSET_SOURCE_FINDER.md)

## Planned workflow

1. Import and organize video, image and audio assets.
2. Select a music track and generation settings.
3. Generate a mixed-media timeline using randomized source selection and configurable durations.
4. Review the sequence, lock preferred items or regenerate selected sections.
5. Add titles, text overlays or synchronized lyrics/subtitles.
6. Render and export the final video.
7. Plan a weekly campaign and hand off release schedules to YouTube, Instagram and TikTok.
   See [serverless publishing workflow](docs/GUI.md#publishing-a-weekly-campaign-without-a-server).


## Technology direction

- Python 3.11+
- FFmpeg / FFprobe for media probing and rendering
- Pillow for image handling and image thumbnails
- PySide6 for the desktop interface
- pytest and Ruff for development quality
- Optional librosa for future beat/onset analysis and optional Whisper-based transcription and word alignment

FFmpeg/FFprobe will be external runtime dependencies. Optional analysis and transcription packages will not be required for the core video-generation workflow.

## Development setup

Create and activate a virtual environment, then install the development dependencies:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

FFmpeg/FFprobe must be installed and available on PATH for video/audio metadata extraction, video thumbnails and rendering. Image metadata extraction and image thumbnails use Pillow and do not require FFmpeg. The renderer executes FFmpeg, validates the resulting MP4 with FFprobe and writes to a temporary file before replacing the requested destination. Existing outputs are protected unless `--overwrite` is supplied.

Run the test suite:

```powershell
python -m pytest
```

Run lint checks:

```powershell
ruff check .
```

## Launch the desktop application

On Windows, double-click **Start Aesthetic Studio.bat** in the repository folder. The launcher creates the local Python 3.11 virtual environment if needed, verifies the GUI and audio-analysis dependencies, and starts the desktop application. Dependency installation runs only when the virtual environment is new, a required package is missing, the project has moved, or `pyproject.toml` has changed. Ordinary startups reuse the existing editable installation; application code updates are picked up automatically without reinstalling the package. The Asset Source Finder launcher uses the same check for its GUI dependency.

FFmpeg and FFprobe must be installed separately and available on PATH for media probing and rendering. The launcher warns if either executable is missing.

For manual setup, install the GUI and optional audio-analysis dependencies and launch the application:

```powershell
python -m pip install -e ".[gui,audio-analysis]"
aesthetic-studio-gui
```

## Scan a media folder

```powershell
aesthetic-studio scan "E:\Aesthetic\material"
```

By default, discovered asset records are saved to `.local/media-library.json`. This file is local application data and is ignored by Git. Use `--library` to choose another path or `--json` for machine-readable output.

## Generate a mixed-media sequence

After scanning your media folder, generate a 60-second timeline:

```powershell
aesthetic-studio generate --duration 60 --video-ratio 0.5 --seed 42
```

To use a music file as the soundtrack, its probed duration becomes the default sequence duration:

```powershell
aesthetic-studio generate --audio "E:\Aesthetic\music\YOUR_TRACK.mp3" --video-ratio 0.5 --seed 42
```

You can shorten the soundtrack-backed project and configure its volume and audio fades. Visual fades, optional overlapping crossfades and visual treatments can be configured independently:

```powershell
aesthetic-studio generate --audio "E:\\Aesthetic\\music\\YOUR_TRACK.mp3" --duration 120 --audio-volume 0.85 --audio-fade-in 2 --audio-fade-out 4 --visual-fade-in 0.25 --visual-fade-out 0.25 --transition-duration 0.35 --color-saturation 0.85 --blur 0.4 --grain 12
```

To align visual cuts with detected beats and percussive onsets in that same soundtrack, install the optional analysis dependency and enable synchronization:

```powershell
python -m pip install -e ".[audio-analysis]"
aesthetic-studio generate --audio "E:\\Aesthetic\\music\\YOUR_TRACK.mp3" --sync-to-audio --sync-interval 1.5 --sync-tolerance 0.18 --sync-min-gap 0.5 --video-ratio 0.5 --seed 42
```

Synchronization is opt-in. The analysis uses librosa and may take a little time for long tracks. The generator aligns visual segment boundaries to nearby detected events; if no event is close enough, it keeps the requested interval boundary. In synchronized mode, the regular image/video duration ranges are replaced by the planned sync intervals. This can produce segments outside the normal duration ranges. The CLI summary reports estimated tempo and detected event count.

The target duration cannot exceed the source music duration because audio looping is not implemented. Without `--audio`, `--duration` remains required. The generated project is saved to `.local/generated-sequence.json`. The ratio is the target share of timeline duration occupied by video, not the share of item count. The default video segment range is 0.5–2 seconds; the default image display range is 2–5 seconds.

Customize the generation:

```powershell
aesthetic-studio generate --duration 180 --video-ratio 0.8 --video-min 0.5 --video-max 1.8 --image-min 2 --image-max 4 --no-repeat-window 2 --seed 123 --output ".local/projects/test-mix.json"
```

A fixed seed and identical library/settings produce the same timeline. The final item is shortened when necessary to end exactly at the requested duration. Video in-points are constrained to the available source duration. The generator skips disabled, missing and unusable visual assets; it does not modify source files.

Useful options:

| Option | Default | Description |
|---|---:|---|
| `--duration` | required without audio | Target duration; defaults to music duration when `--audio` is provided |
| `--audio` | none | Audio file to attach as the soundtrack |
| `--audio-volume` | 1.0 | Soundtrack volume from 0 to 1 |
| `--audio-fade-in / --audio-fade-out` | 0 / 0 | Soundtrack fade durations in seconds |
| `--sync-to-audio` | off | Analyze the soundtrack and align visual cuts to detected beats/onsets; requires `--audio` and the `audio-analysis` extra |
| `--sync-interval` | 1.5 | Requested spacing between visual cuts, in seconds, when synchronization is enabled |
| `--sync-tolerance` | 0.15 | Maximum distance from a requested cut to a detected event for snapping, in seconds |
| `--sync-min-gap` | 0.25 | Minimum spacing between synchronized cuts, in seconds |
| `--visual-fade-in / --visual-fade-out` | 0 / 0 | Fade each image/video segment from/to black, in seconds; combined duration cannot exceed the segment |
| `--transition-duration` | 0 | Overlap adjacent visuals with a fade transition, in seconds; zero preserves hard cuts |
| `--color-brightness / --color-contrast / --color-saturation / --color-gamma` | 0 / 1 / 1 / 1 | Project-wide color adjustment; neutral values preserve source color |
| `--blur` | 0 | Gaussian blur sigma, 0–10; zero disables blur |
| `--grain` | 0 | Temporal film grain strength, 0–100; zero disables grain |
| `--video-ratio` | 0.5 | Target video share by duration, from 0 to 1 |
| `--video-min / --video-max` | 0.5 / 2.0 | Video segment duration range in seconds |
| `--image-min / --image-max` | 2.0 / 5.0 | Still-image display range in seconds |
| `--no-repeat-window` | 1 | Number of recent selections to avoid reusing |
| `--seed` | 0 | Reproducible random seed |
| `--width / --height` | 1920 / 1080 | Output frame dimensions stored in the timeline |
| `--frame-rate` | 30 | Output frame rate stored in the timeline |
| `--fit-mode` | cover | Image/video fit policy: cover, contain or stretch |
| `--output` | .local/generated-sequence.json | Destination project JSON |

Use `--json` to print a machine-readable generation summary.

## Inspect and refine a timeline

Inspect a generated project and its item timings:

```powershell
aesthetic-studio inspect ".local/generated-sequence.json"
```

Replace a visual item with another compatible asset from the media library. The asset ID is available in the library JSON or scan output:

```powershell
aesthetic-studio replace ".local/generated-sequence.json" --item 4 --asset-id YOUR_ASSET_ID
```

Lock selected items so they are retained during range regeneration:

```powershell
aesthetic-studio lock ".local/generated-sequence.json" --item 3
aesthetic-studio lock ".local/generated-sequence.json" --item 7
aesthetic-studio regenerate ".local/generated-sequence.json" --from-item 2 --to-item 9 --library ".local/media-library.json" --seed 42
```

Range boundaries are inclusive and one-based. Locked items remain fixed; unlocked gaps inside the selected range are regenerated. Editing commands write a separate project by default.

Render a saved timeline to MP4:

```powershell
aesthetic-studio render ".local/generated-sequence.json"
```

The default render destination is `.local/renders/<project-name>.mp4`. Existing output files are protected unless `--overwrite` is supplied.

## Analyze visual media descriptors

Calculate and persist average brightness, dominant colors and a normalized hue distribution for all visual assets in the media library:

```powershell
aesthetic-studio analyze-visuals
aesthetic-studio analyze-visuals --json
```

Still images are analyzed directly; videos are sampled at their midpoint using FFmpeg. Results are stored in the local media library and reused on subsequent runs. Use `--force` to recompute descriptors or `--ffmpeg` to specify the FFmpeg executable. Audio assets are skipped. The analysis is deterministic, uses downscaled frames and never modifies source media.

## Generate media thumbnails

```powershell
aesthetic-studio thumbnails
```

Thumbnails are stored in `.local/thumbnails`, separate from the original media. The default maximum dimensions are 320x320 pixels; aspect ratio is preserved. Existing non-empty thumbnails are reused. Use `--size 480x480 --force` to regenerate them.

## Validate the media library

```powershell
aesthetic-studio validate
aesthetic-studio validate --json
```

Missing or empty source files are errors. Changed file sizes and missing metadata are warnings. This is a lightweight check; it does not fully decode every media file or replace FFprobe/Pillow probing.

## Repository policy

Do not commit personal media libraries, copyrighted stock assets, large generated renders, caches or local project data. Keep those files in local directories ignored by Git. Only use media that you have the rights to use, especially for public or commercial uploads.

