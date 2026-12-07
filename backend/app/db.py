"""SQLite storage for saved policies and their versions, plans, complaint trackers, post-hospitalisation bills
and court cases.

Uploaded documents are never stored: only the policy terms the user confirms.
"""

import logging
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import date, datetime

from pydantic import ValidationError

from app.config import db_path
from app.models import Case, ComplaintData, Plan, PolicyTerms, PolicyVersion, PostHospData, SavedPolicy

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS policies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    terms_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS complaints (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    data_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS post_hosp (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    data_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS plans (
    id TEXT PRIMARY KEY,
    data_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS policy_versions (
    policy_id INTEGER NOT NULL,
    version INTEGER NOT NULL,
    effective_from TEXT NOT NULL,
    kind TEXT NOT NULL,
    terms_json TEXT NOT NULL,
    premium REAL,
    document TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    PRIMARY KEY (policy_id, version)
);
CREATE TABLE IF NOT EXISTS cases (
    id TEXT PRIMARY KEY,
    data_json TEXT NOT NULL,
    source TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(SCHEMA)
        yield conn
        conn.commit()
    finally:
        conn.close()


def _readable(rows, parse: Callable):
    """Parse each row; skip (and log) a row saved by an older version that no longer reads, instead of failing the list."""
    out = []
    for row in rows:
        try:
            out.append(parse(row))
        except (ValidationError, ValueError) as exc:
            log.warning("Skipped an unreadable saved row (id %s): %s", row["id"] if "id" in row.keys() else "?", exc)
    return out


# ---------------------------------------------------------------- policies

def _policy(row: sqlite3.Row) -> SavedPolicy:
    return SavedPolicy(id=row["id"], name=row["name"], terms=PolicyTerms.model_validate_json(row["terms_json"]),
                       created_at=row["created_at"], updated_at=row["updated_at"])


def create_policy(name: str, terms: PolicyTerms) -> SavedPolicy:
    now = _now()
    with connect() as conn:
        cur = conn.execute("INSERT INTO policies (name, terms_json, created_at, updated_at) VALUES (?, ?, ?, ?)",
                           (name, terms.model_dump_json(), now, now))
        row = conn.execute("SELECT * FROM policies WHERE id = ?", (cur.lastrowid,)).fetchone()
    return _policy(row)


def list_policies() -> list[SavedPolicy]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM policies ORDER BY updated_at DESC, id DESC").fetchall()
    return _readable(rows, _policy)


def get_policy(policy_id: int) -> SavedPolicy | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM policies WHERE id = ?", (policy_id,)).fetchone()
    return _policy(row) if row else None


def update_policy(policy_id: int, name: str, terms: PolicyTerms) -> SavedPolicy | None:
    with connect() as conn:
        cur = conn.execute("UPDATE policies SET name = ?, terms_json = ?, updated_at = ? WHERE id = ?",
                           (name, terms.model_dump_json(), _now(), policy_id))
        if cur.rowcount == 0:
            return None
        row = conn.execute("SELECT * FROM policies WHERE id = ?", (policy_id,)).fetchone()
    return _policy(row)


def delete_policy(policy_id: int) -> bool:
    with connect() as conn:
        conn.execute("DELETE FROM policy_versions WHERE policy_id = ?", (policy_id,))
        return conn.execute("DELETE FROM policies WHERE id = ?", (policy_id,)).rowcount > 0


# ---------------------------------------------------------------- policy versions (endorsements)

def _version(row: sqlite3.Row) -> PolicyVersion:
    return PolicyVersion(version=row["version"], effective_from=row["effective_from"], kind=row["kind"],
                         terms=PolicyTerms.model_validate_json(row["terms_json"]), premium=row["premium"],
                         document=row["document"], created_at=row["created_at"])


def list_versions(policy_id: int) -> list[PolicyVersion]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM policy_versions WHERE policy_id = ? ORDER BY version", (policy_id,)).fetchall()
    return _readable(rows, _version)


def add_version(policy_id: int, effective_from: date, kind: str, terms: PolicyTerms, premium: float | None,
                document: str = "") -> PolicyVersion:
    with connect() as conn:
        last = conn.execute("SELECT MAX(version) FROM policy_versions WHERE policy_id = ?", (policy_id,)).fetchone()[0]
        version = (last or 0) + 1
        conn.execute("INSERT INTO policy_versions (policy_id, version, effective_from, kind, terms_json, premium, document,"
                     " created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                     (policy_id, version, effective_from.isoformat(), kind, terms.model_dump_json(), premium, document,
                      _now()))
        row = conn.execute("SELECT * FROM policy_versions WHERE policy_id = ? AND version = ?",
                           (policy_id, version)).fetchone()
    return _version(row)


def version_on(policy_id: int, on: date) -> PolicyVersion | None:
    """The version in force on a date: the latest one that took effect on or before it."""
    candidates = [v for v in list_versions(policy_id) if v.effective_from <= on]
    return candidates[-1] if candidates else None


# ---------------------------------------------------------------- insurer plans

def list_plans() -> list[Plan]:
    from app.products.plans import default_plans

    with connect() as conn:
        if conn.execute("SELECT COUNT(*) FROM plans").fetchone()[0] == 0:
            # Two first requests can both find the table empty: the second one's inserts are skipped, not an error.
            for plan in default_plans():
                conn.execute("INSERT OR IGNORE INTO plans (id, data_json, updated_at) VALUES (?, ?, ?)",
                             (plan.id, plan.model_dump_json(), _now()))
        rows = conn.execute("SELECT * FROM plans ORDER BY rowid").fetchall()
    return _readable(rows, lambda r: Plan.model_validate_json(r["data_json"]))


def get_plan(plan_id: str) -> Plan | None:
    return next((p for p in list_plans() if p.id == plan_id), None)


def save_plan(plan: Plan) -> Plan:
    list_plans()  # seed first, so saving one plan does not hide the defaults
    with connect() as conn:
        conn.execute("INSERT INTO plans (id, data_json, updated_at) VALUES (?, ?, ?) ON CONFLICT(id) DO UPDATE SET "
                     "data_json = excluded.data_json, updated_at = excluded.updated_at",
                     (plan.id, plan.model_dump_json(), _now()))
    return plan


def delete_plan(plan_id: str) -> bool:
    with connect() as conn:
        return conn.execute("DELETE FROM plans WHERE id = ?", (plan_id,)).rowcount > 0


def reset_plans() -> list[Plan]:
    with connect() as conn:
        conn.execute("DELETE FROM plans")
    return list_plans()


# ---------------------------------------------------------------- complaints

def create_complaint(data: ComplaintData) -> int:
    now = _now()
    with connect() as conn:
        cur = conn.execute("INSERT INTO complaints (data_json, created_at, updated_at) VALUES (?, ?, ?)",
                           (data.model_dump_json(), now, now))
        return int(cur.lastrowid)


def list_complaints() -> list[tuple[int, ComplaintData]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM complaints ORDER BY id DESC").fetchall()
    return _readable(rows, lambda r: (r["id"], ComplaintData.model_validate_json(r["data_json"])))


def get_complaint(complaint_id: int) -> ComplaintData | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM complaints WHERE id = ?", (complaint_id,)).fetchone()
    return ComplaintData.model_validate_json(row["data_json"]) if row else None


def update_complaint(complaint_id: int, data: ComplaintData) -> bool:
    with connect() as conn:
        cur = conn.execute("UPDATE complaints SET data_json = ?, updated_at = ? WHERE id = ?",
                           (data.model_dump_json(), _now(), complaint_id))
        return cur.rowcount > 0


def delete_complaint(complaint_id: int) -> bool:
    with connect() as conn:
        return conn.execute("DELETE FROM complaints WHERE id = ?", (complaint_id,)).rowcount > 0


# ---------------------------------------------------------------- cases

def upsert_cases(cases: list[Case], source: str) -> int:
    with connect() as conn:
        conn.executemany(
            "INSERT INTO cases (id, data_json, source) VALUES (?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET data_json = excluded.data_json, source = excluded.source",
            [(c.id, c.model_dump_json(), source) for c in cases])
    return len(cases)


def list_cases() -> list[Case]:
    with connect() as conn:
        rows = conn.execute("SELECT id, data_json FROM cases ORDER BY id").fetchall()
    return _readable(rows, lambda r: Case.model_validate_json(r["data_json"]))


# ---------------------------------------------------------------- post-hospitalisation bill trackers

def create_post_hosp(data: PostHospData) -> int:
    now = _now()
    with connect() as conn:
        cur = conn.execute("INSERT INTO post_hosp (data_json, created_at, updated_at) VALUES (?, ?, ?)",
                           (data.model_dump_json(), now, now))
        return int(cur.lastrowid)


def list_post_hosp() -> list[tuple[int, PostHospData]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM post_hosp ORDER BY id DESC").fetchall()
    return _readable(rows, lambda r: (r["id"], PostHospData.model_validate_json(r["data_json"])))


def update_post_hosp(tracker_id: int, data: PostHospData) -> bool:
    with connect() as conn:
        cur = conn.execute("UPDATE post_hosp SET data_json = ?, updated_at = ? WHERE id = ?",
                           (data.model_dump_json(), _now(), tracker_id))
        return cur.rowcount > 0


def delete_post_hosp(tracker_id: int) -> bool:
    with connect() as conn:
        return conn.execute("DELETE FROM post_hosp WHERE id = ?", (tracker_id,)).rowcount > 0
