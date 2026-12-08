"""SQLite storage: customers' policies and every version of them, the health plans and health policies.

Tables from older versions of the app (complaints, post-hospitalisation trackers, court cases) are left in place in an
existing database but are no longer created or read.
"""

import logging
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import date, datetime

from pydantic import ValidationError

from app.config import db_path
from app.models import CustomerPolicy, CustomerVersion, Plan, PolicyTerms, PolicyVersion, SavedPolicy

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS policies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    terms_json TEXT NOT NULL,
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
CREATE TABLE IF NOT EXISTS customer_policies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    version INTEGER NOT NULL DEFAULT 0,
    data_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS customer_versions (
    policy_id INTEGER NOT NULL,
    version INTEGER NOT NULL,
    data_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (policy_id, version)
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


# ---------------------------------------------------------------- customers' policies (every line of business)

EMPTY = "{}"  # a reserved row whose policy is still being made


def reserve_customer_policy(prefix: str, year: int) -> tuple[int, str]:
    """An id and policy number for a policy about to be issued (the number is printed on its documents)."""
    now = _now()
    with connect() as conn:
        cur = conn.execute("INSERT INTO customer_policies (version, data_json, created_at, updated_at) VALUES (0, ?, ?, ?)",
                           (EMPTY, now, now))
        policy_id = int(cur.lastrowid)
    return policy_id, f"{prefix}-{year}-{policy_id:06d}"


def _customer(row: sqlite3.Row) -> CustomerPolicy:
    policy = CustomerPolicy.model_validate_json(row["data_json"])
    return policy.model_copy(update={"id": row["id"], "created_at": row["created_at"], "updated_at": row["updated_at"]})


def save_customer_policy(policy: CustomerPolicy, versions: list[CustomerVersion], expected_version: int) -> CustomerPolicy:
    """Write the policy and its new versions together. `expected_version` is the version it was changed from (0 for a
    new policy): if someone else changed it meanwhile, nothing is written."""
    now = _now()
    with connect() as conn:
        cur = conn.execute("UPDATE customer_policies SET version = ?, data_json = ?, updated_at = ? WHERE id = ? AND "
                           "version = ?", (policy.version, policy.model_dump_json(exclude={"created_at", "updated_at"}),
                                           now, policy.id, expected_version))
        if cur.rowcount == 0:
            raise ValueError("This policy was changed meanwhile. Reload it and try again.")
        conn.executemany("INSERT INTO customer_versions (policy_id, version, data_json, created_at) VALUES (?, ?, ?, ?)",
                         [(policy.id, v.version, v.model_dump_json(exclude={"created_at"}), now) for v in versions])
        row = conn.execute("SELECT * FROM customer_policies WHERE id = ?", (policy.id,)).fetchone()
    return _customer(row)


def get_customer_policy(policy_id: int) -> CustomerPolicy | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM customer_policies WHERE id = ? AND data_json != ?", (policy_id, EMPTY)).fetchone()
    return _customer(row) if row else None


def list_customer_policies() -> list[CustomerPolicy]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM customer_policies WHERE data_json != ? ORDER BY updated_at DESC, id DESC",
                            (EMPTY,)).fetchall()
    return _readable(rows, _customer)


def delete_customer_policy(policy_id: int) -> bool:
    with connect() as conn:
        conn.execute("DELETE FROM customer_versions WHERE policy_id = ?", (policy_id,))
        return conn.execute("DELETE FROM customer_policies WHERE id = ?", (policy_id,)).rowcount > 0


def _customer_version(row: sqlite3.Row) -> CustomerVersion:
    return CustomerVersion.model_validate_json(row["data_json"]).model_copy(update={"created_at": row["created_at"]})


def list_customer_versions(policy_id: int) -> list[CustomerVersion]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM customer_versions WHERE policy_id = ? ORDER BY version", (policy_id,)).fetchall()
    return _readable(rows, _customer_version)


def all_customer_versions() -> list[tuple[int, CustomerVersion]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM customer_versions ORDER BY policy_id, version").fetchall()
    return _readable(rows, lambda r: (r["policy_id"], _customer_version(r)))
