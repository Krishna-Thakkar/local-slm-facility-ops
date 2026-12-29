"""SQLite storage for work orders and conversation turns."""
import json
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from app.data import IST

SCHEMA = """
CREATE TABLE IF NOT EXISTS work_orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    building_id TEXT NOT NULL, sop_id TEXT NOT NULL, priority TEXT NOT NULL, team TEXT NOT NULL,
    incident_start TEXT NOT NULL, incident_end TEXT NOT NULL, description TEXT NOT NULL,
    session_id TEXT NOT NULL, created_at TEXT NOT NULL,
    UNIQUE (building_id, sop_id, incident_start)
);
CREATE TABLE IF NOT EXISTS turns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL, message TEXT NOT NULL, answer TEXT NOT NULL,
    facts TEXT NOT NULL, incident TEXT
);
CREATE INDEX IF NOT EXISTS turns_by_session ON turns (session_id, id);
"""


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with closing(self._connect()) as db:
            db.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        return db

    def create_work_order(self, incident, session_id: str) -> tuple[dict, bool]:
        """Insert once per incident. Returns (work order, whether it is new)."""
        key = (incident.building_id, incident.sop_id, incident.start.isoformat())
        description = " ".join(filter(None, [incident.evidence, incident.caution]))
        with closing(self._connect()) as db, db:
            cursor = db.execute(
                "INSERT OR IGNORE INTO work_orders (building_id, sop_id, incident_start, "
                "incident_end, priority, team, description, session_id, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (*key, incident.end.isoformat(), incident.priority, incident.team, description,
                 session_id, datetime.now(IST).isoformat(timespec="seconds")),
            )
            row = db.execute(
                "SELECT * FROM work_orders WHERE building_id=? AND sop_id=? AND incident_start=?",
                key,
            ).fetchone()
            return dict(row), cursor.rowcount == 1

    def work_orders(self) -> list[dict]:
        with closing(self._connect()) as db:
            return [dict(r) for r in db.execute("SELECT * FROM work_orders ORDER BY id")]

    def add_turn(self, session_id, message, answer, facts: list[str], incident: str | None):
        with closing(self._connect()) as db, db:
            db.execute(
                "INSERT INTO turns (session_id, message, answer, facts, incident) "
                "VALUES (?, ?, ?, ?, ?)",
                (session_id, message, answer, json.dumps(facts), incident),
            )

    def turns(self, session_id: str, limit: int = 20) -> list[dict]:
        """The most recent turns, oldest first."""
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT * FROM turns WHERE session_id=? ORDER BY id DESC LIMIT ?",
                (session_id, limit),
            ).fetchall()
        return [dict(r) | {"facts": json.loads(r["facts"])} for r in reversed(rows)]
