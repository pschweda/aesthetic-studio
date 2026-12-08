"""Standalone Asset Source Finder desktop entry point."""

from __future__ import annotations

import os
import sys
from collections.abc import Sequence


def main(argv: Sequence[str] | None = None) -> int:
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError as exc:
        raise SystemExit(
            "Asset Source Finder requires PySide6. Install with "
            "'python -m pip install -e \".[gui]\"'."
        ) from exc

    from aesthetic_studio.source_finder.window import SourceFinderWindow

    application = QApplication(list(argv) if argv is not None else sys.argv)
    application.setApplicationName("Asset Source Finder")
    window = SourceFinderWindow(
        pinterest_token=os.environ.get("PINTEREST_ACCESS_TOKEN", ""),
        serpapi_key=os.environ.get("SERPAPI_API_KEY", ""),
    )
    window.show()
    return application.exec()


if __name__ == "__main__":
    raise SystemExit(main())
