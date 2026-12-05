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

**Implementation stage: M2.1 timeline domain foundation.** The application can scan image, video and audio files, persist normalized metadata, generate JPEG preview thumbnails, validate library records, and represent a video project as a validated, versioned timeline with JSON file persistence. Automatic sequence generation, rendering and the desktop interface are not implemented yet.

Start here:
- [Product roadmap](docs/ROADMAP.md)
- [Architecture overview](docs/ARCHITECTURE.md)
- [Timeline project format](docs/TIMELINE_FORMAT.md)

## Planned workflow

1. Import and organize video, image and audio assets.
2. Select a music track and generation settings.
3. Generate a mixed-media timeline using randomized source selection and configurable durations.
4. Review the sequence, lock preferred items or regenerate selected sections.
5. Add titles, text overlays or synchronized lyrics/subtitles.
6. Render and export the final video.

## Technology direction

- Python 3.11+
- FFmpeg / FFprobe for media probing and rendering
- Pillow for image handling and image thumbnails
- PySide6 for the desktop interface
- pytest and Ruff for development quality
- Optional librosa for audio analysis and optional Whisper-based transcription

FFmpeg/FFprobe will be external runtime dependencies. Optional analysis and transcription packages will not be required for the core video-generation workflow.

## Development setup

Create and activate a virtual environment, then install the development dependencies:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

FFmpeg/FFprobe must be installed and available on PATH for video/audio metadata extraction, video thumbnails and rendering. Image metadata extraction and image thumbnails use Pillow and do not require FFmpeg.

Run the test suite:

```powershell
python -m pytest
```

Run lint checks:

```powershell
ruff check .
```

## Scan a media folder

After installing the project in editable mode, scan a folder recursively:

```powershell
aesthetic-studio scan "D:\Media\Aesthetic"
```

By default, discovered asset records are saved to `.local/media-library.json`. This file is local application data and is ignored by Git.

To choose another library path or receive machine-readable output:

```powershell
aesthetic-studio scan "D:\Media\Aesthetic" --library ".local/my-library.json" --json
```

Supported initial formats:
- Images: BMP, JPEG, PNG, TIFF and WebP.
- Video: AVI, M4V, MKV, MOV, MP4, MPEG and WebM.
- Audio: AAC, FLAC, M4A, MP3, OGG, Opus and WAV.

Unsupported file types are ignored. Supported files that cannot be read are reported without stopping the rest of the scan.

## Generate media thumbnails

Generate cached JPEG thumbnails for all image and video assets in the library:

```powershell
aesthetic-studio thumbnails
```

Thumbnails are stored in `.local/thumbnails`, separate from the original media. The default maximum dimensions are 320x320 pixels; aspect ratio is preserved. Existing non-empty thumbnails are reused. To regenerate them:

```powershell
aesthetic-studio thumbnails --size 480x480 --force
```

Audio assets are skipped because they do not have visual thumbnails. Use `--library`, `--output-dir` and `--json` to customize the library, cache location and output.

## Validate the media library

Check that source files still exist and that basic stored metadata is consistent:

```powershell
aesthetic-studio validate
aesthetic-studio validate --json
```

Missing or empty source files are errors. Changed file sizes and missing metadata are warnings. This is a lightweight check; it does not fully decode every media file or replace FFprobe/Pillow probing.

## Repository policy

Do not commit personal media libraries, copyrighted stock assets, large generated renders, caches or local project data. Keep those files in local directories ignored by Git. Only use media that you have the rights to use, especially for public or commercial uploads.
