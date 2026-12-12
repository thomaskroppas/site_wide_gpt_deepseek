"""Encrypted, verified local snapshots. Restore only to a new SQLite file or an empty PostgreSQL database."""

import argparse
import os
import sqlite3
import subprocess
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from cryptography.fernet import Fernet
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url

RETENTION = {"hourly": 24, "daily": 30, "weekly": 12}


def key():
    return Fernet(Path(os.environ["BACKUP_KEY_FILE"]).read_bytes().strip())


def sqlite_copy(source, target):
    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as src, closing(
        sqlite3.connect(target)
    ) as dst:
        src.backup(dst)
        if dst.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise RuntimeError("SQLite integrity check failed")


def pg_environment(url):
    values = {
        "PGDATABASE": url.database,
        "PGUSER": url.username,
        "PGPASSWORD": url.password,
        "PGHOST": url.query.get("host") or url.host,
        "PGPORT": url.query.get("port") or url.port,
    }
    return {**os.environ, **{k: str(v) for k, v in values.items() if v is not None}}


def clean_restored(conn):
    tables = set(inspect(conn).get_table_names())
    for name in ("sessions", "login_challenges"):
        if name in tables:
            conn.execute(text("DELETE FROM " + name))
    if "integrations" in tables:
        conn.execute(text("UPDATE integrations SET state_hash=NULL, state_session=NULL"))
    if "outbox_jobs" in tables:
        conn.execute(text("UPDATE outbox_jobs SET state='paused' WHERE state != 'done'"))


def backup(database_url, folder, tier):
    url = make_url(database_url)
    folder = Path(folder)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    name = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    dest = folder / f"sitewide-{tier}-{name}.enc"
    codec = key()
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        raw = Path(temp) / "snapshot"
        if url.get_backend_name() == "sqlite":
            sqlite_copy(Path(url.database), raw)
            with closing(sqlite3.connect(raw)) as db:
                tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                for table in {"sessions", "login_challenges"} & tables:
                    db.execute("DELETE FROM " + table)
                db.commit()
                db.execute("VACUUM")
        elif url.get_backend_name() == "postgresql":
            subprocess.run(
                [
                    "pg_dump",
                    "--no-owner",
                    "--format=custom",
                    "--exclude-table-data=sessions",
                    "--exclude-table-data=login_challenges",
                    "--file",
                    str(raw),
                ],
                env=pg_environment(url),
                check=True,
            )
            subprocess.run(["pg_restore", "--list", str(raw)], stdout=subprocess.DEVNULL, check=True)
        else:
            raise ValueError("Unsupported database")
        enc = Path(temp) / "encrypted"
        enc.write_bytes(codec.encrypt(raw.read_bytes()))
        enc.chmod(0o600)
        os.link(enc, dest)
    for old in sorted(folder.glob(f"sitewide-{tier}-*.enc"))[: -RETENTION[tier]]:
        old.unlink()
    return dest


def restore(database_url, source):
    url = make_url(database_url)
    data = key().decrypt(Path(source).read_bytes())
    if url.get_backend_name() == "sqlite":
        dest = Path(url.database)
        if dest.exists():
            raise ValueError("Для восстановления требуется новый путь базы")
        with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
            path = Path(temp) / "restore.db"
            path.write_bytes(data)
            path.chmod(0o600)
            with closing(sqlite3.connect(path)) as db:
                if db.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                    raise RuntimeError("Invalid snapshot")
            engine = create_engine("sqlite:///" + str(path.absolute()))
            with engine.begin() as conn:
                clean_restored(conn)
            engine.dispose()
            os.link(path, dest)
    else:
        engine = create_engine(url, hide_parameters=True)
        with engine.begin() as conn:
            if inspect(conn).get_table_names():
                raise ValueError("Для восстановления нужна пустая база")
        subprocess.run(
            ["pg_restore", "--single-transaction", "--no-owner", "--exit-on-error", "--dbname", url.database],
            input=data,
            env=pg_environment(url),
            check=True,
        )
        with engine.begin() as conn:
            clean_restored(conn)
        engine.dispose()


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("backup", "restore"))
    parser.add_argument("path", type=Path)
    parser.add_argument("--tier", choices=RETENTION, default="daily")
    args = parser.parse_args()
    url = os.environ["DATABASE_URL"]
    if args.action == "backup":
        print(backup(url, args.path, args.tier))
    else:
        restore(url, args.path)
