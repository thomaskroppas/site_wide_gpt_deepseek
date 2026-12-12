"""Transactional forward migrations for new installations and the original SQLite schema."""

from pathlib import Path

from sqlalchemy import inspect, text

ROOT = Path(__file__).with_name("migrations")


def migrate(engine):
    dialect = engine.dialect.name
    if dialect not in {"sqlite", "postgresql"}:
        raise RuntimeError("Supported databases: SQLite, PostgreSQL")
    with engine.begin() as conn:
        if dialect == "sqlite":
            conn.exec_driver_sql("BEGIN IMMEDIATE")
        else:
            conn.exec_driver_sql("SELECT pg_advisory_xact_lock(6193401)")
        conn.exec_driver_sql("CREATE TABLE IF NOT EXISTS schema_versions (version INTEGER PRIMARY KEY)")
        applied = list(conn.execute(text("SELECT version FROM schema_versions ORDER BY version")).scalars())
        revisions = sorted({int(p.name.split(".")[0]) for p in ROOT.glob("*.sql")})
        if applied != revisions[: len(applied)]:
            raise RuntimeError("Unsupported database revision")
        for rev in revisions[len(applied) :]:
            prefix = f"{rev:03d}"
            path = ROOT / f"{prefix}.{dialect}.sql"
            if not path.exists():
                path = ROOT / f"{prefix}.sql"
            for statement in path.read_text().split(";"):
                if statement.strip():
                    conn.exec_driver_sql(statement)
            if rev == 1 and "removed_at" not in {c["name"] for c in inspect(conn).get_columns("sites")}:
                conn.exec_driver_sql("ALTER TABLE sites ADD COLUMN removed_at TIMESTAMP")
            conn.execute(text("INSERT INTO schema_versions(version) VALUES (:v)"), {"v": rev})


if __name__ == "__main__":
    from db import engine

    migrate(engine)
