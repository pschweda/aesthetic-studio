"""Optional local speech-to-text transcription for soundtrack lyrics."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path


class LyricTranscriptionError(RuntimeError):
    """Raised when local lyric transcription cannot be completed."""


@lru_cache(maxsize=1)
def _load_whisper_model(model_size: str, device: str):
    """Keep one model resident so repeated transcription requests avoid reloading it."""
    try:
        import whisper
    except ImportError as exc:
        raise LyricTranscriptionError(
            'Local transcription requires the optional dependency. '
            'Install it with: python -m pip install -e ".[transcription]"'
        ) from exc

    try:
        return whisper.load_model(model_size, device=device)
    except Exception as exc:
        raise LyricTranscriptionError(str(exc)) from exc


def transcribe_audio(
    audio_path: str | Path,
    *,
    language_code: str | None = None,
    model_size: str = "base",
    device: str = "cpu",
) -> str:
    """Transcribe a soundtrack with the optional OpenAI Whisper package.

    The selected model is loaded once and kept resident for subsequent calls.
    Segment text is returned as separate lines so the user can correct phrase
    boundaries before importing and running word-level forced alignment.
    """
    source = Path(audio_path).expanduser()
    if not source.is_file():
        raise LyricTranscriptionError(f"Soundtrack does not exist: {source}")
    if model_size not in {"tiny", "base", "small", "medium"}:
        raise LyricTranscriptionError("Choose a Whisper model: tiny, base, small or medium.")
    if device not in {"cpu", "cuda"}:
        raise LyricTranscriptionError("Whisper device must be 'cpu' or 'cuda'.")

    model = _load_whisper_model(model_size, device)
    try:
        result = model.transcribe(
            str(source),
            task="transcribe",
            language=language_code or None,
            fp16=device == "cuda",
            verbose=False,
        )
    except Exception as exc:
        raise LyricTranscriptionError(str(exc)) from exc

    segments = result.get("segments", [])
    lines = [
        str(segment.get("text", "")).strip()
        for segment in segments
        if str(segment.get("text", "")).strip()
    ]
    if not lines:
        fallback = str(result.get("text", "")).strip()
        if fallback:
            lines = [line.strip() for line in fallback.splitlines() if line.strip()]
    if not lines:
        raise LyricTranscriptionError(
            "Whisper completed but did not detect any speech. Check the audio and try again."
        )
    return "\n".join(lines)
