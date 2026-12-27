"""Campaign planning and durable hand-off to native publication schedulers."""

from __future__ import annotations

import random
import sqlite3
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

PLATFORMS = ("Instagram", "TikTok", "YouTube")
NATIVE_URLS = {
    "Instagram": "https://business.facebook.com/",
    "TikTok": "https://www.tiktok.com/tiktokstudio",
    "YouTube": "https://studio.youtube.com/",
}
CONFIRMED_STATUSES = frozenset({"scheduled_api", "scheduled_manual"})
# A short safety margin prevents an API request from becoming an immediate post.
YOUTUBE_LEAD_TIME = timedelta(minutes=5)


@dataclass(frozen=True)
class PublicationPost:
    id: str
    campaign: str
    video: str
    platform: str
    scheduled_utc: str
    caption: str
    status: str = "queued"
    remote_id: str = ""
    account: str = ""
    detail: str = ""

    @property
    def scheduled_at(self) -> datetime:
        return datetime.fromisoformat(self.scheduled_utc).astimezone(UTC)

    @property
    def handed_off(self) -> bool:
        return self.status in CONFIRMED_STATUSES


def plan_campaign(
    name: str,
    videos: list[str],
    platforms: list[str],
    start: date,
    days: int,
    weekdays: set[int],
    times: list[time],
    captions: list[str],
    strategy: str,
    zone: str,
    seed: int = 0,
) -> list[tuple[str, str, str, str, str, str]]:
    """Assign one distinct video per slot, cross-posted to selected platforms."""
    if not name.strip() or not videos or not platforms or not captions:
        raise ValueError("Campaign, videos, platforms and captions are required.")
    if any(platform not in PLATFORMS for platform in platforms):
        raise ValueError("Unknown publication platform.")
    if not 1 <= days <= 366 or not weekdays or not times:
        raise ValueError("Choose a valid date range, weekdays and times.")
    if strategy not in {"Sequential", "Balanced", "Random"}:
        raise ValueError("Unknown caption strategy.")
    tz = ZoneInfo(zone)
    slots = []
    for offset in range(days):
        day = start + timedelta(days=offset)
        if day.weekday() in weekdays:
            for clock in sorted(set(times)):
                local = datetime.combine(day, clock, tzinfo=tz)
                utc = local.astimezone(UTC)
                if utc.astimezone(tz).replace(tzinfo=None) != local.replace(tzinfo=None):
                    raise ValueError("A posting time does not exist due to daylight saving.")
                slots.append(utc.isoformat())
    if not slots:
        raise ValueError("No matching publication slots.")
    if len(set(videos)) != len(videos):
        raise ValueError("Choose distinct videos for the campaign.")
    if len(videos) < len(slots):
        raise ValueError(f"Need {len(slots)} distinct videos; only {len(videos)} supplied.")
    rng = random.Random(seed)
    order = list(captions)
    rows = []
    for index, slot in enumerate(slots):
        if strategy == "Random":
            caption = rng.choice(captions)
        else:
            if strategy == "Balanced" and index % len(order) == 0:
                rng.shuffle(order)
            caption = order[index % len(order)]
        for platform in dict.fromkeys(platforms):
            rows.append((uuid4().hex, name, videos[index], platform, slot, caption))
    return rows


def validate_future(post: PublicationPost, now: datetime | None = None) -> None:
    now = now or datetime.now(UTC)
    lead = (
        YOUTUBE_LEAD_TIME if post.platform == "YouTube"
        else timedelta(minutes=15) if post.platform == "TikTok"
        else timedelta(0)
    )
    if post.scheduled_at <= now + lead:
        raise ValueError(f"{post.platform}: choose a future time more than {lead} away.")
    if post.platform == "TikTok" and post.scheduled_at > now + timedelta(days=10):
        raise ValueError("TikTok's documented scheduling window is up to ten days ahead.")


