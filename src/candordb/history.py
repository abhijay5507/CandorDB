import json
import os
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any


def metadata_path() -> str:
    url = os.getenv("METADATA_DATABASE_URL", "sqlite:///./data/candordb.sqlite3")
    if not url.startswith("sqlite:///"):
        raise ValueError("METADATA_DATABASE_URL must use SQLite for local history")
    return url.removeprefix("sqlite:///")


def _connect() -> sqlite3.Connection:
    path = metadata_path()
    if path != ":memory:":
        Path(path).expanduser().parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=5)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("CREATE TABLE IF NOT EXISTS interactions (id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, question TEXT NOT NULL, status TEXT NOT NULL, confidence REAL, sql TEXT, payload TEXT NOT NULL)")
    connection.execute("CREATE TABLE IF NOT EXISTS feedback (id INTEGER PRIMARY KEY, interaction_id INTEGER NOT NULL REFERENCES interactions(id) ON DELETE CASCADE, label TEXT NOT NULL, confirmed INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL)")
    columns = {row[1] for row in connection.execute("PRAGMA table_info(feedback)")}
    if "candidate_id" not in columns:
        connection.execute("ALTER TABLE feedback ADD COLUMN candidate_id TEXT")
    return connection


def save_interaction(question: str, response: dict[str, Any]) -> int:
    now = datetime.now(UTC)
    with _connect() as connection:
        connection.execute("DELETE FROM interactions WHERE created_at < ?", ((now - timedelta(days=30)).isoformat(),))
        cursor = connection.execute("INSERT INTO interactions(created_at, question, status, confidence, sql, payload) VALUES (?, ?, ?, ?, ?, ?)", (now.isoformat(), question, response["status"], response["confidence"], response.get("sql"), json.dumps(response, default=str)))
        return int(cursor.lastrowid)


def list_history(limit: int = 50) -> list[dict[str, Any]]:
    with _connect() as connection:
        connection.execute("DELETE FROM interactions WHERE created_at < ?", ((datetime.now(UTC) - timedelta(days=30)).isoformat(),))
        rows = connection.execute("SELECT id, created_at, question, status, confidence, sql, payload FROM interactions ORDER BY id DESC LIMIT ?", (max(1, min(limit, 100)),)).fetchall()
    return [{**dict(row), "payload": json.loads(row["payload"])} for row in rows]


def clear_history() -> None:
    with _connect() as connection:
        connection.execute("DELETE FROM interactions")


def save_feedback(interaction_id: int, label: str, confirmed: bool = False, candidate_id: str | None = None) -> None:
    if label not in {"correct", "incorrect", "unsure"}:
        raise ValueError("Feedback must be correct, incorrect, or unsure")
    with _connect() as connection:
        interaction = connection.execute("SELECT payload FROM interactions WHERE id = ?", (interaction_id,)).fetchone()
        if interaction is None:
            raise LookupError("Interaction not found")
        if candidate_id is not None:
            payload = json.loads(interaction["payload"])
            candidates = payload.get("candidate_diagnostics", [])
            if not any(candidate.get("candidate_id") == candidate_id and candidate.get("success") for candidate in candidates):
                raise ValueError("Candidate feedback must reference an executed candidate in this interaction")
        connection.execute("INSERT INTO feedback(interaction_id, label, confirmed, created_at, candidate_id) VALUES (?, ?, ?, ?, ?)", (interaction_id, label, int(confirmed), datetime.now(UTC).isoformat(), candidate_id))


def candidate_feedback_records() -> list[dict[str, Any]]:
    with _connect() as connection:
        rows = connection.execute(
            "SELECT interactions.question, feedback.candidate_id, feedback.label, interactions.payload "
            "FROM feedback JOIN interactions ON interactions.id = feedback.interaction_id "
            "WHERE feedback.confirmed = 1 AND feedback.label IN ('correct', 'incorrect') AND feedback.candidate_id IS NOT NULL"
        ).fetchall()
    records = []
    for row in rows:
        payload = json.loads(row["payload"])
        feature_row = next((feature for feature in payload.get("features", []) if feature.get("candidate_id") == row["candidate_id"]), None)
        candidate = next((item for item in payload.get("candidate_diagnostics", []) if item.get("candidate_id") == row["candidate_id"]), None)
        if feature_row is None or candidate is None:
            continue
        records.append({
            "question": row["question"],
            "database": payload.get("database_id", f"local-interaction-{row['candidate_id']}"),
            "candidate_id": row["candidate_id"],
            "selected": candidate.get("selected", False),
            "features": {key: value for key, value in feature_row.items() if key != "candidate_id"},
            "label": int(row["label"] == "correct"),
            "label_source": "human_confirmed",
        })
    return records
