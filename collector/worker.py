"""Resumable scheduler. Fresh searches and verification have separate quota clocks."""

import json, os, time, threading, signal
from github_api import GitHub, epoch, iso
from discover import window
from supplement import step
from store import connect, STATE
from verify import check, expand, pending

FIRST = epoch("2026-12-19T12:00:00Z")
TERMS = ["MITNC", '"NO CLAUDE"']


def state(db, k, default="0"):
    r = db.execute("SELECT v FROM state WHERE k=?", (k,)).fetchone()
    return r[0] if r else default


def put(db, k, v):
    with db:
        db.execute("INSERT OR REPLACE INTO state VALUES(?,?)", (k, str(v)))


def backfill(db, api, now):
    # Each time range advances only after all pages are read. Recent overlapping
    # reads reconcile late indexing. Sweep older ranges again after 24 hours.
    slots = 7200
    for term in TERMS:
        key = "cycle:" + term
        stop = int(state(db, key))
        if not stop:
            stop = now
            put(db, key, stop)
        for i in range((stop - FIRST) // slots, -1, -1):
            lo = FIRST + i * slots
            hi = min(stop, lo + slots - 1)
            if db.execute(
                "SELECT 1 FROM slices WHERE start=? AND end=? AND tag=?", (lo, hi, term)
            ).fetchone():
                continue
            window(api, db, lo, hi, term, incremental=True)
            return True
        if not state(db, "done:" + term, ""):
            put(db, "done:" + term, iso())
    if now - int(state(db, "cycle:MITNC")) > 86400:
        with db:
            db.execute("DELETE FROM slices")
            db.execute("DELETE FROM cursors")
            db.execute("DELETE FROM state WHERE k LIKE 'cycle:%' OR k LIKE 'done:%'")
    return False


def discover(stop):
    db = connect()
    api = GitHub()
    stop.wait(max(0, int(state(db, "resumeSearch")) - time.time()))
    while not stop.is_set():
        try:
            now = int(time.time())
            last = int(state(db, "recent"))
            if now - last >= 90:
                since = max(FIRST, min(last - 600, now - 900)) if last else now - 1200
                # A restart after a long interruption also schedules an archival repair.
                if now - since > 3600:
                    put(db, "gap", json.dumps([since, now - 600]))
                    since = now - 1200
                window(api, db, since, now, "MITNC", True)
                put(db, "recent", now)
                put(db, "lastSearch", iso())
            elif now - int(state(db, "codeCheck")) > 80:
                more = step(api, db)
                put(db, "codeCheck", now if more else now + 1800)
            elif now - int(state(db, "secondary")) > 300:
                window(api, db, now - 1800, now, '"NO CLAUDE"', True)
                put(db, "secondary", now)
            elif state(db, "gap", ""):
                lo, hi = json.loads(state(db, "gap"))
                window(api, db, lo, min(lo + 1799, hi), "MITNC", True)
                put(db, "gap", json.dumps([lo + 1800, hi]) if hi >= lo + 1800 else "")
            elif not backfill(db, api, now):
                stop.wait(10)
            stop.wait(2)
        except Exception as err:
            print(
                iso(),
                "discovery delayed",
                type(err).__name__,
                str(err)[:140],
                flush=True,
            )
            stop.wait(90)


def verify(stop):
    api = GitHub()
    db = connect()
    tick = 0
    while not stop.is_set():
        try:
            tick += 1
            batch = pending(db, 24)
            if batch and batch[0]["priority"] >= 3 and tick % 5 != 0:
                check(api, db, [row for row in batch if row["priority"] >= 3])
            elif (tick % 5 == 0 or not batch) and expand(api, db):
                pass
            else:
                old = db.execute(
                    """SELECT * FROM candidates WHERE
                   (status='active' AND checked<CASE WHEN json_extract(doc,'$.stars')>=500 THEN ? ELSE ? END)
                   OR (status='left' AND checked<?) ORDER BY checked LIMIT 24""",
                    (
                        iso(time.time() - 1800),
                        iso(time.time() - 3 * 3600),
                        iso(time.time() - 7200),
                    ),
                ).fetchall()
                if old and (tick % 4 == 0 or not batch):
                    check(api, db, old)
                elif batch:
                    check(api, db, batch)
                else:
                    stop.wait(6)

        except Exception as err:
            print(
                iso(),
                "verification delayed",
                type(err).__name__,
                str(err)[:130],
                flush=True,
            )
            stop.wait(60)


def start(stop):
    GitHub()  # Fail fast before starting threads if authentication is missing.
    db = connect()
    if not state(db, "dateV2", ""):
        rows = db.execute(
            'SELECT id,hint FROM candidates WHERE hint IS NOT NULL AND hint!=""'
        ).fetchall()
        with db:
            db.executemany(
                "UPDATE candidates SET hint=? WHERE id=?",
                [(iso(epoch(v)), i) for i, v in rows],
            )
            db.execute(
                "UPDATE candidates SET priority=2 WHERE status IN ('rejected:Variant','rejected:MIT')"
            )
        put(db, "dateV2", 1)
    db.close()
    threads = [threading.Thread(target=fn, args=(stop,), daemon=True)
               for fn in (discover, verify)]
    for thread in threads:
        thread.start()
    return threads


if __name__ == "__main__":
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    threads = start(stop)
    hours = float(os.getenv("MITNC_HOURS", "2"))
    until = time.monotonic() + hours * 3600 if hours else float("inf")
    while not stop.is_set() and time.monotonic() < until and not (STATE / "stop").exists():
        if not all(thread.is_alive() for thread in threads):
            raise RuntimeError("Collector thread stopped unexpectedly")
        stop.wait(2)
    stop.set()
    for thread in threads:
        thread.join(timeout=5)
