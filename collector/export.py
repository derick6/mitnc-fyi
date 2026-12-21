"""Serialize only independently verified public repository evidence."""

import gzip, json, base64
from store import connect, ROOT
from collections import Counter


def snapshot(db):
    with db:
        db.execute("BEGIN")
        groups = Counter()
        repos = []
        last = None
        for row in db.execute(
            "SELECT id,status,doc,checked FROM candidates ORDER BY id"
        ):
            status = row["status"] or "queued"
            groups[status.split(":")[0]] += 1
            if (
                not status.startswith("pending:")
                and row["checked"]
                and (not last or last < row["checked"])
            ):
                last = row["checked"]
            if not row["doc"]:
                continue
            if status not in ("active", "left"):
                continue
            doc = json.loads(row["doc"])
            if doc["id"] != row["id"]:
                raise ValueError("GitHub identity changed")
            repos.append(doc)
        cursor = dict(
            db.execute(
                "SELECT k,v FROM state WHERE k IN ('lastSearch','codeTime','done:MITNC','done:\"NO CLAUDE\"')"
            )
        )
    if not last or not groups["active"]:
        raise ValueError("No matching public data yet")
    queued = groups["queued"] + groups["expand"]
    meta = dict(
        source="github",
        scanned=sum(groups.values()) - queued,
        candidates=sum(groups.values()),
        pending=groups["pending"],
        rejected=groups["rejected"],
        forks=groups["fork"],
        spec=groups["spec"],
        lastSearch=cursor.get("lastSearch"),
        lastCode=cursor.get("codeTime"),
        backfill="done:MITNC" not in cursor
        or 'done:"NO CLAUDE"' not in cursor
        or queued > 0,
    )
    return dict(updated=last, meta=meta, repositories=repos)


def pack(data):
    body = json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode()
    return gzip.compress(body, compresslevel=4, mtime=0)
