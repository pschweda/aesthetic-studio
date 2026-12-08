"""Standalone Asset Source Finder desktop entry point."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence


def parse_launch_arguments(argv: Sequence[str] | None = None) -> tuple[bool, list[str]]:
    """Return whether to open the local-folder tab and arguments for Qt."""
    arguments = list(sys.argv if argv is None else argv)
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument(
        "--local-folder",
        action="store_true",
        help="Open directly in the local image folder workflow.",
    )
    options, qt_arguments = parser.parse_known_args(arguments[1:])
    return options.local_folder, [arguments[0], *qt_arguments]


def main(argv: Sequence[str] | None = None) -> int:
    local_folder, qt_arguments = parse_launch_arguments(argv)
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError as exc:
        raise SystemExit(
            "Asset Source Finder requires PySide6. Install with "
            "Run: python -m pip install -e .[gui]"
        ) from exc

    from aesthetic_studio.source_finder.window import SourceFinderWindow

    application = QApplication(qt_arguments)
    application.setApplicationName("Asset Source Finder")
    window = SourceFinderWindow(
        pinterest_token=os.environ.get("PINTEREST_ACCESS_TOKEN", ""),
        serpapi_key=os.environ.get("SERPAPI_API_KEY", ""),
        initial_tab="folder" if local_folder else "url",
    )
    window.show()
    return application.exec()


if __name__ == "__main__":
    raise SystemExit(main())
