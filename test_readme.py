import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree

from update_readme import BEGIN, END, summarize, update


def repo(key, date, stars=0, license="MITNC"):
    event = dict(date=date, seen="2026-12-22T00:10:00Z", target=license,
                 type="Migrated", previous="MIT", sha="a" * 40)
    return dict(id=key, owner=42, name=f"alice/project-{key}", license=license,
                stars=stars, fork=False, events=[event], head="b" * 40,
                path="LICENSE", language="Python")


def snapshot(*rows):
    return dict(updated="2026-12-22T01:00:00Z", meta=dict(source="github"),
                repositories=list(rows))


class ReadmeTests(unittest.TestCase):
    def test_current_matches_and_rolling_day(self):
        s = summarize(snapshot(
            repo(1, "2026-12-21T01:00:00Z", 9),  # exactly 24h ago
            repo(2, "2026-12-21T01:00:01Z", 1),
            repo(3, "2026-12-22T01:00:00Z", 3),
            repo(4, "2026-12-22T02:00:00Z"),  # use discovery time
            repo(5, "2026-12-22T00:00:00Z", 100, "MIT"),
        ))
        self.assertEqual((s["count"], s["owners"], s["stars"]), (4, 1, 13))
        self.assertEqual((s["migrated"], s["left"]), (4, 1))
        self.assertEqual(s["bins"], [1] + [0] * 22 + [2])
        self.assertEqual([r["id"] for r in s["top"]], [1, 3, 2, 4])
        self.assertEqual([r["id"] for r in s["recent"]], [3, 4, 2, 1])

    def test_repeatable_and_preserves_documentation(self):
        data = snapshot(repo(1, "2026-12-19T19:00:00Z"))
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            readme = root / "README.md"
            readme.write_text(f"intro\n{BEGIN}\nold\n{END}\nmanual", encoding="utf8")
            update(data, root)
            generated = readme.read_text(encoding="utf8")
            self.assertTrue(generated.startswith("intro\n" + BEGIN))
            self.assertTrue(generated.endswith(END + "\nmanual"))
            self.assertIn("/blob/" + "b" * 40 + "/LICENSE", generated)
            self.assertIn("/commit/" + "a" * 40, generated)
            for name in ("board.svg", "board-compact.svg"):
                self.assertIn(name, generated)
                ElementTree.parse(root / "assets" / name)
            update(data, root)
            self.assertEqual(generated, readme.read_text(encoding="utf8"))

    def test_bad_input_cannot_replace_the_overview(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            readme = root / "README.md"
            text = BEGIN + "original" + END
            readme.write_text(text, encoding="utf8")
            bad = repo(1, "2026-12-21T13:00:00Z")
            bad["name"] = "owner/repo](bad)"
            with self.assertRaises(ValueError):
                update(snapshot(bad), root)
            self.assertEqual(readme.read_text(encoding="utf8"), text)
