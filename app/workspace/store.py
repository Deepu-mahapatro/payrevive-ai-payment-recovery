"""Private workspace metadata and synthetic runs. No gateway credentials here."""
import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from time import time

ROOT = Path(__file__).resolve().parents[2]


@contextmanager
def database():
    directory = Path(os.environ.get("PAYREVIVE_STATE", ROOT / ".workspace"))
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    connection = sqlite3.connect(directory / "workspace.db", timeout=10)
    connection.row_factory = sqlite3.Row
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def initialize():
    with database() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS activity(uid TEXT,event TEXT,created REAL);
        CREATE TABLE IF NOT EXISTS users(
            email TEXT PRIMARY KEY, salt BLOB, digest BLOB, owner INTEGER NOT NULL);
        CREATE UNIQUE INDEX IF NOT EXISTS one_owner ON users(owner) WHERE owner=1;
        CREATE TABLE IF NOT EXISTS sessions(
            token TEXT PRIMARY KEY, email TEXT, expires REAL);
        CREATE TABLE IF NOT EXISTS preferences(
            uid TEXT PRIMARY KEY, name TEXT, zone TEXT, source TEXT);
        CREATE TABLE IF NOT EXISTS checkout(
            order_id TEXT PRIMARY KEY, uid TEXT, amount INTEGER, created REAL);
        CREATE TABLE IF NOT EXISTS runs(
            id TEXT PRIMARY KEY, uid TEXT, state TEXT, requested INTEGER,
            completed INTEGER, created REAL, error TEXT, payload TEXT);
        """)
        db.execute("DELETE FROM sessions WHERE expires < ?", (time(),))
        db.execute("UPDATE runs SET state='interrupted' WHERE state='running'")


def simulation_rows(uid):
    with database() as db:
        batches = db.execute(
            "SELECT id,payload FROM runs WHERE uid=? AND state='complete' ORDER BY created DESC",
            (uid,),
        ).fetchall()
    result = []
    for batch in batches:
        for row in json.loads(batch["payload"]):
            row["batch_id"] = batch["id"]
            row.setdefault("attempts",1)
            if row.get("predicted_cause"):
                row.setdefault("prediction_id","lab-"+row["payment_id"])
            result.append(row)
    return result
