from __future__ import annotations
import json, sqlite3, threading
from pathlib import Path
from ..domain.models import Session, Message, ReplySuggestion, GenerationTask, UserPreference, now_iso

MIGRATIONS = [
"""
CREATE TABLE IF NOT EXISTS sessions(
 id TEXT PRIMARY KEY, name TEXT NOT NULL, session_type TEXT NOT NULL DEFAULT 'private',
 authorized INTEGER NOT NULL DEFAULT 0, auto_generate INTEGER NOT NULL DEFAULT 0,
 created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS messages(
 id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
 sender TEXT, content TEXT, message_type TEXT, timestamp TEXT, direction TEXT,
 external_id TEXT, fingerprint TEXT NOT NULL UNIQUE);
CREATE INDEX IF NOT EXISTS idx_messages_session_time ON messages(session_id, timestamp);
CREATE TABLE IF NOT EXISTS generation_tasks(
 id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
 trigger_message_id TEXT NOT NULL, generation_id TEXT NOT NULL, status TEXT NOT NULL,
 created_at TEXT, completed_at TEXT, error_message TEXT);
CREATE INDEX IF NOT EXISTS idx_tasks_session ON generation_tasks(session_id, created_at);
CREATE TABLE IF NOT EXISTS reply_suggestions(
 id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
 trigger_message_id TEXT NOT NULL, generation_id TEXT NOT NULL, style TEXT NOT NULL,
 original_text TEXT NOT NULL, edited_text TEXT, created_at TEXT);
CREATE INDEX IF NOT EXISTS idx_sugg_session_gen ON reply_suggestions(session_id, generation_id);
CREATE TABLE IF NOT EXISTS user_preferences(id INTEGER PRIMARY KEY CHECK(id=1), data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS app_settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
""",
]

