"""Serverless YouTube advance scheduling; OAuth tokens live only in memory."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from aesthetic_studio.publishing import PublicationPost, PublicationQueue, validate_future

# Required by videos.update; also authorizes uploads and own-channel reads.
SCOPES = ("https://www.googleapis.com/auth/youtube.force-ssl",)


def connect_youtube(client_json: str):
    """Use Google's desktop OAuth flow, with no persistent token or hosted server."""
    try:
        import google_auth_httplib2
        import httplib2
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build
    except ImportError as exc:
        raise RuntimeError(
            'Install the optional publishing libraries: pip install -e ".[publishing]"'
        ) from exc
    flow = InstalledAppFlow.from_client_secrets_file(client_json, SCOPES)
    if flow.client_type != "installed":
        raise ValueError("Choose an OAuth Desktop app credentials JSON file.")
    credentials = flow.run_local_server(
        host="127.0.0.1", port=0, open_browser=True, timeout_seconds=180,
        prompt="select_account",
    )
    service = build(
        "youtube", "v3",
        http=google_auth_httplib2.AuthorizedHttp(credentials, http=httplib2.Http(timeout=60)),
        cache_discovery=False,
    )
    result = service.channels().list(part="snippet", mine=True).execute()
    channels = result.get("items", [])
    if len(channels) != 1:
        raise ValueError("Authorize exactly one YouTube channel.")
    channel = channels[0]
    return service, channel["id"], channel["snippet"]["title"]


def youtube_title(post: PublicationPost, title_prefix: str = "") -> str:
    first_line = next((line.strip() for line in post.caption.splitlines() if line.strip()), "")
    title = " ".join(part for part in (title_prefix.strip(), first_line or post.campaign) if part)
    return title.replace("<", "").replace(">", "")[:100].strip() or "Music video"


def validate_youtube_post(post: PublicationPost) -> None:
    if post.platform != "YouTube":
        raise ValueError("Only YouTube posts can use this uploader.")
    if post.status not in {"queued", "private_uploaded"}:
        raise ValueError("Inspect the existing upload or confirmation before retrying.")
    validate_future(post)
    if post.status == "queued":
        path = Path(post.video)
        if not path.is_file() or path.suffix.lower() not in {".mp4", ".mov"}:
            raise ValueError(f"Missing or unsupported video: {path.name}")
        if path.stat().st_size == 0:
            raise ValueError(f"Empty video: {path.name}")
    if len(post.caption.encode("utf-8")) > 5000 or any(c in post.caption for c in "<>"):
        raise ValueError("YouTube descriptions must be at most 5,000 bytes without angle brackets.")


def _same_time(value: str, post: PublicationPost) -> bool:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(
            UTC
        ) == post.scheduled_at
    except (ValueError, AttributeError):
        return False


def schedule_youtube_post(
    queue: PublicationQueue, post_id: str, service, channel_id: str, *,
    made_for_kids: bool, synthetic_media: bool, paid_promotion: bool,
    title_prefix: str = "", progress: Callable[[str], None] = lambda _: None,
    media_factory=None,
) -> None:
    """Upload privately first, persist the ID, then set the future publish time.

    An uncertain insert is never retried automatically: it may already exist.
    A known private video can be checked and scheduled without re-uploading.
    """
    post = queue.get(post_id)
    validate_youtube_post(post)
    if post.account and post.account != channel_id:
        raise ValueError("This video belongs to another YouTube channel.")
    if post.status == "queued":
        if media_factory is None:
            from googleapiclient.http import MediaFileUpload

            media_factory = MediaFileUpload
        media = media_factory(post.video, chunksize=8 * 1024 * 1024, resumable=True)
        queue.transition(post.id, {"queued"}, "upload_unknown", account=channel_id,
                         detail="Upload started; inspect Studio if interrupted.")
        try:
            request = service.videos().insert(
                part="snippet,status,paidProductPlacementDetails",
                body={
                    "snippet": {
                        "title": youtube_title(post, title_prefix),
                        "description": post.caption, "categoryId": "10",
                    },
                    "status": {
                        "privacyStatus": "private",
                        "selfDeclaredMadeForKids": made_for_kids,
                        "containsSyntheticMedia": synthetic_media,
                    },
                    "paidProductPlacementDetails": {
                        "hasPaidProductPlacement": paid_promotion,
                    },
                },
                media_body=media,
            )
            response = None
            while response is None:
                status, response = request.next_chunk(num_retries=3)
                if status is not None:
                    progress(f"Uploading {Path(post.video).name}: {status.progress():.0%}")
            remote_id = response.get("id")
            if not remote_id:
                raise RuntimeError("YouTube did not return a video ID.")
            queue.transition(post.id, {"upload_unknown"}, "private_uploaded",
                             remote_id=remote_id, detail="Uploaded privately; scheduling pending.")
        except Exception:
            # Do not log raw API responses (which may contain sensitive URLs).
            raise RuntimeError(
                "Upload outcome uncertain. Check YouTube Studio before retrying."
            ) from None
        post = queue.get(post_id)

    progress(f"Checking private upload: {Path(post.video).name}")
    try:
        result = service.videos().list(part="snippet,status", id=post.remote_id).execute()
        items = result.get("items", [])
        if len(items) != 1:
            raise ValueError("Upload not yet visible; retry scheduling later, not uploading.")
        video = items[0]
        if video["snippet"]["channelId"] != channel_id:
            raise ValueError("Remote video belongs to a different channel.")
        status = video["status"]
        if status.get("privacyStatus") != "private":
            raise ValueError("Remote video is not private; verify in Studio.")
        if status.get("uploadStatus") in {"failed", "rejected", "deleted"}:
            raise ValueError("YouTube rejected the upload; inspect Studio.")
        if not _same_time(status.get("publishAt", ""), post):
            # Never send a past publishAt (YouTube would publish immediately).
            validate_future(post)
            if status.get("publishAt"):
                raise ValueError("A different publication time already exists in Studio.")
            schedule_status = {
                key: status[key] for key in ("license", "embeddable", "publicStatsViewable")
                if key in status
            }
            schedule_status.update({
                "privacyStatus": "private",
                "publishAt": post.scheduled_utc,
                "selfDeclaredMadeForKids": status.get("selfDeclaredMadeForKids", made_for_kids),
                "containsSyntheticMedia": synthetic_media,
            })
            service.videos().update(
                part="status", body={"id": post.remote_id, "status": schedule_status}
            ).execute()
        result = service.videos().list(part="snippet,status", id=post.remote_id).execute()
        verified = result.get("items", [])
        if (
            len(verified) != 1 or verified[0]["snippet"]["channelId"] != channel_id
            or verified[0]["status"].get("privacyStatus") != "private"
            or not _same_time(verified[0]["status"].get("publishAt", ""), post)
            or verified[0]["status"].get("uploadStatus") in {"failed", "rejected", "deleted"}
        ):
            raise ValueError("YouTube did not confirm the requested schedule.")
        queue.transition(
            post.id, {"private_uploaded"}, "scheduled_api",
            detail="YouTube confirmed future publication time; processing may still be pending.",
        )
    except Exception:
        # Remote ID is already recorded; a retry checks it instead of creating duplicates.
        raise RuntimeError(
            "Video uploaded privately, but scheduling is not confirmed. "
            "Check Studio or retry scheduling the existing video."
        ) from None
