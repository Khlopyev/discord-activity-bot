import unittest
from datetime import date
from types import SimpleNamespace

from bot.trends import completed_week


class TrendTests(unittest.TestCase):
    def test_adjacent_windows_and_future_points(self):
        point = SimpleNamespace(message_count=3, voice_seconds=40)
        series = {day: point for day in (
            "2025-12-24", "2025-12-25", "2025-12-31", "2026-01-01",
            "2026-01-06", "2026-01-07", "2026-01-08",
        )}
        previous = completed_week(date(2025, 12, 31), series)
        current = completed_week(date(2026, 1, 7), series)
        self.assertEqual((previous.messages, previous.voice, previous.active_days), (6, 80, 2))
        self.assertEqual((current.messages, current.voice, current.active_days), (9, 120, 3))

    def test_active_days_include_either_metric(self):
        series = {
            "2024-02-28": SimpleNamespace(message_count=0, voice_seconds=90),
            "2024-02-29": SimpleNamespace(message_count=3, voice_seconds=0),
            "2024-03-01": SimpleNamespace(message_count=0, voice_seconds=0),
        }
        week = completed_week(date(2024, 3, 1), series)
        self.assertEqual((week.messages, week.voice, week.active_days), (3, 90, 2))

    def test_no_history(self):
        week = completed_week(date(2026, 1, 1), {})
        self.assertEqual((week.messages, week.voice, week.active_days), (0, 0, 0))
