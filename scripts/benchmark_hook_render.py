"""Compare the same saved project at full quality, isolating hook overhead.

Run from the repository root with its Python environment. No project, source
media or library files are changed; the three temporary MP4s are deleted.
"""

from __future__ import annotations

import argparse
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path

# Make this usable from the same checkout as the desktop launcher.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import aesthetic_studio.audio  # noqa: E402,F401
from aesthetic_studio.project.models import Timeline  # noqa: E402
from aesthetic_studio.rendering.ffmpeg import (  # noqa: E402
    FFmpegRenderError,
    render_timeline,
)
from aesthetic_studio.text.hooks import (  # noqa: E402
    HOOK_OVERLAY_PREFIX,
    HookLibrary,
    get_default_hook_library_path,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path, help="Saved project JSON")
    parser.add_argument("--hook-library", type=Path, default=None)
    parser.add_argument("--hook-text", help="Optional exact text instead of a seeded selected hook")
    parser.add_argument("--timeout", type=float, default=120, help="Seconds per comparison")
    parser.add_argument("--compatibility", action="store_true", help="Use one-worker hook mode")
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("--timeout must be positive")

    timeline = Timeline.load(args.project)
    library = HookLibrary.load(args.hook_library or get_default_hook_library_path())
    text = args.hook_text
    if text is None:
        library.enabled = True
        text = library.resolve_batch((42,))[0]
    if not text:
        parser.error("Select a hook in the library or supply --hook-text.")
    base = replace(
        timeline, text_overlays=[
            overlay for overlay in timeline.text_overlays
            if not overlay.overlay_id.startswith(HOOK_OVERLAY_PREFIX)
        ], hook_text_effect_layers=[],
    )
    static = replace(
        library,
        text_effect_layers=[],
        style=replace(
            library.style, animation_in="none", animation_out="none",
            fade_in_seconds=0, fade_out_seconds=0,
        ),
    )
    cases = (
        ("no hook", base),
        ("static hook, no group effects", static.apply(base, text)),
        ("configured hook", library.apply(base, text)),
    )
    print(
        f"{base.width}x{base.height}, {base.frame_rate:g} fps, "
        f"{len(base.items)} visual clips, {len(base.text_overlays)} lyric/text layers",
        flush=True,
    )
    print(
        "Hook effects: " + (", ".join(
            f"{effect.effect} ({effect.intensity:g}, radius {effect.radius:g})"
            for effect in library.text_effect_layers if effect.enabled
        ) or "none"),
        flush=True,
    )
    print("Hook animations:", library.style.animation_in, library.style.animation_out, flush=True)
    results = {}
    failed = False
    with tempfile.TemporaryDirectory(prefix="as_hook_benchmark_") as folder:
        for index, (name, project) in enumerate(cases):
            print(f"\n--- {name} ---", flush=True)
            start = time.monotonic()
            try:
                render_timeline(
                    project, Path(folder) / f"case-{index}.mp4",
                    timeout_seconds=args.timeout,
                    hook_compatibility=args.compatibility,
                    progress_callback=lambda status: print(status, flush=True),
                )
            except FFmpegRenderError as exc:
                failed = True
                results[name] = f"failed after {time.monotonic() - start:.2f} s: {exc}"
            else:
                results[name] = f"{time.monotonic() - start:.2f} s"
            print(f"{name}: {results[name]}", flush=True)
    print("\nSummary:", flush=True)
    for name, result in results.items():
        print(f"{name}: {result}", flush=True)
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
