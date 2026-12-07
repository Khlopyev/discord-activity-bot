import random
import sqlite3
import unittest
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

from bot.community import board, insights, schedule, tournaments


class AnalyticsTests(unittest.TestCase):
    def test_all_reports_sparse_data_and_today_excluded(self):
        today = date(2026, 12, 5)
        history = {(today-timedelta(days=i)).isoformat(): SimpleNamespace(message_count=i,voice_seconds=60*i)
                   for i in (0,1,3,6,14,28)}
        for action in insights.OPTIONS:
            with self.subTest(action=action):
                self.assertTrue(insights.insight(action,today,history))
                self.assertIn("нет записей",insights.insight(action,today,{}))
        self.assertIn("5/28",insights.insight("summary",today,history))
        self.assertIn("52 сообщ.",insights.insight("summary",today,history))
        self.assertIn("1 дн.",insights.insight("streak",today,history))
        self.assertIn("13 дн.",insights.insight("absence",today,history))


class DrawTests(unittest.TestCase):
    def test_modes(self):
        for action in tournaments.OPTIONS:
            with self.subTest(action=action):
                self.assertTrue(tournaments.tournament(action,"A,B,C,D,E",2,random.Random(1)))
        for raw in ("A","A,,B","A,a"):
            with self.assertRaises(ValueError):
                tournaments.tournament("teams",raw)

    def test_league_every_pair_once(self):
        for n in range(2,17):
            names = [str(i) for i in range(n)]
            rows = tournaments.tournament("league",",".join(names)).splitlines()
            pairs = set()
            for row in rows:
                used = []
                for match in row.split(": ")[1].split(" / "):
                    a,b = match.split(" vs ")
                    used.extend((a,b))
                    pairs.add(tuple(sorted((a,b))))
                self.assertEqual(len(set(used)),len(used))
            self.assertEqual(len(pairs),n*(n-1)//2)
            self.assertEqual(len(rows),n-1+n%2)

    def test_balanced_sizes_and_unique_players(self):
        for n in range(2,17):
            names = [str(i) for i in range(n)]
            for k in range(1,n+1):
                lines = tournaments.tournament("teams",",".join(names),k).splitlines()
                teams = [line.split(". ")[1].split(", ") for line in lines]
                self.assertLessEqual(max(map(len,teams))-min(map(len,teams)),1)
                self.assertCountEqual([v for team in teams for v in team],names)


class PlannerTests(unittest.TestCase):
    def test_dst_gap_fold_and_explicit_offset(self):
        from zoneinfo import ZoneInfo

        zone = ZoneInfo("America/New_York")
        for wall in ("2026-03-08 02:30","2026-11-01 01:30"):
            with self.assertRaises(ValueError):
                schedule.timetable("invite",wall,zone)
        first = schedule.timetable("invite","2026-11-01 01:30-04:00",zone)
        second = schedule.timetable("invite","2026-11-01 01:30-05:00",zone)
        self.assertNotEqual(first,second)
        self.assertIn("America/New_York",schedule.timetable("zones","2026-12-01 12:00",zone))

    def test_time_and_offset(self):
        start = "2027-01-30 19:00+03:00"
        ts = int(datetime(2027,1,30,16,tzinfo=timezone.utc).timestamp())
        self.assertIn(str(ts),schedule.timetable("invite",start,timezone.utc))
        self.assertIn(str(ts+3600),schedule.timetable("finish",start,timezone.utc))
        for action in schedule.OPTIONS.keys()-{"zones"}:
            self.assertTrue(schedule.timetable(action,start,timezone.utc))

    def test_incomplete_date_and_too_many_speakers(self):
        for raw in ("2027-01-30","invalid"):
            with self.assertRaises(ValueError):
                schedule.timetable("invite",raw,timezone.utc)
        with self.assertRaises(ValueError):
            schedule.timetable("speakers","2027-01-30 12:00",timezone.utc,2,4)


class BoardTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(board.SCHEMA)

    def query(self, action, guild=1, **kw):
        sql,args = board.board_query(action,guild,**kw)
        with self.db:
            return self.db.execute(sql,args).fetchall()

    def test_lifecycle_and_isolation(self):
        task = self.query("new",value="Четвертьфинал")[0]["id"]
        for action in board.OPTIONS.keys()-{"new"}:
            self.assertEqual(self.query(action,2,task=task,value="финал"),[])
        for action in ("list","show","edit","priority","start","done","archive","history","reopen","search","overview"):
            with self.subTest(action=action):
                self.assertTrue(self.query(action,task=task,value="финал",priority=1))
        self.assertEqual(self.query("archive",task=task),[])
        self.assertEqual(self.query("show",task=task)[0]["state"],"open")

    def test_retries_and_literal_search(self):
        task = self.query("new",value="100% готовности",request_id=42)[0]["id"]
        self.assertEqual(self.query("new",value="100% готовности",request_id=42)[0]["id"],task)
        self.assertEqual(len(self.query("list")),1)
        self.assertTrue(self.query("done",task=task))
        self.assertEqual(self.query("done",task=task),[])
        self.assertEqual(self.query("search",value="' OR 1=1"),[])
        self.assertTrue(self.query("search",value="%"))

    def test_total_and_menu_limits(self):
        sizes = [len(mod.OPTIONS) for mod in (insights,tournaments,schedule,board)]
        self.assertEqual(sizes,[16,12,10,12])
        self.assertEqual(sum(sizes),50)
