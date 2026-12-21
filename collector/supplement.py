"""A persistent second discovery channel. Results are hints, never proof."""

import json, time
from store import connect, lead
from github_api import GitHub, iso
from verify import ROOT


def step(api, db):
    old = db.execute("SELECT v FROM state WHERE k='code'").fetchone()
    queue = json.loads(old[0]) if old else []
    if not queue:
        queue = [("LicenseRef-MITNC-1.0", 0, 150000, 1), ("NO CLAUDE", 0, 150000, 1)]
    term, lo, hi, page = queue.pop(0)
    q = f'"{term}" path:/ size:{lo}..{hi}'
    result = api.request("search/code", dict(q=q, page=page, per_page=100))
    n = result["total_count"]
    if result["incomplete_results"]:
        if lo == hi:
            queue.append((term, lo, hi, page))
            with db:
                db.execute(
                    "INSERT OR REPLACE INTO state VALUES('code',?)",
                    (json.dumps(queue),),
                )
            return True
        n = 1001
    if n > 950 and lo < hi:
        mid = (lo + hi) // 2
        queue.extend([(term, lo, mid, 1), (term, mid + 1, hi, 1)])
    elif page * 100 < n and page < 10 and result["items"]:
        queue.insert(0, (term, lo, hi, page + 1))
    if n > 1000 and lo == hi:
        print("Code search saturated:", q, flush=True)
    with db:
        for item in result["items"]:
            if ROOT.fullmatch(item["path"]):
                lead(db, item["repository"], "code", priority=1)
        db.execute(
            "INSERT OR REPLACE INTO state VALUES('code',?)", (json.dumps(queue),)
        )
        db.execute("INSERT OR REPLACE INTO state VALUES('codeTime',?)", (iso(),))
    print(iso(), "code", term, lo, hi, page, n, "queue", len(queue), flush=True)
    return bool(queue)


if __name__ == "__main__":
    db = connect()
    api = GitHub()
    for _ in range(100):
        if not step(api, db):
            break
