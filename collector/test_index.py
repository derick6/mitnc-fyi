"""Local tests only. Never use the running collector's database or credentials."""

import json, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import store
from github_api import Deferred, iso
from discover import window
from export import snapshot
from verify import REF, Retry, identify, inspect, pending, check, save, read, defer

LICENSE = REF.decode()
MIT = "MIT License\nPermission is hereby granted, free of charge ... without restriction ... THE SOFTWARE IS PROVIDED"
STAMP = "2026-12-21T15:00:00Z"


def node(text, name="LICENSE", oid="1" * 40):
    entries = [dict(type="blob", name=name)] if text else []
    return dict(
        oid=oid,
        tree=dict(entries=entries),
        file=(
            dict(name=name, oid="b" * 40, object=dict(text=text, isTruncated=False))
            if text
            else None
        ),
    )


def repo(text, previous=None):
    head = node(text)
    parent = node(previous, oid="2" * 40)
    head["history"] = dict(
        nodes=[dict(oid=head["oid"], committedDate=STAMP, parents=dict(nodes=[parent]))]
    )
    return dict(
        databaseId=12,
        isPrivate=False,
        isFork=False,
        isArchived=False,
        nameWithOwner="user/foo",
        stargazerCount=6,
        owner=dict(databaseId=44),
        primaryLanguage=None,
        defaultBranchRef=dict(name="main", target=head),
    )


def hint(i=12):
    return dict(full_name="user/repo" + str(i), id=i, private=False)


class Index(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        with patch.object(store, "STATE", Path(d.name)):
            self.db = store.connect()
        self.addCleanup(self.db.close)
        with self.db:
            store.lead(self.db, hint(), "commit:MITNC")
        self.row = pending(self.db)[0]

    def test_template(self):
        self.assertEqual(
            identify(
                "\ufeff"
                + LICENSE.replace("2026 The Shop", "Tom Wiesing").replace("\n", "\r\n")
            ),
            "MITNC",
        )
        self.assertEqual(
            identify(
                LICENSE.replace("2026 The Shop", "A. B. except for redistribution")
            ),
            "Variant",
        )
        self.assertEqual(identify(LICENSE + "No commercial use"), "Variant")
        self.assertEqual(identify("Please use MITNC soon"), "Variant")

    def test_paths(self):
        head = node(LICENSE, "License.TXT")
        self.assertEqual(read(head), "MITNC")
        head["file"] = None
        with self.assertRaisesRegex(Retry, "path:License.TXT"):
            read(head)
        head["tree"]["entries"].append(dict(name="copying", type="blob"))
        self.assertEqual(read(head), "Multiple")
        self.assertEqual(read(node(LICENSE, "README.md")), "None")
        self.assertEqual(read(node(LICENSE, "docs/LICENSE")), "None")

    def test_migration(self):
        status, doc, proof = inspect(self.row, repo(LICENSE, MIT), STAMP)
        self.assertEqual(
            (status, doc["events"][0]["type"], proof["parent"]),
            ("active", "Migrated", "2" * 40),
        )
        self.assertEqual(len(proof["sha256"]), 64)
        self.assertEqual(inspect(self.row, repo(MIT, LICENSE), STAMP)[0], "left")
        self.assertEqual(inspect(self.row, repo(MIT), STAMP)[0], "rejected:MIT")
        self.assertEqual(inspect(self.row, repo(None), STAMP)[0], "rejected:None")

    def test_creation(self):
        obj = repo(LICENSE)
        obj["defaultBranchRef"]["target"]["history"]["nodes"][0]["parents"][
            "nodes"
        ] = []
        self.assertEqual(inspect(self.row, obj, STAMP)[1]["events"][0]["type"], "Born")

    def test_exclusions(self):
        obj = repo(LICENSE)
        obj["isFork"] = True
        self.assertEqual(inspect(self.row, obj, STAMP)[0], "fork")
        obj["isPrivate"] = True
        with self.assertRaisesRegex(Retry, "unavailable"):
            inspect(self.row, obj, STAMP)
        obj = repo(LICENSE)
        obj["databaseId"] = 987
        with self.assertRaisesRegex(Retry, "identity"):
            inspect(self.row, obj, STAMP)
        obj = repo(LICENSE)
        obj["defaultBranchRef"]["target"]["file"]["object"]["isTruncated"] = True
        with self.assertRaisesRegex(Retry, "unreadable"):
            inspect(self.row, obj, STAMP)

    def test_priority_and_dedup(self):
        with self.db:
            store.lead(self.db, hint(13), "code")
            store.lead(self.db, dict(hint(14), private=True), "code")
            store.lead(self.db, hint(), "code")
            store.lead(
                self.db, dict(hint(), full_name="org/renamed"), "commit:MITNC", STAMP, 3
            )
        rows = pending(self.db)
        self.assertEqual([r["name"] for r in rows], ["org/renamed", "user/repo13"])
        self.assertEqual(rows[0]["priority"], 3)

    def test_failed_recheck(self):
        with self.db:
            save(self.db, self.row, inspect(self.row, repo(LICENSE, MIT), STAMP), STAMP)
            store.lead(self.db, hint(13), "code")
            store.lead(self.db, hint(14), "code")
            self.db.execute(
                'UPDATE candidates SET status="active",checked=?,doc=? WHERE id=13',
                (STAMP, json.dumps(dict(id=13))),
            )
            defer(self.db, self.row, "unavailable")
        s = snapshot(self.db)
        self.assertEqual([r["id"] for r in s["repositories"]], [13])
        self.assertEqual(
            [s["meta"][k] for k in ("scanned", "candidates", "pending")], [2, 3, 1]
        )

    def test_split_batch(self):
        with self.db:
            store.lead(self.db, hint(13), "commit")
        response = dict(
            data=dict(r0=repo(LICENSE), rateLimit=dict(cost=1, remaining=10))
        )
        with patch(
            "verify.query",
            side_effect=[
                Deferred("GraphQL could not return data"),
                response,
                Deferred("GraphQL could not return data"),
            ],
        ):
            check(
                None,
                self.db,
                self.db.execute("select * from candidates order by id").fetchall(),
            )
        self.assertEqual(
            [
                r[0]
                for r in self.db.execute("select status from candidates order by id")
            ],
            ["active", "pending:upstream"],
        )

    def test_search_split(self):
        class Search:
            def request(self, route, params):
                return dict(
                    items=[],
                    total_count=0,
                    incomplete_results=iso(20) + ".." + iso(21) in params["q"],
                )

        api = Search()
        self.assertFalse(window(api, self.db, 20, 21, incremental=True))
        self.assertTrue(window(api, self.db, 20, 21, incremental=True))
        self.assertEqual(
            self.db.execute("select count(*) from slices").fetchone()[0], 3
        )

    def test_resume(self):
        class Search:
            def request(self, route, params):
                item = dict(repository=hint(), commit=dict(committer=dict(date=STAMP)))
                return dict(
                    items=[item] * (100 if params["page"] == 1 else 1),
                    total_count=101,
                    incomplete_results=False,
                )

        self.assertFalse(window(Search(), self.db, 3, 9, incremental=True))
        self.assertEqual(self.db.execute("select page from cursors").fetchone()[0], 2)
        self.assertTrue(window(Search(), self.db, 3, 9, incremental=True))
        self.assertEqual(
            self.db.execute("select count(*) from candidates").fetchone()[0], 1
        )
        self.assertEqual(self.db.execute("select seen from slices").fetchone()[0], 101)
