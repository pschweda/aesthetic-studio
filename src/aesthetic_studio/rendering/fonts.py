"""Cross-platform font-file lookup for reliable FFmpeg drawtext rendering."""

from __future__ import annotations

import os
import subprocess
import sys
from functools import lru_cache
from pathlib import Path


def _windows_font_file(family: str | None) -> Path | None:
    try:
        import winreg
    except ImportError:
        return None

    import os

    font_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    requested = (family or "Arial").casefold().strip()
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(
                hive,
                r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts",
            ) as key:
                index = 0
                while True:
                    try:
                        label, filename, _ = winreg.EnumValue(key, index)
                    except OSError:
                        break
                    index += 1
                    base_label = label.split(" (", 1)[0].casefold()
                    if requested and base_label != requested:
                        continue
                    candidate = Path(filename)
                    if not candidate.is_absolute():
                        candidate = font_dir / candidate
                    if candidate.is_file():
                        return candidate
        except OSError:
            continue

    for filename in (
        "arial.ttf",
        "segoeui.ttf",
        "tahoma.ttf",
        "calibri.ttf",
        "verdana.ttf",
    ):
        candidate = font_dir / filename
        if candidate.is_file():
            return candidate
    return None


@lru_cache(maxsize=128)
def resolve_font_file(family: str | None = None) -> str | None:
    """Resolve an installed font family to a concrete file path.

    FFmpeg's drawtext font lookup depends on fontconfig and is unreliable in
    common Windows builds. Passing fontfile makes exports deterministic.
    """
    if sys.platform == "win32":
        result = _windows_font_file(family)
        return str(result) if result is not None else None

    requested = family.strip() if family else "sans-serif"
    try:
        result = subprocess.run(
            ["fc-match", "-f", "%{file}", requested],
            check=False,
            capture_output=True,
            text=True,
            timeout=3,
        )
        candidate = Path(result.stdout.strip()) if result.stdout.strip() else None
        if candidate is not None and candidate.is_file():
            return str(candidate)
    except (OSError, subprocess.SubprocessError):
        pass

    fallback_paths = (
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf"),
        Path("/System/Library/Fonts/Supplemental/Arial.ttf"),
        Path("/Library/Fonts/Arial.ttf"),
    )
    for candidate in fallback_paths:
        if candidate.is_file():
            return str(candidate)
    return None


def prepare_fontconfig_environment(
    config_directory: Path,
    *,
    platform: str | None = None,
    environment: dict[str, str] | None = None,
) -> dict[str, str] | None:
    """Create a minimal writable Fontconfig configuration for Windows FFmpeg.

    Windows FFmpeg builds with drawtext may initialize Fontconfig even when
    every overlay supplies an explicit fontfile. Portable builds often omit
    the default fonts.conf, so provide the Windows Fonts directory and a
    per-render writable cache rather than relying on machine-wide setup.
    """
    target_platform = sys.platform if platform is None else platform
    if target_platform != "win32":
        return None

    result_environment = dict(os.environ if environment is None else environment)
    windows_directory = Path(result_environment.get("WINDIR", r"C:\Windows"))
    fonts_directory = windows_directory / "Fonts"
    cache_directory = config_directory / "cache"
    cache_directory.mkdir(parents=True, exist_ok=True)
    config_directory.mkdir(parents=True, exist_ok=True)

    from xml.sax.saxutils import escape

    def xml_path(path: Path) -> str:
        return escape(path.resolve().as_posix())

    config_path = config_directory / "fonts.conf"
    config_path.write_text(
        '<?xml version="1.0"?>\n'
        '<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">\n'
        "<fontconfig>\n"
        f"  <dir>{xml_path(fonts_directory)}</dir>\n"
        f"  <cachedir>{xml_path(cache_directory)}</cachedir>\n"
        "</fontconfig>\n",
        encoding="utf-8",
    )
    result_environment["FONTCONFIG_FILE"] = str(config_path.resolve())
    result_environment["FONTCONFIG_PATH"] = str(config_directory.resolve())
    return result_environment
