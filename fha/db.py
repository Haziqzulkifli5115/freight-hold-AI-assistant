from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT UNIQUE, full_name TEXT, email TEXT,
  role TEXT CHECK(role IN ('ops','supervisor','admin')), pw_hash TEXT, active INTEGER DEFAULT 1,
  failed INTEGER DEFAULT 0, locked_until TEXT);
CREATE TABLE IF NOT EXISTS telegram_links(chat_id TEXT PRIMARY KEY, party_id TEXT, verified_by TEXT,
  verified_at TEXT, method TEXT, active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY, update_id INTEGER UNIQUE, chat_id TEXT,
  text_masked TEXT, text_ref TEXT, received_at TEXT);
CREATE TABLE IF NOT EXISTS tickets(id INTEGER PRIMARY KEY, message_id INTEGER UNIQUE, chat_id TEXT,
  party_id TEXT, job_no TEXT, intent TEXT, status TEXT, reason TEXT, assignee TEXT, created_at TEXT,
  drafted_at TEXT, decided_at TEXT, decided_by TEXT, sent_at TEXT, reminder_sent_at TEXT,
  attempts INTEGER DEFAULT 0, lease_until TEXT, analysis TEXT, sources TEXT, flags TEXT);
CREATE TABLE IF NOT EXISTS drafts(id INTEGER PRIMARY KEY, ticket_id INTEGER, version INTEGER, text TEXT,
  author TEXT, created_at TEXT, prompt_version TEXT, trace_id TEXT);
CREATE TABLE IF NOT EXISTS outbox(id INTEGER PRIMARY KEY, ticket_id INTEGER UNIQUE, chat_id TEXT, text TEXT,
  status TEXT, tg_message_id TEXT, created_at TEXT, sent_at TEXT, error TEXT, attempts INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, at TEXT, actor TEXT, role TEXT, action TEXT,
  ticket_id INTEGER, detail TEXT);
CREATE TABLE IF NOT EXISTS traces(id TEXT PRIMARY KEY, at TEXT, purpose TEXT, prompt_version TEXT, model TEXT,
  input_masked TEXT, output_masked TEXT, tokens_in INTEGER, tokens_out INTEGER, latency_ms INTEGER,
  cost_usd REAL, status TEXT, error TEXT, cache_hit INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS llm_cache(key TEXT PRIMARY KEY, output TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS rate(bucket TEXT, at REAL);
CREATE INDEX IF NOT EXISTS ix_tickets_status ON tickets(status);
CREATE INDEX IF NOT EXISTS ix_rate ON rate(bucket, at);
"""

_init_lock = threading.Lock()
_inited = False


def now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    global _inited
    con = sqlite3.connect(config.APP_DB, timeout=15, check_same_thread=False, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA busy_timeout=15000")
    if not _inited:
        with _init_lock:
            con.executescript(SCHEMA)
            _inited = True
    return con


@contextmanager
def tx():
    con = connect()
    try:
        con.execute("BEGIN IMMEDIATE")
        yield con
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    finally:
        con.close()


def audit(actor: str, role: str, action: str, ticket_id: int | None = None, detail: dict | str | None = None):
    with tx() as c:
        c.execute("INSERT INTO audit(at,actor,role,action,ticket_id,detail) VALUES(?,?,?,?,?,?)",
                  (now(), actor, role, action, ticket_id,
                   json.dumps(detail, ensure_ascii=False) if isinstance(detail, dict) else detail))


def kv_get(k: str, default=None):
    r = connect().execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
    return r[0] if r else default


def kv_set(k: str, v):
    with tx() as c:
        c.execute("INSERT INTO kv(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, str(v)))
