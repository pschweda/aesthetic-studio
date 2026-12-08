# Asset Source Finder

Asset Source Finder is a standalone desktop utility in the Aesthetic Studio repository. It accepts Pinterest Pin URLs and direct media URLs, discovers available source variants, ranks candidates by measurable resolution, and downloads selected files into a separate local folder. It does not modify Aesthetic Studio projects or the existing media library.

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

## Providers and credentials

- **Pinterest API:** set `PINTEREST_ACCESS_TOKEN` or paste a token into the application. The token must have permission to read the requested Pin. The tool uses Pinterest's official API and does not scrape Pinterest pages or bypass access controls.
- **Google Lens via SerpApi:** set `SERPAPI_API_KEY` or paste a key into the application. SerpApi is a third-party paid service; its pricing, quotas and terms apply. Google Lens visual matches are leads, not proof that a result is the original photograph.
- **Direct media URLs:** direct public image, GIF or video URLs can be inspected without either provider. Pinterest CDN image paths can be tested with the `originals` variant, but it may not exist.

Pinterest's API access is subject to Pinterest's developer terms and granted scopes. Automated Pinterest scraping is deliberately excluded. See https://developers.pinterest.com/terms/ and https://developers.pinterest.com/docs/api/v5/.

## Current limitations

- Pinterest Pin metadata requires an authorized API token. A Pin URL alone cannot be scraped to extract media metadata.
- Google Lens reverse search is currently image-based. For a video Pin, the provider can only search a still-image preview if the API exposes one; a visual match does not establish that a video is identical.
- Video source-page extraction and animated-GIF frame matching are planned follow-ups. Direct video and GIF candidates can be downloaded when their media URLs are available.
- Candidate ranking currently uses reported pixel dimensions and an original-variant bonus. Actual dimensions, file size, duration, codec and visual similarity should be verified after download in a later validation pass.
- The downloader limits file size, rejects private/local network destinations and never overwrites existing files.

Downloads are saved under `.local/source-finder/downloads`. Review the original source and licence before using any media in a public or commercial video.
