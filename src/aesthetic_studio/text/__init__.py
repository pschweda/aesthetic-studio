"""Text overlays, lyrics and subtitle models."""

from aesthetic_studio.text.alignment import (
    LyricAlignmentDependencyError,
    LyricAlignmentError,
    align_lyrics_to_audio,
)
from aesthetic_studio.text.lyric_overlays import (
    LyricOverlayError,
    create_lyric_word_overlays,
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
    "LyricOverlayError",
    "LyricWord",
    "align_lyrics_to_audio",
    "create_lyric_word_overlays",
    "import_lyrics",
]
