"""Text overlays, lyrics and subtitle models."""

from aesthetic_studio.text.alignment import (
    LyricAlignmentDependencyError,
    LyricAlignmentError,
    align_lyrics_to_audio,
)

from aesthetic_studio.text.lyrics import (
    LyricDocument,
    LyricImportError,
    LyricLine,
    LyricWord,
    import_lyrics,
)

__all__ = [
    "LyricAlignmentDependencyError",
    "LyricAlignmentError",
    "LyricDocument",
    "LyricImportError",
    "LyricLine",
    "LyricWord",
    "align_lyrics_to_audio",
    "import_lyrics",
]
