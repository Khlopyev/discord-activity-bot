import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.backup_db import backup_database


class BackupTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.source = Path(directory.name) / "activity.db"
        self.dest = self.source.parent / "backups" / "snapshot.db"

    def test_snapshot_includes_committed_wal_only(self):
        with closing(sqlite3.connect(self.source)) as live:
            live.execute("PRAGMA journal_mode=WAL")
            live.execute("CREATE TABLE messages(n)")
            live.execute("INSERT INTO messages VALUES (17)")
            live.commit()
            live.execute("INSERT INTO messages VALUES (99)")
            backup_database(self.source, self.dest)
        with closing(sqlite3.connect(self.dest)) as snapshot:
            self.assertEqual(snapshot.execute("SELECT n FROM messages").fetchall(), [(17,)])

    def test_missing_source_is_not_created(self):
        with self.assertRaises(sqlite3.Error):
            backup_database(self.source, self.dest)
        self.assertFalse(self.source.exists())
        self.assertFalse(self.dest.exists())

    def test_existing_destination_survives(self):
        self.dest.parent.mkdir()
        self.dest.write_bytes(b"existing")
        with self.assertRaises(FileExistsError):
            backup_database(self.source, self.dest)
        self.assertEqual(self.dest.read_bytes(), b"existing")

    def test_invalid_source_leaves_no_partial_file(self):
        self.source.write_bytes(b"invalid sqlite database")
        with self.assertRaises(sqlite3.DatabaseError):
            backup_database(self.source, self.dest)
        self.assertEqual(list(self.dest.parent.iterdir()), [])
