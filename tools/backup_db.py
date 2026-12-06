"""Создать согласованную резервную копию работающей базы бота."""

import argparse
import os
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path


def backup_database(source: Path, destination: Path) -> None:
    if destination.exists():
        raise FileExistsError(destination)
    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as live:
        destination.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(dir=destination.parent, prefix=".activity-", suffix=".db")
        os.close(fd)
        temp = Path(name)
        try:
            with closing(sqlite3.connect(temp)) as snapshot:
                live.backup(snapshot, pages=256)
                # Копию можно переносить одним файлом.
                snapshot.execute("PRAGMA journal_mode=DELETE").fetchone()
                if snapshot.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                    raise sqlite3.DatabaseError("Копия не прошла проверку SQLite")
            # Атомарная публикация без перезаписи при конкурентном запуске.
            if os.name == "nt":
                temp.rename(destination)
            else:
                os.link(temp, destination)
        finally:
            temp.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    try:
        backup_database(args.source, args.destination)
    except (OSError, sqlite3.Error) as exc:
        parser.exit(1, f"Не удалось сохранить копию: {exc}\n")


if __name__ == "__main__":
    main()
