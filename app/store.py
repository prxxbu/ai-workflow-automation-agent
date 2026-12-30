"""SQLite approval queue and atomic, idempotent simulated task creation."""
from contextlib import contextmanager
from pathlib import Path
import sqlite3
import uuid


class ProposalStore:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS proposals (
                    id TEXT PRIMARY KEY, case_id TEXT NOT NULL,
                    action TEXT NOT NULL, reason TEXT NOT NULL, policy_version TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('pending','approved','rejected')),
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(case_id, action, policy_version)
                );
                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY, proposal_id TEXT NOT NULL UNIQUE,
                    case_id TEXT NOT NULL, action TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY(proposal_id) REFERENCES proposals(id)
                );
                CREATE TABLE IF NOT EXISTS audit_events (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    proposal_id TEXT NOT NULL REFERENCES proposals(id),
                    event TEXT NOT NULL CHECK(event IN ('prepared','approved','rejected')),
                    occurred_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
            """)

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def prepare(self, outcome: dict) -> dict:
        with self.connection() as db:
            inserted = db.execute(
                "INSERT OR IGNORE INTO proposals(id,case_id,action,reason,policy_version,status) VALUES(?,?,?,?,?,'pending')",
                (uuid.uuid4().hex, outcome["case_id"], outcome["action"], outcome["reason"], outcome["policy_version"])
            )
            row = db.execute("SELECT * FROM proposals WHERE case_id=? AND action=? AND policy_version=?",
                             (outcome["case_id"], outcome["action"], outcome["policy_version"])).fetchone()
            if inserted.rowcount == 1:
                db.execute("INSERT INTO audit_events(proposal_id,event) VALUES(?,?)",
                           (row["id"], "prepared"))
            return dict(row)

    def list_audit_events(self, limit: int = 100):
        if not 1 <= limit <= 200:
            raise ValueError("Audit limit must be between 1 and 200")
        with self.connection() as db:
            return [dict(row) for row in db.execute(
                "SELECT * FROM audit_events ORDER BY sequence DESC LIMIT ?", (limit,)
            ).fetchall()]

    def list_proposals(self):
        with self.connection() as db:
            return [dict(r) for r in db.execute("SELECT * FROM proposals ORDER BY created_at DESC, id").fetchall()]

    def list_tasks(self):
        with self.connection() as db:
            return [dict(r) for r in db.execute("SELECT * FROM tasks ORDER BY created_at DESC, id").fetchall()]

    def decide(self, proposal_id: str, decision: str):
        if decision not in {"approve", "reject"}:
            raise ValueError("Invalid decision")
        with self.connection() as db:
            # Serialize competing approvals/rejections in one transaction.
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM proposals WHERE id=?", (proposal_id,)).fetchone()
            if row is None:
                raise KeyError(proposal_id)
            target = "approved" if decision == "approve" else "rejected"
            if row["status"] not in {"pending", target}:
                raise ValueError("This proposal already has a different final decision")
            if row["status"] == "pending":
                db.execute("UPDATE proposals SET status=? WHERE id=?", (target, proposal_id))
                db.execute("INSERT INTO audit_events(proposal_id,event) VALUES(?,?)",
                           (proposal_id, target))
                if target == "approved":
                    db.execute("INSERT INTO tasks(id,proposal_id,case_id,action) VALUES(?,?,?,?)",
                               (uuid.uuid4().hex, proposal_id, row["case_id"], row["action"]))
            current = dict(db.execute("SELECT * FROM proposals WHERE id=?", (proposal_id,)).fetchone())
            task = db.execute("SELECT * FROM tasks WHERE proposal_id=?", (proposal_id,)).fetchone()
            return {"proposal": current, "task": dict(task) if task else None}
