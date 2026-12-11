"""SQLite helpers for the accounts table (single source of truth)."""
import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent / "data" / "secfix.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    domain TEXT PRIMARY KEY,
    input_raw TEXT, final_url TEXT, name TEXT, description TEXT,
    industry_guess TEXT, country_guess TEXT,
    has_trust_page INTEGER, trust_url TEXT,
    fetch_error TEXT, fetched_at TEXT,
    score INTEGER, score_reasons TEXT, why_now TEXT, scored_at TEXT, brief_path TEXT,
    careers_url TEXT, hiring_signal INTEGER, signal_text TEXT,
    signal_checked_at TEXT, owner TEXT
)
"""

INGEST_COLS = [
    "input_raw", "final_url", "name", "description", "industry_guess",
    "country_guess", "has_trust_page", "trust_url", "fetch_error", "fetched_at",
]


def connect(path: Path = DB_PATH) -> sqlite3.Connection:
    """Open the database (creating the folder) with dict-like rows."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    """Create the accounts table if it does not exist."""
    conn.execute(SCHEMA)
    conn.commit()


def upsert_account(conn: sqlite3.Connection, row: dict) -> None:
    """Insert or update ingest columns only; never touches score/why_now/brief_path."""
    cols = ["domain"] + INGEST_COLS
    values = {c: row.get(c) for c in cols}
    placeholders = ", ".join(f":{c}" for c in cols)
    updates = ", ".join(f"{c} = excluded.{c}" for c in INGEST_COLS)
    conn.execute(
        f"INSERT INTO accounts ({', '.join(cols)}) VALUES ({placeholders}) "
        f"ON CONFLICT(domain) DO UPDATE SET {updates}",
        values,
    )
    conn.commit()
