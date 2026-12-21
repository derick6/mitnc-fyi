"""Small CLI for MITNC.fyi. All commands except fetch work offline."""

import argparse
import csv
import json
import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent / "collector"))
from verify import identify
from export import snapshot
from store import connect


def index(data):
    rows = data["repositories"]
    by_id = {r["id"]: r for r in rows}
    if len(by_id) != len(rows) or data["meta"]["source"] != "github":
        raise ValueError("Expected unique GitHub repository IDs")
    return by_id


def changes(before, after):
    old, new = index(before), index(after)
    for key in sorted(old.keys() | new.keys()):
        a, b = old.get(key), new.get(key)
        if not b:
            yield "missing", key, a["name"], ""
            continue
        if not a:
            yield "first_seen", key, "", b["name"]
            continue
        if a["name"] != b["name"]:
            yield "renamed", key, a["name"], b["name"]
        if (a["license"] == "MITNC") != (b["license"] == "MITNC"):
            kind = "joined" if b["license"] == "MITNC" else "left"
            yield kind, key, a["name"], b["name"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    for command in ("check", "fetch", "stats", "export", "diff"):
        p = sub.add_parser(command)
        p.add_argument("file", type=Path)
        if command == "diff":
            p.add_argument("after", type=Path)
    args = parser.parse_args()
    path = args.file
    if args.cmd == "check":
        label = identify(path.read_text(encoding="utf-8-sig"))
        print(label)
        return 0 if label == "MITNC" else 1
    if args.cmd in ("fetch", "export"):
        if args.cmd == "fetch":
            response = requests.get("https://mitnc.fyi/api/v1.json", timeout=60)
            response.raise_for_status()
            data = response.json()
        else:
            db = connect()
            try:
                data = snapshot(db)
            finally:
                db.close()
        index(data)
        with path.open("x", encoding="utf8") as f:
            json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
        print(data["updated"], path)
        return
    data = json.loads(path.read_bytes())
    if args.cmd == "stats":
        rows = [r for r in index(data).values() if r["license"] == "MITNC"]
        print(json.dumps(dict(updated=data["updated"], active=len(rows),
                              owners=len({r["owner"] for r in rows}),
                              stars=sum(r["stars"] for r in rows))))
    else:
        after = json.loads(args.after.read_bytes())
        if after["updated"] < data["updated"]:
            parser.error("Pass the older file first")
        writer = csv.writer(sys.stdout, lineterminator="\n")
        writer.writerow(["change", "github_id", "before", "after"])
        writer.writerows(changes(data, after))


if __name__ == "__main__":
    sys.exit(main())
