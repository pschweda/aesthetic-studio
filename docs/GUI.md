# Desktop GUI

The desktop interface is an optional PySide6 application. Install it from the repository root:

```powershell
python -m pip install -e ".[gui]"
```

Launch it with:

```powershell
aesthetic-studio-gui
```

The initial application shell supports creating an empty project and opening/saving the existing versioned timeline JSON format. The File menu provides New, Open, Save, Save As and Exit actions. Unsaved-change confirmation is included.

This first GUI slice intentionally does not duplicate the CLI's media and generation features yet. The next slices will add media-library browsing, generation settings, preview/render controls and timeline editing. The command-line interface remains available.

PySide6 is an optional dependency; installing or using the CLI does not require the GUI extra.
