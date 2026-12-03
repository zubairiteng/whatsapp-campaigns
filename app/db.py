import datetime as dt
import secrets
import sqlite3
from contextlib import contextmanager

from .config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE IF NOT EXISTS campaigns(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  mode TEXT NOT NULL DEFAULT 'text',          -- text | image | template
  body_text TEXT DEFAULT '',
  caption TEXT DEFAULT '',
  image_path TEXT DEFAULT '',
  template_name TEXT DEFAULT '',
  template_language TEXT DEFAULT 'en',
  template_vars TEXT DEFAULT '[]',            -- JSON list of contact fields used for {{1}}, {{2}}...
  template_header TEXT DEFAULT 'none',        -- none | image
  status TEXT NOT NULL DEFAULT 'draft',       -- draft|scheduled|running|paused|completed
  scheduled_at TEXT,                          -- UTC ISO
  started_at TEXT,
  finished_at TEXT,
  last_error TEXT DEFAULT '',
  created_at TEXT,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS contacts(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  campaign_id INTEGER NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
  phone TEXT NOT NULL,
  name TEXT DEFAULT '',
  fields TEXT DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'pending',     -- pending|sent|delivered|read|failed|skipped
  wa_message_id TEXT,
  error_code TEXT,
  error_text TEXT,
  attempts INTEGER DEFAULT 0,
  sent_at TEXT,
  updated_at TEXT,
  UNIQUE(campaign_id, phone)
);
CREATE INDEX IF NOT EXISTS idx_contacts_cs ON contacts(campaign_id, status);
CREATE INDEX IF NOT EXISTS idx_contacts_msg ON contacts(wa_message_id);

CREATE TABLE IF NOT EXISTS optouts(
  phone TEXT PRIMARY KEY,
  reason TEXT,
  created_at TEXT
);
"""

DEFAULT_SETTINGS = {
    "access_token": "",
    "phone_number_id": "",
    "waba_id": "",
    "app_secret": "",
    "api_version": "v23.0",
    "default_region": "",
    "rate_per_second": "10",
    "connection_mode": "api",          # api | qr
    "qr_min_delay": "8",
    "qr_max_delay": "20",
    "qr_daily_cap": "150",
    "qr_batch_size": "30",
    "qr_batch_pause_min": "5",
    "qr_footer": "Reply STOP to opt out.",
    "qr_use_search": "1",
    "ai_key": "",
    "ai_model": "gemini-3.1-flash-lite",
    "ai_about": "",
}


def utcnow() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


@contextmanager
def conn():
    c = sqlite3.connect(DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    try:
        yield c
        c.commit()
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()


def init():
    with conn() as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(SCHEMA)
        for k, v in DEFAULT_SETTINGS.items():
            c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))
        c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES('verify_token',?)",
                  (secrets.token_urlsafe(18),))
        # a campaign that was mid-send when the app closed becomes 'paused'
        c.execute("UPDATE campaigns SET status='paused', last_error=? WHERE status='running'",
                  ("The app was closed while this campaign was sending. Press Resume to continue.",))


def get_settings() -> dict:
    with conn() as c:
        return {r["key"]: r["value"] for r in c.execute("SELECT key,value FROM settings")}


def set_settings(values: dict):
    with conn() as c:
        for k, v in values.items():
            c.execute("INSERT INTO settings(key,value) VALUES(?,?) "
                      "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, str(v)))
