from __future__ import annotations

import json
from pathlib import Path

from scripts.ensure_launcher_dependencies import (
    installation_is_current,
    project_fingerprint,
)


def _project(tmp_path: Path) -> tuple[Path, Path, dict[str, str | None]]:
    root = tmp_path / "project"
    (root / "src" / "aesthetic_studio").mkdir(parents=True)
    (root / "pyproject.toml").write_text("[project]\nname='demo'\n", encoding="utf-8")
    marker = root / ".venv" / ".launcher-state.json"
    marker.parent.mkdir()
    marker.write_text(
        json.dumps(
            {
                "project_root": str(root.resolve()),
                "pyproject_sha256": project_fingerprint(root),
            }
        ),
        encoding="utf-8",
    )
    modules = {
        "aesthetic_studio": str(root / "src" / "aesthetic_studio"),
        "PySide6": "site-packages/PySide6/__init__.py",
        "librosa": "site-packages/librosa/__init__.py",
    }
    return root, marker, modules


def test_current_launcher_environment_skips_reinstallation(tmp_path: Path) -> None:
    root, marker, modules = _project(tmp_path)

    assert installation_is_current(root, marker, modules)


def test_dependency_declaration_change_triggers_reinstallation(tmp_path: Path) -> None:
    root, marker, modules = _project(tmp_path)
    (root / "pyproject.toml").write_text(
        "[project]\nname='demo'\nversion='2'\n", encoding="utf-8"
    )

    assert not installation_is_current(root, marker, modules)


def test_missing_optional_dependency_triggers_reinstallation(tmp_path: Path) -> None:
    root, marker, modules = _project(tmp_path)
    modules["librosa"] = None

    assert not installation_is_current(root, marker, modules)


def test_non_editable_package_installation_triggers_reinstallation(tmp_path: Path) -> None:
    root, marker, modules = _project(tmp_path)
    modules["aesthetic_studio"] = "site-packages/aesthetic_studio"

    assert not installation_is_current(root, marker, modules)


def test_moved_project_invalidates_environment_marker(tmp_path: Path) -> None:
    root, marker, modules = _project(tmp_path)
    marker_data = json.loads(marker.read_text(encoding="utf-8"))
    marker_data["project_root"] = str(tmp_path / "old-location")
    marker.write_text(json.dumps(marker_data), encoding="utf-8")

    assert not installation_is_current(root, marker, modules)
