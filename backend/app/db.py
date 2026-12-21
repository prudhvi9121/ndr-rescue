"""Only keep the fields the operations queue needs."""
import os
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import Column, Integer, MetaData, String, Table, create_engine, select

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
engine = create_engine(os.getenv("DATABASE_URL") or f"sqlite:///{ROOT / 'queue.sqlite'}")
metadata = MetaData()

cases = Table(
    "open_cases", metadata,
    Column("ndr_id", String, primary_key=True),
    Column("awb", String, nullable=False, index=True),
    Column("brand", String, nullable=False),
    Column("reason", String, nullable=False),
    Column("attempt", Integer, nullable=False),
    Column("attempted_at", String, nullable=False),
    Column("payment", String, nullable=False),
    Column("language", String),
)
syncs = Table("snapshot", metadata, Column("updated_at", String, primary_key=True))


def save_snapshot(rows, database=engine):
    """Replace the read-only cache atomically after every page has arrived."""
    metadata.create_all(database)
    with database.begin() as connection:
        connection.execute(cases.delete())
        if rows:
            connection.execute(cases.insert(), rows)
        connection.execute(syncs.delete())
        connection.execute(syncs.insert().values(updated_at=datetime.now(timezone.utc).isoformat()))


def get_snapshot(database=engine):
    with database.connect() as connection:
        updated_at = connection.scalar(select(syncs.c.updated_at))
        query = select(cases).order_by(cases.c.attempted_at.desc(), cases.c.ndr_id)
        return {"updated_at": updated_at, "cases": connection.execute(query).mappings().all()}
