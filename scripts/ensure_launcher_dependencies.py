"""Install launcher extras only when the local environment is out of date."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path


def project_fingerprint(project_root: Path) -> str:
    """Return a stable fingerprint of the dependency declaration."""
    return hashlib.sha256((project_root / "pyproject.toml").read_bytes()).hexdigest()


def installation_is_current(
    project_root: Path,
    marker_path: Path,
    module_locations: Mapping[str, str | None],
) -> bool:
    """Check dependency configuration, editable source location and required modules."""
    try:
        marker = json.loads(marker_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False

    root = project_root.resolve()
    expected_source = (root / "src" / "aesthetic_studio").resolve()
    installed_source = module_locations.get("aesthetic_studio")
    if installed_source is None:
        return False

    try:
        source_is_editable = Path(installed_source).resolve() == expected_source
    except (OSError, RuntimeError):
        source_is_editable = False

    required_modules = set(module_locations)
    return (
        marker.get("project_root") == str(root)
        and marker.get("pyproject_sha256") == project_fingerprint(root)
        and source_is_editable
        and all(module_locations.get(name) for name in required_modules)
    )


def _module_locations(module_names: Sequence[str]) -> dict[str, str | None]:
    locations: dict[str, str | None] = {}
    for name in module_names:
        try:
            spec = importlib.util.find_spec(name)
        except (ImportError, ValueError, ModuleNotFoundError):
            spec = None
        if spec is None:
            locations[name] = None
        elif name == "aesthetic_studio" and spec.submodule_search_locations:
            locations[name] = str(next(iter(spec.submodule_search_locations)))
        else:
            locations[name] = spec.origin
    return locations


def ensure_dependencies(extras: Sequence[str]) -> int:
    """Install requested extras once per dependency configuration and venv."""
    allowed = {"gui", "audio-analysis", "transcription", "lyric-alignment"}
    normalized = tuple(dict.fromkeys(extras))
    if not normalized or any(extra not in allowed for extra in normalized):
        print("[ERROR] Invalid launcher dependency extras.", file=sys.stderr)
        return 2

    project_root = Path(__file__).resolve().parents[1]
    environment_dir = project_root / ".venv"
    marker_name = ".aesthetic-studio-deps-" + "-".join(normalized) + ".json"
    marker_path = environment_dir / marker_name
    modules = ["aesthetic_studio", "PySide6"]
    if "audio-analysis" in normalized:
        modules.append("librosa")
    if "transcription" in normalized:
        modules.append("whisper")
    if "lyric-alignment" in normalized:
        modules.append("whisperx")

    locations = _module_locations(modules)
    if installation_is_current(project_root, marker_path, locations):
        print("[SETUP] Dependencies are current; skipping installation.")
        return 0

    extras_spec = ",".join(normalized)
    print(f"[SETUP] Installing/updating application dependencies: {extras_spec}")
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "-e",
            f".[{extras_spec}]",
        ],
        cwd=project_root,
        check=False,
    )
    if result.returncode:
        return result.returncode

    locations = _module_locations(modules)
    missing = [name for name, location in locations.items() if not location]
    if missing:
        print(
            "[ERROR] Installation completed, but these modules are unavailable: "
            + ", ".join(missing),
            file=sys.stderr,
        )
        return 1

    marker_path.write_text(
        json.dumps(
            {
                "project_root": str(project_root.resolve()),
                "pyproject_sha256": project_fingerprint(project_root),
                "extras": list(normalized),
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print("[SETUP] Dependency environment is ready.")
    return 0


if __name__ == "__main__":
    raise SystemExit(ensure_dependencies(sys.argv[1:]))
