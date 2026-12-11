"""SQLite record of every proposal and decision. This is what makes re-runs safe."""
import json
import sqlite3
from datetime import datetime, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS proposals (
    id TEXT PRIMARY KEY,
    status TEXT NOT NULL,          -- pending, applied, rejected, failed, withdrawn
    body TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    message TEXT NOT NULL DEFAULT '',
    created_account TEXT NOT NULL DEFAULT '',
    first_seen TEXT NOT NULL,
    decided_at TEXT NOT NULL DEFAULT '',
    edits TEXT NOT NULL DEFAULT '{}'   -- values typed in by hand, kept across daily runs
);
CREATE TABLE IF NOT EXISTS confirmations (
    account_id TEXT PRIMARY KEY, confirmed_on TEXT NOT NULL   -- when the customer last confirmed their details
);
CREATE TABLE IF NOT EXISTS copies (system TEXT PRIMARY KEY, body TEXT NOT NULL);  -- modeled downstream tools
CREATE TABLE IF NOT EXISTS logs (system TEXT PRIMARY KEY, at TEXT NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY, at TEXT NOT NULL, summary TEXT NOT NULL
);
"""


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


class Store:
    def __init__(self, path):
        if str(path) != ":memory:":
            path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        if "edits" not in {r["name"] for r in self.db.execute("PRAGMA table_info(proposals)")}:  # older file
            self.db.execute("ALTER TABLE proposals ADD COLUMN edits TEXT NOT NULL DEFAULT '{}'")

    def close(self):
        self.db.close()

    def sync(self, proposals):
        """Save this run's proposals. Decided items are never reopened."""
        counts = {"new": 0, "still_open": 0, "already_decided": 0, "withdrawn": 0}
        with self.db:
            for p in proposals:
                row = self.get(p["id"])
                if row is None:
                    self.db.execute("INSERT INTO proposals (id, status, body, first_seen) VALUES (?, 'pending', ?, ?)",
                                    (p["id"], json.dumps(p), now()))
                    counts["new"] += 1
                elif row["status"] in ("applied", "rejected"):
                    counts["already_decided"] += 1
                else:  # pending, failed or withdrawn: refresh the evidence
                    self.db.execute(
                        "UPDATE proposals SET body = ?, status = CASE status WHEN 'withdrawn' THEN 'pending' "
                        "ELSE status END WHERE id = ?", (json.dumps(p), p["id"]))
                    counts["still_open"] += 1
            # A proposal nobody decided, that the data no longer supports, leaves the queue.
            # A failed item that already created an account stays, because it needs a retry.
            current = {p["id"] for p in proposals}
            # Customer updates come from a person, not from this run, so they stay too.
            for row in self.db.execute("SELECT id FROM proposals WHERE "
                                       "json_extract(body, '$.kind') IS NOT 'contact_update' AND (status = 'pending' "
                                       "OR (status = 'failed' AND created_account = ''))").fetchall():
                if row["id"] not in current:
                    self.db.execute("UPDATE proposals SET status = 'withdrawn' WHERE id = ?", (row["id"],))
                    counts["withdrawn"] += 1
        return counts

    def get(self, proposal_id):
        row = self.db.execute("SELECT * FROM proposals WHERE id = ?", (proposal_id,)).fetchone()
        return self._row(row) if row else None

    def all(self):
        return [self._row(r) for r in self.db.execute("SELECT * FROM proposals ORDER BY rowid")]

    @staticmethod
    def _row(row):
        return {**dict(row), "body": json.loads(row["body"]), "edits": json.loads(row["edits"])}

    def decide(self, proposal_id, status, reason="", message=""):
        with self.db:
            self.db.execute("UPDATE proposals SET status = ?, reason = ?, message = ?, decided_at = ? WHERE id = ?",
                            (status, reason, message, now(), proposal_id))

    def remember_created(self, proposal_id, account_id):
        """Saved right after a create, so a retry never creates a second account."""
        with self.db:
            self.db.execute("UPDATE proposals SET created_account = ? WHERE id = ?", (account_id, proposal_id))

    def save_edits(self, proposal_id, edits):
        with self.db:
            self.db.execute("UPDATE proposals SET edits = ? WHERE id = ?", (json.dumps(edits), proposal_id))

    def add(self, proposal):
        """Queue one proposal. Returns False if the same one is already here."""
        with self.db:
            return self.db.execute("INSERT OR IGNORE INTO proposals (id, status, body, first_seen) "
                                   "VALUES (?, 'pending', ?, ?)", (proposal["id"], json.dumps(proposal), now())).rowcount == 1

    def confirm(self, account_id):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO confirmations VALUES (?, ?)", (account_id, now()[:10]))

    def confirmed(self):
        return {r["account_id"]: r["confirmed_on"] for r in self.db.execute("SELECT * FROM confirmations")}

    def save_copy(self, system, accounts):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO copies VALUES (?, ?)", (system, json.dumps(accounts)))

    def load_copy(self, system):
        row = self.db.execute("SELECT body FROM copies WHERE system = ?", (system,)).fetchone()
        return json.loads(row["body"]) if row else {}

    def save_log(self, system, log):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO logs VALUES (?, ?, ?)", (system, now(), json.dumps(log)))

    def load_logs(self):
        return {r["system"]: {"at": r["at"], **json.loads(r["body"])} for r in self.db.execute("SELECT * FROM logs")}

    def log_run(self, summary):
        with self.db:
            self.db.execute("INSERT INTO runs (at, summary) VALUES (?, ?)", (now(), json.dumps(summary)))

    def last_run(self):
        row = self.db.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()
        return {"at": row["at"], **json.loads(row["summary"])} if row else None
