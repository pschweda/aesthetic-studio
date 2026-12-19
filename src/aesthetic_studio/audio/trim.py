"""Non-destructive, persistent soundtrack snippet creation."""

from __future__ import annotations

import hashlib
import math
import shutil
import subprocess
import tempfile
from pathlib import Path


def materialize_trim(
    source: str | Path, start: float, length: float,
    cache_dir: str | Path = ".local/music-trims",
) -> Path:
    """Create an accurate PCM WAV snippet; never modify the original soundtrack."""
    if not math.isfinite(start) or not math.isfinite(length) or start < 0 or length <= 0:
        raise ValueError("Choose a valid positive snippet duration and non-negative start.")
    source = Path(source).expanduser().resolve(strict=True)
    stat = source.stat()
    key = hashlib.sha256(
        f"{source}|{stat.st_size}|{stat.st_mtime_ns}|{start:.3f}|{length:.3f}".encode()
    ).hexdigest()[:24]
    directory = Path(cache_dir).expanduser().resolve()
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / f"{key}.wav"
    if destination.is_file() and destination.stat().st_size > 44:
        return destination
    executable = shutil.which("ffmpeg")
    if executable is None:
        raise RuntimeError("FFmpeg is required to confirm a soundtrack snippet.")
    with tempfile.NamedTemporaryFile(suffix=".wav", dir=directory, delete=False) as handle:
        temporary = Path(handle.name)
    try:
        completed = subprocess.run(
            [executable, "-nostdin", "-v", "error", "-ss", f"{start:.3f}", "-i",
             str(source), "-t", f"{length:.3f}", "-map", "0:a:0", "-vn",
             "-c:a", "pcm_s24le", "-y", str(temporary)],
            capture_output=True, text=True, timeout=180, check=False,
        )
        if completed.returncode or temporary.stat().st_size <= 44:
            raise RuntimeError(completed.stderr.strip() or "FFmpeg produced no audio.")
        temporary.replace(destination)
        return destination
    finally:
        temporary.unlink(missing_ok=True)