class PublicationQueue:
    """SQLite queue with backwards-compatible durable platform hand-off records."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=15)
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute(
            "CREATE TABLE IF NOT EXISTS posts ("
            "id TEXT PRIMARY KEY, campaign TEXT, video TEXT, platform TEXT, "
            "scheduled_utc TEXT, caption TEXT, "
            "UNIQUE(video, platform, scheduled_utc))"
        )
        connection.execute(
            "CREATE TABLE IF NOT EXISTS handoffs ("
            "post_id TEXT PRIMARY KEY REFERENCES posts(id) ON DELETE CASCADE, "
            "status TEXT NOT NULL, remote_id TEXT NOT NULL DEFAULT '', "
            "account TEXT NOT NULL DEFAULT '', detail TEXT NOT NULL DEFAULT '')"
        )
        return connection

    def add(self, rows: list[tuple[str, str, str, str, str, str]]) -> None:
        with self._connect() as connection:
            connection.executemany("INSERT INTO posts VALUES (?, ?, ?, ?, ?, ?)", rows)

    def list(self) -> list[tuple]:
        with self._connect() as connection:
            return connection.execute(
                "SELECT * FROM posts ORDER BY scheduled_utc, platform"
            ).fetchall()

    def posts(self) -> list[PublicationPost]:
        with self._connect() as connection:
            return [
                PublicationPost(*row)
                for row in connection.execute(
                    "SELECT p.*, COALESCE(h.status, 'queued'), COALESCE(h.remote_id, ''), "
                    "COALESCE(h.account, ''), COALESCE(h.detail, '') "
                    "FROM posts p LEFT JOIN handoffs h ON p.id=h.post_id "
                    "ORDER BY p.scheduled_utc, p.platform"
                )
            ]

    def get(self, post_id: str) -> PublicationPost:
        for post in self.posts():
            if post.id == post_id:
                return post
        raise ValueError("Post no longer exists in the queue.")

    def transition(
        self, post_id: str, expected: set[str], status: str, *,
        remote_id: str = "", account: str = "", detail: str = "",
    ) -> None:
        """Atomically claim/update a post; never submit an already claimed upload."""
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT COALESCE(h.status, 'queued'), COALESCE(h.remote_id, ''), "
                "COALESCE(h.account, '') FROM posts p LEFT JOIN handoffs h "
                "ON p.id=h.post_id WHERE p.id=?", (post_id,),
            ).fetchone()
            if row is None or row[0] not in expected:
                raise ValueError("Post status changed; refresh the queue before proceeding.")
            connection.execute(
                "INSERT INTO handoffs VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(post_id) DO UPDATE SET status=excluded.status, "
                "remote_id=excluded.remote_id, account=excluded.account, detail=excluded.detail",
                (post_id, status, remote_id or row[1], account or row[2], detail),
            )

    def start_manual(self, post_id: str) -> None:
        post = self.get(post_id)
        if post.status == "queued":
            validate_future(post)
            if not Path(post.video).is_file():
                raise ValueError(f"Video file is missing: {Path(post.video).name}")
        elif post.scheduled_at <= datetime.now(UTC):
            raise ValueError("The scheduled time has passed; check the platform directly.")
        self.transition(
            post_id, {"queued", "manual_review", "private_uploaded", "upload_unknown"},
            "manual_review", detail="Verify the platform calendar before uploading or retrying.",
        )

    def confirm_manual(self, post_id: str, account: str, reference: str = "") -> None:
        if not account.strip():
            raise ValueError("Identify the account whose native schedule you verified.")
        post = self.get(post_id)
        if post.scheduled_at <= datetime.now(UTC):
            raise ValueError("The scheduled time has passed; check the platform directly.")
        self.transition(
            post_id, {"manual_review"}, "scheduled_manual",
            account=account.strip(), remote_id=reference.strip(),
            detail="Native scheduler verified by user; publication is not independently checked.",
        )

    def reset_review(self, post_id: str) -> None:
        """Only after explicit platform inspection confirms no upload exists."""
        post = self.get(post_id)
        if post.remote_id:
            raise ValueError("A remote video is recorded; manage it in the platform instead.")
        self.transition(
            post_id, {"manual_review", "upload_unknown"}, "queued",
            detail="User checked that no remote upload or schedule exists.",
        )

    def remove(self, ids: list[str]) -> None:
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            # Never silently forget a claimed or scheduled remote publication.
            for post_id in ids:
                status = connection.execute(
                    "SELECT status FROM handoffs WHERE post_id=?", (post_id,)
                ).fetchone()
                if status is not None and status[0] != "queued":
                    raise ValueError(
                        "Only local queued posts can be removed. Manage remote posts first."
                    )
            connection.executemany("DELETE FROM posts WHERE id = ?", [(i,) for i in ids])
