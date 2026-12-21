import unittest
from mitnc import changes, index


def feed(*values):
    return dict(meta=dict(source="github"), repositories=[
        dict(id=i, name=n, license=l) for i, n, l in values
    ])


class DiffTests(unittest.TestCase):
    def test_rename_and_transition(self):
        old = feed((1, "x/a", "MITNC"), (2, "x/b", "MIT"))
        new = feed((1, "y/a", "MIT"), (2, "x/b", "MITNC"))
        self.assertEqual([r[0] for r in changes(old, new)], ["renamed", "left", "joined"])

    def test_disappearance_is_not_a_license_change(self):
        old = feed((1, "x/a", "MITNC"))
        new = feed((2, "x/a", "MITNC"))
        self.assertEqual([r[0] for r in changes(old, new)], ["missing", "first_seen"])

    def test_duplicates_are_rejected(self):
        with self.assertRaises(ValueError):
            index(feed((1, "x/a", "MIT"), (1, "y/a", "MITNC")))
