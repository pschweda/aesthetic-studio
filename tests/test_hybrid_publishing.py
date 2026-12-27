"""Offline regression tests for platform scheduling; no live account or API access."""
from __future__ import annotations

import sqlite3
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from aesthetic_studio.publishing import PublicationQueue, validate_future
from aesthetic_studio.youtube_publishing import schedule_youtube_post, validate_youtube_post


class FakeRequest:
    def __init__(self, response=None, fail=False):
        self.response = response
        self.fail = fail

    def execute(self):
        if self.fail:
            raise OSError("network")
        return self.response

    def next_chunk(self, **kwargs):
        return None, self.execute()


class FakeYouTube:
    def __init__(self, *, fail_insert=False, fail_update=False, ignore_schedule=False):
        self.fail_insert = fail_insert
        self.fail_update = fail_update
        self.ignore_schedule = ignore_schedule
        self.insert_count = 0
        self.updates = []
        self.status = {"privacyStatus": "private", "uploadStatus": "uploaded"}
        self.channel = "channel"

    def videos(self):
        return self

    def insert(self, **kwargs):
        self.insert_count += 1
        self.insert_body = kwargs["body"]
        return FakeRequest({"id": "remote-1"}, fail=self.fail_insert)

    def list(self, **kwargs):
        return FakeRequest({
            "items": [{
                "id": "remote-1",
                "snippet": {"channelId": self.channel},
                "status": dict(self.status),
            }]
        })

    def update(self, **kwargs):
        self.updates.append(kwargs["body"])
        if not self.fail_update and not self.ignore_schedule:
            self.status.update(kwargs["body"]["status"])
        return FakeRequest({}, fail=self.fail_update)


class HybridPublishingTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        self.queue = PublicationQueue(self.root / "queue.sqlite3")
        self.video = self.root / "video.mp4"
        self.video.write_bytes(b"synthetic-video")
        self.when = (datetime.now(UTC) + timedelta(days=2)).replace(microsecond=0)

    def add(self, platform="YouTube", *, when=None, post_id="p"):
        self.queue.add([
            (post_id, "Campaign", str(self.video), platform,
             (when or self.when).isoformat(), "Caption #music")
        ])
        return self.queue.get(post_id)

    def schedule(self, api):
        schedule_youtube_post(
            self.queue, "p", api, "channel", made_for_kids=False,
            synthetic_media=False, paid_promotion=False,
            media_factory=lambda *args, **kwargs: object(),
        )

    def test_existing_database_migrates_without_losing_posts(self):
        with sqlite3.connect(self.queue.path) as connection:
            connection.execute(
                "CREATE TABLE posts (id TEXT PRIMARY KEY, campaign TEXT, video TEXT, "
                "platform TEXT, scheduled_utc TEXT, caption TEXT, "
                "UNIQUE(video, platform, scheduled_utc))"
            )
            connection.execute(
                "INSERT INTO posts VALUES (?, ?, ?, ?, ?, ?)",
                ("old", "Old", str(self.video), "Instagram", self.when.isoformat(), "old caption"),
            )
        old = self.queue.get("old")
        self.assertEqual(old.status, "queued")
        self.assertFalse(old.handed_off)
        self.assertEqual(old.caption, "old caption")

    def test_native_confirmation_is_explicit_and_persistent(self):
        self.add("Instagram")
        self.queue.start_manual("p")
        self.assertEqual(self.queue.get("p").status, "manual_review")
        self.assertFalse(self.queue.get("p").handed_off)
        with self.assertRaises(ValueError):
            self.queue.confirm_manual("p", "")
        self.queue.confirm_manual("p", "nuv.paul", "native reference")
        post = PublicationQueue(self.queue.path).get("p")
        self.assertTrue(post.handed_off)
        self.assertEqual(post.status, "scheduled_manual")
        self.assertEqual(post.account, "nuv.paul")
        with self.assertRaises(ValueError):
            self.queue.remove(["p"])

    def test_tiktok_window_and_past_times(self):
        post = self.add("TikTok", when=datetime.now(UTC) + timedelta(days=11))
        with self.assertRaisesRegex(ValueError, "ten days"):
            validate_future(post)
        self.queue.remove(["p"])
        self.add("TikTok", when=datetime.now(UTC) - timedelta(hours=1))
        with self.assertRaisesRegex(ValueError, "future"):
            self.queue.start_manual("p")
        self.assertEqual(self.queue.get("p").status, "queued")

    def test_youtube_uploads_private_then_verifies_remote_schedule(self):
        self.add()
        api = FakeYouTube()
        self.schedule(api)
        post = self.queue.get("p")
        self.assertEqual(api.insert_count, 1)
        self.assertEqual(api.insert_body["status"]["privacyStatus"], "private")
        self.assertNotIn("publishAt", api.insert_body["status"])
        self.assertEqual(api.updates[0]["status"]["publishAt"], self.when.isoformat())
        self.assertEqual(post.remote_id, "remote-1")
        self.assertEqual(post.status, "scheduled_api")
        with self.assertRaises(ValueError):
            self.schedule(api)
        self.assertEqual(api.insert_count, 1)

    def test_uncertain_upload_requires_manual_review_before_retry(self):
        self.add()
        api = FakeYouTube(fail_insert=True)
        with self.assertRaisesRegex(RuntimeError, "uncertain"):
            self.schedule(api)
        self.assertEqual(self.queue.get("p").status, "upload_unknown")
        with self.assertRaises(ValueError):
            self.schedule(api)
        self.assertEqual(api.insert_count, 1)
        self.queue.reset_review("p")
        self.assertEqual(self.queue.get("p").status, "queued")

    def test_private_upload_can_retry_without_duplicate(self):
        self.add()
        api = FakeYouTube(fail_update=True)
        with self.assertRaisesRegex(RuntimeError, "not confirmed"):
            self.schedule(api)
        post = self.queue.get("p")
        self.assertEqual(post.status, "private_uploaded")
        self.assertEqual(post.remote_id, "remote-1")
        self.video.unlink()  # Remote video already exists.
        api.fail_update = False
        self.schedule(api)
        self.assertEqual(api.insert_count, 1)
        self.assertTrue(self.queue.get("p").handed_off)

    def test_unverified_schedule_is_not_marked_complete(self):
        self.add()
        api = FakeYouTube(ignore_schedule=True)
        with self.assertRaises(RuntimeError):
            self.schedule(api)
        self.assertFalse(self.queue.get("p").handed_off)
        self.assertEqual(self.queue.get("p").status, "private_uploaded")

    def test_wrong_channel_cannot_schedule_private_upload(self):
        self.add()
        api = FakeYouTube(fail_update=True)
        with self.assertRaises(RuntimeError):
            self.schedule(api)
        api.channel = "different"
        api.fail_update = False
        with self.assertRaises(RuntimeError):
            self.schedule(api)
        self.assertFalse(self.queue.get("p").handed_off)
        self.assertEqual(len(api.updates), 1)

    def test_past_youtube_time_cannot_publish_immediately(self):
        post = self.add(when=datetime.now(UTC) - timedelta(seconds=1))
        with self.assertRaises(ValueError):
            validate_youtube_post(post)
        api = FakeYouTube()
        with self.assertRaises(ValueError):
            self.schedule(api)
        self.assertEqual(api.insert_count, 0)
        self.assertEqual(self.queue.get("p").status, "queued")


if __name__ == "__main__":
    unittest.main()
