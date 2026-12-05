# Aesthetic Studio

Aesthetic Studio is a planned local-first desktop application for creating music videos from mixed visual media, music and text.

It is designed to combine:
- Short randomized segments extracted from user-provided videos.
- Still photographs, illustrations and other image assets, optionally animated with slow zoom/pan effects.
- A configurable music track that determines the target video duration.
- Text overlays, title cards, imported lyrics and optional automatically transcribed subtitles.
- Reusable visual presets, preview, selective regeneration and export profiles.

The goal is to automate repetitive visual editing while preserving control over the final sequence.

## Project status

**Implementation stage: media ingestion (M1).** The first implementation slice can inspect image, video and audio files, normalize their metadata and persist discovered assets in a local JSON library. Thumbnail generation, preview proxies and the sequence generator are not implemented yet.

Start here:
- [Product roadmap](docs/ROADMAP.md)
- [Architecture overview](docs/ARCHITECTURE.md)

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
- Pillow for image handling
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
python -m pip install -e ".[dev,gui]"
```

FFmpeg/FFprobe must be installed and available on PATH for video and audio metadata extraction and rendering. Image metadata extraction uses Pillow and does not require FFmpeg.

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

## Repository policy

Do not commit personal media libraries, copyrighted stock assets, large generated renders, caches or local project data. Keep those files in local directories ignored by Git. Only use media that you have the rights to use, especially for public or commercial uploads.
