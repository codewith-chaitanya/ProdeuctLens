"""Local persistence. Each fact refers to one observation and one retrieval."""

import json
import os
import sqlite3
import time
import zlib
from contextlib import contextmanager
from pathlib import Path


def encode(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


@contextmanager
def database():
    path = Path(os.getenv("DATABASE_PATH", "runtime/productlens.db"))
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=10)
    con.execute("PRAGMA foreign_keys=ON")
    try:
        with con:
            yield con
    finally:
        con.close()


def init():
    with database() as con:
        con.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS runs (
            id TEXT PRIMARY KEY, started TEXT, finished TEXT, status TEXT, input TEXT);
        CREATE TABLE IF NOT EXISTS retrievals (
            id INTEGER PRIMARY KEY, run_id TEXT REFERENCES runs(id), provider TEXT, role TEXT,
            url TEXT, final_url TEXT, retrieved_at TEXT, status TEXT, http INTEGER,
            detail TEXT, redirects TEXT, sha256 TEXT, content_type TEXT, cached INTEGER);
        CREATE INDEX IF NOT EXISTS retrieval_run ON retrievals(run_id);
        CREATE TABLE IF NOT EXISTS observations (
            id INTEGER PRIMARY KEY, source_id INTEGER REFERENCES retrievals(id), match TEXT);
        CREATE TABLE IF NOT EXISTS evidence (
            observation_id INTEGER REFERENCES observations(id), field TEXT, value_json TEXT,
            locator TEXT, PRIMARY KEY(observation_id,field));
        CREATE TABLE IF NOT EXISTS sitemap_cache (
            url TEXT PRIMARY KEY, expires REAL, metadata TEXT, body BLOB);
        """)


def save(run):
    with database() as con:
        con.execute("INSERT INTO runs VALUES (?,?,?,?,?)",
                    (run["id"], run["started"], run["finished"], run["status"], encode(run["input"])))
        for s in run["sources"]:
            cursor = con.execute("""INSERT INTO retrievals
                (run_id,provider,role,url,final_url,retrieved_at,status,http,detail,redirects,sha256,content_type,cached)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (run["id"], s["provider"], s["role"], s["url"], s["final_url"], s["at"],
                 s["status"], s["http"], s["detail"], encode(s["redirects"]), s["sha256"],
                 s["content_type"], s["cached"]))
            s["id"] = cursor.lastrowid
        for row in run["observations"]:
            sid = run["sources"][row.pop("source_index")]["id"]
            row["source_id"] = sid
            oid = con.execute("INSERT INTO observations(source_id,match) VALUES (?,?)",
                              (sid, encode(row["match"]))).lastrowid
            con.executemany("INSERT INTO evidence VALUES (?,?,?,?)", [
                (oid, key, encode(val), row["evidence"][key]) for key, val in row["fields"].items()])


def load(run_id):
    with database() as con:
        con.row_factory = sqlite3.Row
        row = con.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        if not row:
            return None
        run = dict(row)
        run["input"] = json.loads(run["input"])
        run["sources"], run["observations"] = [], []
        for src in con.execute("SELECT * FROM retrievals WHERE run_id=? ORDER BY id", (run_id,)):
            s = dict(src)
            s.pop("run_id")
            s["at"] = s.pop("retrieved_at")
            s["redirects"] = json.loads(s["redirects"])
            s["cached"] = bool(s["cached"])
            run["sources"].append(s)
        for oid, sid, m in con.execute("""SELECT o.id, o.source_id, o.match FROM observations o
                JOIN retrievals r ON r.id=o.source_id WHERE r.run_id=? ORDER BY o.id""", (run_id,)):
            obs = {"source_id": sid, "match": json.loads(m), "fields": {}, "evidence": {}}
            for key, val, loc in con.execute(
                    "SELECT field,value_json,locator FROM evidence WHERE observation_id=?", (oid,)):
                obs["fields"][key], obs["evidence"][key] = json.loads(val), loc
            run["observations"].append(obs)
        return run


def read_map(url):
    with database() as con:
        row = con.execute("SELECT metadata,body FROM sitemap_cache WHERE url=? AND expires>?",
                          (url, time.time())).fetchone()
    if row:
        return json.loads(row[0]), zlib.decompress(row[1])


def save_map(page):
    with database() as con:
        con.execute("DELETE FROM sitemap_cache WHERE expires<?", (time.time(),))
        con.execute("INSERT OR REPLACE INTO sitemap_cache VALUES (?,?,?,?)",
                    (page.url, time.time()+21600, encode(page.metadata()), zlib.compress(page.body, 2)))
