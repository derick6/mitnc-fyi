"""Interpret only GitHub default-branch trees and blobs. Never check out candidate code."""

import hashlib, json, re, time
from pathlib import Path
from github_api import GitHub, Deferred, iso
from store import connect, valid
from probe import query

# Bind our verifier to the actual file published in the initial upstream commit.
REF = (
    (Path(__file__).parent / "reference" / "MITNC-1.0.txt")
    .read_bytes()
    .replace(b"\r\n", b"\n")
)
if (
    hashlib.sha256(REF).hexdigest()
    != "2090f6c6012b88de074e5c60de0a0fcd54bccae4b6250be747ebe0e90c9dfb71"
):
    raise RuntimeError("Reference file changed")
ROOT = re.compile(
    r"^(?:licen[cs]e|copying)(?:\.(?:md|txt|rst|markdown|mdown|text|adoc))?$", re.I
)
NOTICE = re.compile(
    r"^\s*(?:copyright\s*(?:\(c\)|©)|©|copyright\s+\d{4})\s*\S.*$", re.I
)


def signature(text):
    parts = text.lstrip("\ufeff").splitlines()
    clean = []
    for line in parts:
        s = line.strip()
        if not s:
            continue
        # Only ignore attribution between the identifier and the start of the grant.
        if (
            len(clean) == 2
            and NOTICE.match(s)
            and not re.search(
                r"\b(?:except|grant|prohibit|exclude|permission|subject to|must|provided that)\b",
                s,
                re.I,
            )
        ):
            continue
        clean.append(s)
    return " ".join(" ".join(clean).split())


REFERENCE = signature(REF.decode())


def identify(text):
    s = signature(text)
    if s == REFERENCE:
        return "MITNC"
    if re.search(r"MITNC|NO CLAUDE", s, re.I):
        return "Variant"
    if (
        "Permission is hereby granted, free of charge" in s
        and "THE SOFTWARE IS PROVIDED" in s
        and "without restriction" in s
    ):
        return "MIT"
    if "Apache License Version 2.0" in s:
        return "Apache-2.0"
    if "GNU GENERAL PUBLIC LICENSE Version 3" in s:
        return "GPL-3.0"
    if "GNU GENERAL PUBLIC LICENSE Version 2" in s:
        return "GPL-2.0"
    if "Redistribution and use in source and binary forms" in s:
        return "BSD family"
    return "Other"


class Retry(Exception):
    pass


def paths(node):
    entries = node["tree"]["entries"]
    if entries is None or len(entries) >= 1000:
        raise Retry("tree-incomplete")
    return sorted(
        e["name"] for e in entries if e["type"] == "blob" and ROOT.fullmatch(e["name"])
    )


def read(node):
    names = paths(node)
    if not names:
        return "None"
    if len(names) > 1:
        return "Multiple"
    f = node.get("file")
    if not f or f["name"] != names[0]:
        raise Retry("path:" + names[0])
    if (
        not f.get("object")
        or f["object"].get("isTruncated")
        or f["object"].get("text") is None
    ):
        raise Retry("unreadable")
    return identify(f["object"]["text"])


def inspect(row, repo, stamp):
    if not repo or repo.get("isPrivate") is not False:
        raise Retry("unavailable")
    if repo["databaseId"] != row["id"] or not valid(repo["nameWithOwner"]):
        raise Retry("identity")
    ref = repo.get("defaultBranchRef")
    if not ref or not ref.get("target"):
        raise Retry("no-default")
    head = ref["target"]
    proof = {"branch": ref["name"], "head": head["oid"], "files": paths(head)}
    state = read(head)
    if repo["isFork"]:
        return "fork", None, proof
    if (
        repo["databaseId"] == 1503277210
        or repo["nameWithOwner"].lower() == "the-shop/mitnc"
    ):
        return "spec", None, proof
    old = json.loads(row["doc"]) if row["doc"] else None
    if state != "MITNC" and not old:
        changes = head.get("history", {}).get("nodes", [])
        was_standard = False
        if changes and state != "Multiple":
            parents = changes[0]["parents"]["nodes"]
            if parents:
                try:
                    was_standard = read(parents[0]) == "MITNC"
                except Retry:
                    pass
        if not was_standard:
            return "rejected:" + state, None, proof
    if state == "Multiple":
        raise Retry("multiple")
    # Pin head, change commit, and parent to the same default-branch object.
    f = head.get("file")
    if f:
        proof.update(
            blob=f["oid"],
            sha256=hashlib.sha256(f["object"]["text"].encode()).hexdigest(),
        )
    if not (repo.get("owner") or {}).get("databaseId"):
        raise Retry("owner")
    doc = dict(
        id=row["id"],
        name=repo["nameWithOwner"],
        owner=repo["owner"]["databaseId"],
        language=(repo["primaryLanguage"] or {}).get("name", "Other"),
        stars=repo["stargazerCount"],
        fork=False,
        archived=repo["isArchived"],
        path=f["name"] if f else None,
        license=state,
        checked=stamp,
        head=head["oid"],
        events=list(old["events"]) if old else [],
        evidence=proof,
        discovered=row["found"],
        via=row["channel"],
    )
    now_active = state == "MITNC"
    events = doc["events"]
    changes = head["history"]["nodes"]
    if old and old["head"] == head["oid"] and old["license"] == state:
        doc["evidence"] = old["evidence"]
        return ("active" if now_active else "left"), doc, proof
    for cm in changes:
        parents = cm["parents"]["nodes"]
        before = "None"
        if parents:
            try:
                before = read(parents[0])
            except Retry as e:
                if str(e).startswith("path:"):
                    before = "Unresolved"
                else:
                    raise
        if (before == "MITNC") == now_active:
            continue
        if not now_active and before != "MITNC":
            continue
        if not now_active:
            kind = "Left"
        elif not parents:
            kind = "Born"
        elif before == "None":
            kind = "Added"
        elif before in ("Other", "Multiple", "Unresolved", "Variant"):
            kind = "Unknown"
        else:
            kind = "Migrated"
        event = dict(
            date=cm["committedDate"],
            seen=stamp,
            path=f["name"] if f else (old or {}).get("path", "LICENSE"),
            sha=cm["oid"],
            previous=before,
            target=state,
            type=kind,
        )
        if (
            events
            and events[-1]["sha"] == event["sha"]
            and events[-1]["target"] == state
        ):
            event["seen"] = events[-1]["seen"]
            events[-1] = event
        else:
            events.append(event)
        proof.update(parent=parents[0]["oid"] if parents else None, change=cm["oid"])
        return ("active" if now_active else "left"), doc, proof
    if old and not now_active and old["license"] != "MITNC":
        return "left", doc, proof
    raise Retry("history")


