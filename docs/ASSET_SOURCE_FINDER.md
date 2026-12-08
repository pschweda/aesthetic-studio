# Asset Source Finder

Asset Source Finder is a standalone desktop utility in the Aesthetic Studio repository. It accepts Pinterest Pin URLs and direct public media URLs, discovers available source variants, ranks candidates by measurable resolution, and downloads selected files into a separate local folder. It does not modify Aesthetic Studio projects or the existing media library.

## URL batch workflow

Multiple inputs can be pasted one per line and researched in a single run. Inputs are processed sequentially, with per-input progress and error isolation. A failed provider request for one input does not prevent later inputs in the batch from being processed.

## Local image folder workflow

The **Local image folder** tab scans a selected folder and, by default, its subfolders. Supported formats are JPG/JPEG, PNG, WebP, BMP, GIF, TIFF and TIF. The scanner validates each image, records its dimensions, file size, relative path and SHA-256 content identity, and displays a preview list. Unreadable images are reported individually without aborting the scan.

The queue manifest is stored separately from the original folder under:

```text
~/.aesthetic-studio/source-finder/queues/
```

On Windows, this resolves beneath the current user's home directory. The original images are not moved, renamed, edited or copied. A saved manifest can be loaded again, retaining per-image queue status and content identity. The manifest is written atomically to reduce the risk of corrupting it if the application is interrupted.

After scanning, choose **Search pending images with Google Lens** to process the queue sequentially. Each image is uploaded directly to SerpApi's Image API and searched using its temporary image ID. The original image is never changed. The app checkpoints the manifest after every image, so completed items are skipped when the queue is loaded again. Failed items are isolated and can be retried with **Retry failed images**.

## Launch

Install the GUI dependencies and the project in editable mode:

```powershell
python -m pip install -e ".[gui]"
asset-source-finder
```

The tool can also be launched with the repository's Python environment using:

```powershell
python -m aesthetic_studio.source_finder.app
```

On Windows, run `Launch-Local-Image-Research.bat` from the repository folder to
start directly in the **Local image folder** tab. The launcher prefers the repository's
`.venv` interpreter and installs the editable project plus GUI dependencies if they
are not already importable.

To open directly in the local image folder workflow (without switching tabs), use:

```powershell
asset-source-finder --local-folder
# or
python -m aesthetic_studio.source_finder.app --local-folder
```

## Providers and credentials

- **Pinterest API:** set `PINTEREST_ACCESS_TOKEN` or paste a token into the application. The token must have permission to read the requested Pin. The tool uses Pinterest's official API and does not scrape Pinterest pages or bypass access controls.
- **Google Lens via SerpApi:** set `SERPAPI_API_KEY` or paste a key into the application. URL research uses public image URLs; folder research uploads local image bytes to SerpApi. Local uploads are performed only after an explicit confirmation in the UI. SerpApi is a third-party paid service; its pricing, quotas and terms apply. Google Lens visual matches are leads, not proof that a result is the original photograph. See https://serpapi.com/image-api and https://serpapi.com/google-lens-api.
- **Direct media URLs:** direct public image, GIF or video URLs can be inspected without either provider. Pinterest CDN image paths can be tested with the `originals` variant, but it may not exist.

Pinterest's API access is subject to Pinterest's developer terms and granted scopes. Automated Pinterest scraping is deliberately excluded. See https://developers.pinterest.com/terms/ and https://developers.pinterest.com/docs/api/v5/.

## Current limitations

- Pinterest Pin metadata requires an authorized Pinterest API connection. A Pin URL alone cannot be scraped to extract media metadata.
- Google Lens reverse search accepts public image URLs and local files uploaded through SerpApi's Image API. Local uploads support JPG/JPEG, PNG and WebP up to 500 KB. Other formats are converted in memory; oversized images are recompressed/resized in memory. The original files remain untouched.
- SerpApi's uploaded image ID is temporary and the application performs the Lens query immediately after upload. The Image API upload is free; each Google Lens query consumes a SerpApi search credit. Review SerpApi's current pricing and limits before large batches.
- For a video Pin, the provider can only search a still-image preview if the API exposes one; a visual match does not establish that a video is identical.
- Candidate ranking currently uses reported pixel dimensions and an original-variant bonus. Actual dimensions, file size, duration, codec and visual similarity should be verified after download in a later validation pass.
- The downloader limits file size, rejects private/local network destinations and never overwrites existing files.

Downloads are saved under `.local/source-finder/downloads`. Review the original source and licence before using any media in a public or commercial video.
