"""Online backup of a local SQLite metadata database, using a distinct destination."""
import argparse
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import tempfile


def backup_sqlite(source: Path, destination: Path):
    source, destination = source.resolve(), destination.resolve()
    if source == destination or not source.is_file() or destination.exists():
        raise ValueError("Source must exist; backup must be a new, separate file")
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=".sqlagent-", dir=destination.parent)
    os.close(fd)
    try:
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as original, closing(sqlite3.connect(temp)) as backup:
            original.backup(backup)
            if backup.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("Backup integrity check failed")
        # Atomic no-overwrite publication on local file systems.
        os.link(temp, destination)
    finally:
        Path(temp).unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    from app.config import settings
    from sqlalchemy.engine import make_url
    url = make_url(settings.DATABASE_URL)
    if url.get_backend_name() != "sqlite" or not url.database or url.database == ":memory:":
        parser.error("Use the PostgreSQL backup service for non-SQLite metadata")
    backup_sqlite(Path(url.database), args.destination)
    print("Metadata backup completed")


if __name__ == "__main__":
    main()
