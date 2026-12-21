"""Partition public commit search by UTC committer time, bisect saturated windows."""

import time, sys
from github_api import GitHub, epoch, iso, Deferred
from store import connect, lead


def window(api, db, begin, end, term="MITNC", fresh=False, incremental=False):
    key = (term, begin, end)
    if (
        not fresh
        and db.execute(
            "SELECT 1 FROM slices WHERE tag=? AND start=? AND end=?", key
        ).fetchone()
    ):
        return True

    def remember(page):
        if incremental:
            db.execute("INSERT OR REPLACE INTO cursors VALUES(?,?,?,?)", (*key, page))

    q = f"{term} is:public committer-date:{iso(begin)}..{iso(end)}"
    cursor = (
        db.execute(
            "SELECT page FROM cursors WHERE tag=? AND start=? AND end=?", key
        ).fetchone()
        if incremental
        else None
    )
    page = cursor[0] if cursor else 1
    while page:
        d = api.request(
            "search/commits",
            {
                "q": q,
                "sort": "committer-date",
                "order": "desc",
                "per_page": 100,
                "page": page,
            },
        )
        size = d["total_count"]
        if (size > 950 or d["incomplete_results"]) and end > begin:
            with db:
                remember(0)
            if incremental:
                return False
            page = 0
            break
        if d["incomplete_results"] or size > 1000:
            raise Deferred("Unresolved search cap " + q)
        with db:
            for item in d["items"]:
                lead(
                    db,
                    item["repository"],
                    "commit:" + term,
                    item["commit"]["committer"]["date"],
                    3 if fresh else 0,
                )
            if (page - 1) * 100 + len(d["items"]) >= size:
                break
            if len(d["items"]) != 100:
                remember(1)
                if incremental:
                    return False
                raise Deferred("Search shifted, retry window")
            page += 1
            remember(page)
        if incremental:
            return False
    if not page:
        mid = (begin + end) // 2
        for lo, hi in [(mid + 1, end), (begin, mid)]:
            if not window(api, db, lo, hi, term, fresh, incremental):
                return False
        if fresh:
            return True
        size = sum(
            db.execute(
                "SELECT seen FROM slices WHERE tag=? AND start=? AND end=?",
                (term, lo, hi),
            ).fetchone()[0]
            for lo, hi in [(mid + 1, end), (begin, mid)]
        )
    if not fresh:
        with db:
            db.execute("DELETE FROM cursors WHERE tag=? AND start=? AND end=?", key)
            db.execute("INSERT OR REPLACE INTO slices VALUES(?,?,?,?)", (*key, size))
    print(
        iso(),
        term,
        iso(begin),
        iso(end),
        size,
        "hits;",
        db.execute("SELECT count(*) FROM candidates").fetchone()[0],
        "unique",
        flush=True,
    )
    return True


def history(api, db, term="MITNC", lower=None):
    begin = lower or epoch("2026-12-19T12:00:00Z")
    until = int(time.time())
    width = 2 * 3600
    for i in range((until - begin) // width, -1, -1):
        lo = begin + i * width
        window(api, db, lo, min(lo + width - 1, until), term)
    with db:
        db.execute(
            "INSERT OR REPLACE INTO state VALUES(?,?)", ("backfill:" + term, str(until))
        )


if __name__ == "__main__":
    history(GitHub(), connect(), sys.argv[1] if len(sys.argv) > 1 else "MITNC")
