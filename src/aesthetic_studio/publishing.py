"""Local campaign planning and persistent publication queue."""

from __future__ import annotations

import random
import sqlite3
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo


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
    video_captions: dict[str, str] | None = None,
) -> list[tuple[str, str, str, str, str, str]]:
    """Assign one distinct video per slot, cross-posted to selected platforms."""
    if not name.strip() or not videos or not platforms:
        raise ValueError("Campaign, videos, platforms and captions are required.")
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
    if len(videos) < len(slots):
        raise ValueError(f"Need {len(slots)} distinct videos; only {len(videos)} supplied.")
    video_captions = video_captions or {}
    if not captions and any(not video_captions.get(video) for video in videos[:len(slots)]):
        raise ValueError("Supply a caption for every scheduled video or manual variations.")
    rng = random.Random(seed)
    order = list(captions)
    rows = []
    for index, slot in enumerate(slots):
        if video_captions.get(videos[index]):
            caption = video_captions[videos[index]]
        elif strategy == "Random":
            caption = rng.choice(captions)
        else:
            if strategy == "Balanced" and index % len(order) == 0:
                rng.shuffle(order)
            caption = order[index % len(order)]
        for platform in dict.fromkeys(platforms):
            rows.append((uuid4().hex, name, videos[index], platform, slot, caption))
    return rows


class PublicationQueue:
    """SQLite queue; planning never submits posts to external platforms."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path)
        connection.execute(
            "CREATE TABLE IF NOT EXISTS posts ("
            "id TEXT PRIMARY KEY, campaign TEXT, video TEXT, platform TEXT, "
            "scheduled_utc TEXT, caption TEXT, "
            "UNIQUE(video, platform, scheduled_utc))"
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

    def remove(self, ids: list[str]) -> None:
        with self._connect() as connection:
            connection.executemany("DELETE FROM posts WHERE id = ?", [(i,) for i in ids])
