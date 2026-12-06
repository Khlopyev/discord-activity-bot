import sqlite3
import unittest
from datetime import date
from pathlib import Path

from bot.event_times import event_slots
from bot.seasons import level_progress, season_bounds, season_query


class SeasonTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        schema = Path(__file__).resolve().parents[1] / "bot" / "schema.sql"
        self.db.executescript(schema.read_text(encoding="utf-8"))

    def scores(self, user=None):
        return self.db.execute(season_query(user is not None), {
            "guild": 1, "start": "2026-12-01", "end": "2027-01-01", "user": user,
        }).fetchall()

    def add(self, rows):
        self.db.executemany("INSERT INTO daily_activity_summary VALUES (?, ?, ?, ?, ?, 0)", rows)

    def test_daily_caps_and_scoping(self):
        self.add([(1, 5, "2026-12-01", 10000, 1000), (1, 5, "2026-12-02", 119, 1),
                  (1, 6, "2026-12-02", 60, 2), (2, 5, "2026-12-03", 3600, 30),
                  (1, 5, "2027-01-01", 3600, 30), (1, 5, "2026-11-30", 3600, 30)])
        self.assertEqual(self.scores(), [(5, 123), (6, 5)])
        self.assertEqual(self.scores(6), [(6, 5)])
        self.assertEqual(self.scores(10), [])

    def test_bots_and_guild_optout(self):
        self.add([(1, uid, "2026-12-03", 0, 1) for uid in (1, 2, 3)])
        self.db.execute("INSERT INTO users VALUES (1, 'bot', 1, '')")
        self.db.executemany("INSERT INTO optouts VALUES (?, ?, '')", [(1, 2), (2, 3)])
        self.assertEqual(self.scores(), [(3, 2)])
        self.assertEqual(self.scores(2), [])

    def test_tied_top_ten_does_not_limit_personal_score(self):
        self.add([(1, uid, "2026-12-03", 60, 1) for uid in range(14, 0, -1)])
        self.assertEqual(self.scores(), [(uid, 3) for uid in range(1, 11)])
        self.assertEqual(self.scores(14), [(14, 3)])

    def test_calendar_boundaries(self):
        self.assertEqual(season_bounds(date(2024, 2, 29)), (date(2024, 2, 1), date(2024, 3, 1)))
        self.assertEqual(season_bounds(date(2026, 1, 1), True), (date(2025, 12, 1), date(2026, 1, 1)))

    def test_level_thresholds(self):
        for level in range(1, 100):
            start = 50 * level * (level - 1)
            self.assertEqual(level_progress(start), (level, 0, 100 * level))
            self.assertEqual(level_progress(start + 100 * level - 1), (level, 100 * level - 1, 100 * level))


class EventTests(unittest.TestCase):
    def test_wrap_and_sparse_history(self):
        self.assertEqual(event_slots({(6, 23): 4, (0, 0): 2, (1, 4): 80}, 2), [(6, 23)])
        self.assertEqual(event_slots({}, 3), [])

    def test_deduplicate_days_and_limit_results(self):
        self.assertEqual(event_slots({(1, 9): 5, (1, 10): 5, (2, 3): 6, (3, 8): 4, (5, 7): 2}, 1),
                         [(2, 3), (1, 9), (3, 8)])

    def test_invalid_duration(self):
        with self.assertRaises(ValueError):
            event_slots({}, 4)
