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

PySide6 is an optional dependency; installing or using the CLI does not require the GUI extra. Preview/render controls and timeline editing will be added in later slices.


## Generation settings

The **Generate** tab exposes the existing deterministic sequence generator:

- Select an optional soundtrack. The file picker starts in `E:\\Aesthetic\\music`; when a track is selected, its full duration is used unless a target duration is entered.
- Set the target video share, separate video/image duration ranges, image motion and fit mode.
- Configure the random seed, no-repeat window and optional per-asset reuse cap (zero means unlimited).
- Configure music volume and audio fades, plus visual fades applied to generated items.
- Set the project name and output timeline JSON path.

Generation reads the media library selected in the **Media library** tab and writes a normal versioned timeline project. The generated timeline becomes the active project in the main window. This step does not render an MP4; use the existing CLI render command until GUI render controls are implemented.
