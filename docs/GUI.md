# Desktop GUI

The desktop interface is an optional PySide6 application. Install it from the repository root:

```powershell
python -m pip install -e ".[gui]"
```

Launch it with:

```powershell
aesthetic-studio-gui
```

The application supports creating, opening and saving the existing versioned timeline JSON format. The main workspace also includes a media library browser:

- By default it reads `.local/media-library.json` relative to the application's working directory.
- Use **Choose library…** to select another media-library JSON file.
- Use **Refresh** after scanning or updating the library.
- Filter the view to all visual assets, images or videos.
- Cached JPEG previews are read from `.local/thumbnails`; missing thumbnails do not prevent an asset from appearing.
- Each tile shows the source filename, media type, dimensions, duration, file size and enabled state.

To populate the default library, run the existing CLI commands from the repository directory:

```powershell
aesthetic-studio scan "E:\Aesthetic\material"
aesthetic-studio thumbnails
```

PySide6 is an optional dependency; installing or using the CLI does not require the GUI extra. Generation settings, preview/render controls and timeline editing will be added in later slices.