class Repository:
    def __init__(self, path: str | Path):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.migrate()

    def migrate(self):
        with self._lock, self.conn:
            self.conn.execute("CREATE TABLE IF NOT EXISTS schema_version(version INTEGER NOT NULL)")
            row = self.conn.execute("SELECT version FROM schema_version").fetchone()
            cur = row[0] if row else 0
            for i, sql in enumerate(MIGRATIONS[cur:], start=cur + 1):
                self.conn.executescript(sql)
                if cur == 0 and i == 1:
                    self.conn.execute("INSERT INTO schema_version VALUES(?)", (i,))
                else:
                    self.conn.execute("UPDATE schema_version SET version=?", (i,))

    def close(self):
        with self._lock: self.conn.close()

    # sessions
    def upsert_session(self, s: Session) -> Session:
        with self._lock, self.conn:
            self.conn.execute(
                "INSERT INTO sessions(id,name,session_type,authorized,auto_generate,created_at,updated_at)"
                " VALUES(?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,"
                " session_type=excluded.session_type, updated_at=excluded.updated_at",
                (s.id, s.name, s.session_type, int(s.authorized), int(s.auto_generate), s.created_at, now_iso()))
        return self.get_session(s.id)

    def get_session(self, sid: str) -> Session | None:
        r = self.conn.execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone()
        return self._to_session(r) if r else None

    def list_sessions(self) -> list[Session]:
        return [self._to_session(r) for r in self.conn.execute("SELECT * FROM sessions ORDER BY name")]

    @staticmethod
    def _to_session(r) -> Session:
        return Session(id=r["id"], name=r["name"], session_type=r["session_type"],
                       authorized=bool(r["authorized"]), auto_generate=bool(r["auto_generate"]),
                       created_at=r["created_at"], updated_at=r["updated_at"])

    def set_authorized(self, sid: str, authorized: bool, auto_generate: bool | None = None):
        with self._lock, self.conn:
            if auto_generate is None:
                self.conn.execute("UPDATE sessions SET authorized=?,updated_at=? WHERE id=?",
                                  (int(authorized), now_iso(), sid))
            else:
                self.conn.execute("UPDATE sessions SET authorized=?,auto_generate=?,updated_at=? WHERE id=?",
                                  (int(authorized), int(auto_generate), now_iso(), sid))

    # messages
    def add_message(self, m: Message) -> bool:
        """False if duplicate fingerprint."""
        with self._lock:
            try:
                with self.conn:
                    self.conn.execute(
                        "INSERT INTO messages(id,session_id,sender,content,message_type,timestamp,direction,external_id,fingerprint)"
                        " VALUES(?,?,?,?,?,?,?,?,?)",
                        (m.id, m.session_id, m.sender, m.content, m.message_type, m.timestamp,
                         m.direction, m.external_id, m.fingerprint))
                return True
            except sqlite3.IntegrityError:
                return False

    def recent_messages(self, sid: str, limit: int = 20) -> list[Message]:
        rows = self.conn.execute(
            "SELECT * FROM messages WHERE session_id=? ORDER BY timestamp DESC LIMIT ?", (sid, limit)).fetchall()
        return [Message(id=r["id"], session_id=r["session_id"], sender=r["sender"], content=r["content"],
                        message_type=r["message_type"], timestamp=r["timestamp"], direction=r["direction"],
                        external_id=r["external_id"]) for r in reversed(rows)]

    def count_today(self, table: str) -> int:
        col = "timestamp" if table == "messages" else "created_at"
        r = self.conn.execute(
            f"SELECT COUNT(*) c FROM {table} WHERE date({col})=date('now')").fetchone()
        return r["c"]

    # tasks & suggestions
    def add_task(self, t: GenerationTask):
        with self._lock, self.conn:
            self.conn.execute("INSERT INTO generation_tasks VALUES(?,?,?,?,?,?,?,?)",
                (t.id, t.session_id, t.trigger_message_id, t.generation_id, t.status,
                 t.created_at, t.completed_at, t.error_message))

    def update_task(self, t: GenerationTask):
        with self._lock, self.conn:
            self.conn.execute("UPDATE generation_tasks SET status=?,completed_at=?,error_message=? WHERE id=?",
                              (t.status, t.completed_at, t.error_message, t.id))

    def add_suggestions(self, sugg: list[ReplySuggestion]):
        with self._lock, self.conn:
            self.conn.executemany("INSERT INTO reply_suggestions VALUES(?,?,?,?,?,?,?,?)",
                [(s.id, s.session_id, s.trigger_message_id, s.generation_id, s.style,
                  s.original_text, s.edited_text, s.created_at) for s in sugg])

    def save_edited(self, sugg_id: str, edited_text: str):
        with self._lock, self.conn:
            self.conn.execute("UPDATE reply_suggestions SET edited_text=? WHERE id=?", (edited_text, sugg_id))

    def latest_suggestions(self, sid: str) -> list[ReplySuggestion]:
        rows = self.conn.execute(
            "SELECT * FROM reply_suggestions WHERE session_id=? AND generation_id=("
            " SELECT generation_id FROM reply_suggestions WHERE session_id=? ORDER BY created_at DESC LIMIT 1)"
            " ORDER BY created_at", (sid, sid)).fetchall()
        return [ReplySuggestion(id=r["id"], session_id=r["session_id"],
                trigger_message_id=r["trigger_message_id"], generation_id=r["generation_id"],
                style=r["style"], original_text=r["original_text"], edited_text=r["edited_text"],
                created_at=r["created_at"]) for r in rows]

    # preferences & settings (never API keys here)
    def save_preferences(self, p: UserPreference):
        with self._lock, self.conn:
            self.conn.execute("INSERT INTO user_preferences(id,data) VALUES(1,?)"
                              " ON CONFLICT(id) DO UPDATE SET data=excluded.data", (json.dumps(p.to_dict()),))

    def load_preferences(self) -> UserPreference:
        r = self.conn.execute("SELECT data FROM user_preferences WHERE id=1").fetchone()
        return UserPreference.from_dict(json.loads(r["data"])) if r else UserPreference()

    def set_setting(self, key: str, value):
        if "api_key" in key.lower() or "secret" in key.lower():
            raise ValueError("密钥不得存入 SQLite，请使用 CredentialStore")
        with self._lock, self.conn:
            self.conn.execute("INSERT INTO app_settings(key,value) VALUES(?,?)"
                              " ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                              (key, json.dumps(value)))

    def get_setting(self, key: str, default=None):
        r = self.conn.execute("SELECT value FROM app_settings WHERE key=?", (key,)).fetchone()
        return json.loads(r["value"]) if r else default

    def clear_history(self):
        with self._lock, self.conn:
            for t in ("reply_suggestions", "generation_tasks", "messages"):
                self.conn.execute(f"DELETE FROM {t}")

    def export_json(self) -> dict:
        out = {}
        for t in ("sessions", "messages", "generation_tasks", "reply_suggestions"):
            out[t] = [dict(r) for r in self.conn.execute(f"SELECT * FROM {t}")]
        return out
