from datetime import date, time

import pytest

from aesthetic_studio.publishing import PublicationQueue, plan_campaign


def test_weekly_campaign_and_persistence(tmp_path):
    rows = plan_campaign(
        "Release", [f"{i}.mp4" for i in range(14)], ["Instagram", "YouTube"],
        date(2026, 12, 14), 7, set(range(7)), [time(12), time(18)],
        ["A", "B"], "Balanced", "UTC",
    )
    assert len(rows) == 28
    assert sum(row[-1] == "A" for row in rows) == 14
    path = tmp_path / "queue.sqlite3"
    PublicationQueue(path).add(rows)
    queue = PublicationQueue(path)
    assert len(queue.list()) == 28
    queue.remove([rows[0][0]])
    assert len(queue.list()) == 27


def test_insufficient_videos():
    with pytest.raises(ValueError, match="distinct videos"):
        plan_campaign(
            "Release", ["one.mp4"], ["YouTube"], date(2026, 12, 14),
            2, set(range(7)), [time(12)], ["A"], "Sequential", "UTC",
        )
