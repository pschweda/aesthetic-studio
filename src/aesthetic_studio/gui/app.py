"""Desktop application entry point."""

from __future__ import annotations

import sys
from collections.abc import Sequence


def main(argv: Sequence[str] | None = None) -> int:
    """Launch the PySide6 desktop application."""
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError as exc:
        raise SystemExit(
            "The desktop interface requires PySide6. Install it with "
            "'python -m pip install -e \".[gui]\"'."
        ) from exc

    from aesthetic_studio.gui.main_window import MainWindow

    application = QApplication(list(argv) if argv is not None else sys.argv)
    from aesthetic_studio.gui.wheel_behavior import FocusOnlyWheelFilter

    wheel_filter = FocusOnlyWheelFilter(application)
    application.installEventFilter(wheel_filter)
    application.setApplicationName("Aesthetic Studio")
    window = MainWindow()
    window.show()
    return application.exec()


if __name__ == "__main__":
    raise SystemExit(main())
