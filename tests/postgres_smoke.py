"""Run the integration suite in a disposable local PostgreSQL cluster, then restore its encrypted dump."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

from cryptography.fernet import Fernet
from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from backup import backup, restore


def main():
    with tempfile.TemporaryDirectory(prefix="sitewide-pg-") as directory:
        root = Path(directory)
        data = root / "cluster"
        env = {**os.environ, "PGHOST": str(root), "SITEWIDE_TEST_PG_SOCKET": str(root)}
        for key in ("PGUSER", "PGPORT", "PGPASSWORD", "PGSERVICE", "PGSERVICEFILE", "PGDATABASE"):
            env.pop(key, None)
        subprocess.run(
            ["initdb", "-D", data, "-A", "trust", "--no-locale", "-E", "UTF8"],
            env=env,
            stdout=subprocess.DEVNULL,
            check=True,
        )
        subprocess.run(
            [
                "pg_ctl",
                "-D",
                data,
                "-o",
                f"-c listen_addresses='' -k '{root}'",
                "-l",
                root / "postgres.log",
                "start",
            ],
            env=env,
            stdout=subprocess.DEVNULL,
            check=True,
        )
        try:
            for name in ("sitewide_fixture", "sitewide_restore"):
                subprocess.run(["createdb", name], env=env, check=True)
            subprocess.run(
                [sys.executable, "-m", "pytest", "-q", "backend/test_app.py"], env=env, cwd=ROOT, check=True
            )
            key = root / "backup.key"
            key.write_bytes(Fernet.generate_key())
            key.chmod(0o600)
            os.environ["BACKUP_KEY_FILE"] = str(key)
            url = "postgresql+psycopg2:///sitewide_fixture?host=" + str(root)
            output = url.replace("sitewide_fixture", "sitewide_restore")
            snap = backup(url, root / "backups", "daily")
            restore(output, snap)
            with create_engine(output).connect() as conn:
                assert conn.execute(text("SELECT count(*) FROM orders")).scalar() > 0
                assert conn.execute(text("SELECT count(*) FROM sessions")).scalar() == 0
            print("PostgreSQL encrypted dump/restore OK")
        finally:
            subprocess.run(
                ["pg_ctl", "-D", data, "stop", "-m", "fast"], env=env, stdout=subprocess.DEVNULL, check=True
            )


if __name__ == "__main__":
    main()