def save(db, row, result, stamp):
    status, doc, proof = result
    db.execute(
        "UPDATE candidates SET status=?,checked=?,priority=0,attempts=0,retry=0,doc=? WHERE id=?",
        (
            status,
            stamp,
            json.dumps(doc, separators=(",", ":")) if doc else None,
            row["id"],
        ),
    )
    db.execute(
        "INSERT OR IGNORE INTO evidence VALUES(?,?,?,?,?)",
        (row["id"], proof["head"], stamp, status, json.dumps(proof)),
    )


def defer(db, row, reason):
    backoff = min(86400, 600 * 2 ** min(row["attempts"], 7))
    db.execute(
        "UPDATE candidates SET attempts=attempts+1,status=?,checked=?,priority=0,retry=? WHERE id=?",
        ("pending:" + reason, iso(), int(time.time()) + backoff, row["id"]),
    )


def check(api, db, rows, path="LICENSE", depth=1):
    if not rows:
        return
    try:
        r = query(api, rows, path, depth)
    except Deferred as e:
        if "could not return" in str(e) and len(rows) > 1:
            n = len(rows) // 2
            check(api, db, rows[:n], path, depth)
            check(api, db, rows[n:], path, depth)
            return
        if "could not return" in str(e):
            with db:
                defer(db, rows[0], "upstream")
            return
        raise
    stamp = iso()
    if not isinstance(r.get("data"), dict):
        raise Deferred("Malformed batch")
    bad = {
        (x.get("path") or [None])[0]
        for x in r.get("errors", [])
        if x.get("type") != "NOT_FOUND" or "file for path" not in x.get("message", "")
    }
    with db:
        for i, row in enumerate(rows):
            key = "r" + str(i)
            try:
                if key in bad:
                    raise Retry("unavailable")
                save(db, row, inspect(row, r["data"].get(key), stamp), stamp)
            except (KeyError, IndexError, TypeError, Retry) as e:
                reason = str(e) if isinstance(e, Retry) else "partial"
                if depth == 1 and (reason.startswith("path:") or reason == "history"):
                    alt = reason[5:] if reason.startswith("path:") else path
                    db.execute(
                        "UPDATE candidates SET status=?,priority=1 WHERE id=?",
                        ("expand:" + alt, row["id"]),
                    )
                else:
                    defer(db, row, reason)
    print(
        stamp,
        "checked",
        len(rows),
        path,
        "cost",
        (r["data"].get("rateLimit") or {}).get("cost"),
        "remaining",
        (r["data"].get("rateLimit") or {}).get("remaining"),
        flush=True,
    )


def pending(db, count=48):
    return db.execute(
        """SELECT * FROM candidates WHERE (status IS NULL OR priority>=2 OR (status LIKE 'pending:%' AND retry<=?))
        ORDER BY priority DESC, hint DESC,found,id LIMIT ?""",
        (int(time.time()), count),
    ).fetchall()


def expand(api, db):
    k = db.execute(
        "SELECT status,count(*) n FROM candidates WHERE status LIKE 'expand:%' GROUP BY status ORDER BY n DESC LIMIT 1"
    ).fetchone()
    if k:
        check(
            api,
            db,
            db.execute(
                "SELECT * FROM candidates WHERE status=? LIMIT 16", (k[0],)
            ).fetchall(),
            k[0][7:],
            8,
        )
        return True
    return False


if __name__ == "__main__":
    api, db = GitHub(), connect()
    for _ in range(650):
        batch = pending(db)
        if batch:
            check(api, db, batch)
        elif not expand(api, db):
            break
