"""Only keep the fields the operations queue needs."""
import os
from datetime import datetime, timezone

from sqlalchemy import JSON, Column, Float, Integer, MetaData, String, Table, create_engine, select

from .config import ROOT, load_settings

APP_ENV = load_settings()
engine = create_engine(os.getenv("DATABASE_URL") or f"sqlite:///{ROOT / 'queue.sqlite'}")
metadata = MetaData()

def report_table(name):
    return Table(
        name, metadata,
        Column("ndr_id", String, primary_key=True),
        Column("awb", String, nullable=False, index=True),
        Column("brand", String, nullable=False),
        Column("reason", String, nullable=False),
        Column("attempt", Integer, nullable=False),
        Column("attempted_at", String, nullable=False),
        Column("payment", String, nullable=False),
        Column("language", String),
    )


cases = report_table("open_cases")
history = report_table("report_history")
checks = Table("shipment_checks", metadata,
               Column("awb", String, primary_key=True), Column("events", JSON, nullable=False),
               Column("checked_at", Float, nullable=False))
totals = Table("tms_totals", metadata, Column("id", Integer, primary_key=True),
               Column("open", Integer), Column("closed", Integer), Column("checked_at", Float))
syncs = Table("snapshot", metadata, Column("updated_at", String, primary_key=True))
chats = Table(
    "conversations", metadata,
    Column("ndr_id", String, primary_key=True),
    Column("awb", String, nullable=False),
    Column("revision", Integer, nullable=False),
    Column("state", JSON, nullable=False),
)
pace = Table("tms_pace", metadata, Column("id", Integer, primary_key=True),
             Column("next_request", Float, nullable=False))
feed = Table(
    "ndr_feed", metadata, Column("id", Integer, primary_key=True),
    Column("since", Float, nullable=False), Column("cursor", Integer, nullable=False),
    Column("step", Integer, nullable=False), Column("pages", Integer, nullable=False),
    Column("checked_at", Float), Column("error", String),
)
outreach = Table(
    "outreach", metadata, Column("ndr_id", String, primary_key=True),
    Column("detected_at", Float, nullable=False), Column("deadline", Float, nullable=False),
    Column("result", String, nullable=False), Column("retry_at", Float),
    Column("opened_at", Float),
)


def remember_reports(connection, ndr_id=None):
    """Keep the first sanitized version of every report across queue replacement."""
    new = select(cases).where(~select(history.c.ndr_id).where(history.c.ndr_id == cases.c.ndr_id).exists())
    if ndr_id is not None:
        new = new.where(cases.c.ndr_id == ndr_id)
    connection.execute(history.insert().from_select(history.c.keys(), new))


def touch_snapshot(connection):
    connection.execute(syncs.delete())
    connection.execute(syncs.insert().values(updated_at=datetime.now(timezone.utc).isoformat()))


def retire_report(connection, ndr_id):
    """Archive just the verified attempt, even if another attempt uses the same AWB."""
    remember_reports(connection, ndr_id)
    if connection.execute(cases.delete().where(cases.c.ndr_id == ndr_id)).rowcount:
        touch_snapshot(connection)


def replace_snapshot(connection, rows):
    """Publish a complete queue in the caller's transaction, retaining prior attempts."""
    remember_reports(connection)
    connection.execute(cases.delete())
    if rows:
        connection.execute(cases.insert(), rows)
        remember_reports(connection)
    touch_snapshot(connection)


def save_snapshot(rows, database=engine):
    metadata.create_all(database)
    with database.begin() as connection:
        replace_snapshot(connection, rows)


def queue_status(status, address_verified, timer=None):
    if status == "collecting" and timer and "reminded_at" in timer and "due_at" in timer:
        return "reminded"
    if status == "updated" or (address_verified and status == "collecting"):
        return "awaiting_delivery"
    return status


def chat_statuses(connection):
    summary = select(chats.c.ndr_id, chats.c.state["status"].as_string(),
                     chats.c.state["address_verified"].as_boolean(), chats.c.state["followup"])
    return {ndr: queue_status(status, verified, timer)
            for ndr, status, verified, timer in connection.execute(summary)}


def get_snapshot(database=engine):
    with database.connect() as connection:
        updated_at = connection.scalar(select(syncs.c.updated_at))
        query = select(cases).order_by(cases.c.attempted_at.desc(), cases.c.ndr_id)
        contacts = {row["ndr_id"]: dict(row) for row in connection.execute(select(outreach)).mappings()}
        statuses = chat_statuses(connection)
        rows = [dict(row, chat_status=statuses.get(row.ndr_id), outreach=contacts.get(row.ndr_id))
                for row in connection.execute(query).mappings()]
        return {"updated_at": updated_at, "cases": rows}
