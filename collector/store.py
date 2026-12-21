import sqlite3, os, re
from pathlib import Path
from github_api import iso, epoch

ROOT = Path(__file__).resolve().parents[1]
STATE = Path(os.environ.get("MITNC_STATE", ROOT / ".index"))
STATE.mkdir(exist_ok=True)


def connect():
    db = sqlite3.connect(STATE / "github.sqlite", timeout=30)
    db.row_factory = sqlite3.Row
    db.executescript("""
    PRAGMA journal_mode=WAL;
    CREATE TABLE IF NOT EXISTS candidates(id INTEGER PRIMARY KEY,name TEXT NOT NULL,found TEXT NOT NULL,seen TEXT NOT NULL,hint TEXT,channel TEXT,priority INTEGER DEFAULT 0,checked TEXT,status TEXT,doc TEXT,attempts INTEGER DEFAULT 0,retry INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS slices(tag TEXT,start INTEGER,end INTEGER,seen INTEGER,PRIMARY KEY(tag,start,end));
    CREATE TABLE IF NOT EXISTS cursors(tag TEXT,start INTEGER,end INTEGER,page INTEGER,PRIMARY KEY(tag,start,end));
    CREATE TABLE IF NOT EXISTS state(k TEXT PRIMARY KEY,v TEXT);
    CREATE TABLE IF NOT EXISTS evidence(id INTEGER,head TEXT,at TEXT,status TEXT,detail TEXT,PRIMARY KEY(id,head,status));
    """)
    return db


def valid(name):
    return bool(
        re.fullmatch(r"[a-zA-Z0-9-]{1,39}/[\w.-]{1,100}", name, re.ASCII)
    ) and name.split("/")[-1] not in (".", "..")


def lead(db, r, channel, hint=None, priority=0):
    name = r["full_name"]
    if r.get("private") is not False or not valid(name):
        return
    stamp = iso()
    if hint:
        hint = iso(epoch(hint))
    db.execute(
        """INSERT INTO candidates(id,name,found,seen,hint,channel,priority) VALUES(?,?,?,?,?,?,?)
    ON CONFLICT(id) DO UPDATE SET name=excluded.name,seen=excluded.seen,
    priority=CASE WHEN excluded.hint IS NOT NULL AND excluded.hint>coalesce(candidates.hint,'') THEN max(excluded.priority,candidates.priority,CASE WHEN candidates.checked IS NULL THEN 0 ELSE 2 END) ELSE candidates.priority END,
    hint=max(coalesce(candidates.hint,''),coalesce(excluded.hint,''))""",
        (r["id"], name, stamp, stamp, hint, channel, priority),
    )
