import unittest
from types import SimpleNamespace

from fields import patch, references
from layout import Outline, Placement, distance, plan


class Geometry(unittest.TestCase):
    def setUp(self):
        self.out = Outline(
            [
                [(10, 10), (25, 10), (25, 20), (15, 20), (15, 17), (10, 17)],
                [(18, 13), (19, 13), (19, 14), (18, 14)],
            ]
        )
        self.body = (11, 12, 14, 14)
        self.entries = {
            "R1": {
                "owner": self.body,
                "locked": False,
                "original": Placement(12, 13, 0, (11, 12.5, 13, 13.5)),
                "local": {0: (-1, -0.5, 1, 0.5), 90: (-0.5, -1, 0.5, 1)},
            }
        }
        self.opts = SimpleNamespace(
            gap=0.2, body_gap=0.2, edge=0.35, reach=1.8, step=0.25, reflow=False, overflow="keep"
        )

    def test_cutout_notch_and_margin(self):
        self.assertFalse(self.out.fits((17, 12, 20, 15), 0.2))
        self.assertFalse(self.out.fits((18.2, 13.2, 18.7, 13.7), 0.1))
        self.assertFalse(self.out.fits((11, 18, 13, 19), 0.2))
        self.assertFalse(self.out.fits((11, 16, 13, 16.9), 0.2))
        self.assertTrue(self.out.fits((11, 15, 14, 16), 0.2))

    def test_no_outline(self):
        with self.assertRaises(ValueError):
            Outline([])

    def test_stable_and_clear(self):
        def run():
            return plan(self.entries, self.out, [("body", self.body)], self.opts, {})

        action, dest = run()["R1"]
        self.assertEqual(action, "moved")
        self.assertGreaterEqual(distance(dest.box, self.body), 0.2)
        self.assertEqual(run(), run())

    def test_overflow_requires_opt_in(self):
        wall = [("pad", (0, 0, 30, 30))]
        args = self.entries, self.out, wall, self.opts, {}
        self.assertEqual(plan(*args)["R1"][0], "unresolved")
        self.opts.overflow = "fab"
        self.assertEqual(plan(*args)["R1"], ("overflow-fab", None))

    def test_locked_and_forced(self):
        req = {"positions": {"R1": (12, 13, 0)}}
        with self.assertRaises(ValueError):
            plan(self.entries, self.out, [("body", self.body)], self.opts, req)
        self.entries["R1"]["locked"] = True
        with self.assertRaises(ValueError):
            plan(self.entries, self.out, [], self.opts, req)
        self.assertEqual(plan(self.entries, self.out, [], self.opts, {})["R1"][0], "fixed")


class Serialization(unittest.TestCase):
    source = (
        b'(kicad_pcb (footprint "R (0201)" (property "Reference" "R1" '
        b'(at 1 2 90) (layer "B.SilkS") (uuid "example") (effects (justify mirror))) '
        b'(property "Value" "10k" (at 1 2 90))) (segment (start 0 0)))'
    )

    def test_no_other_edits(self):
        native = (
            self.source.replace(b"1 2 90", b"4 5 0").replace(b"SilkS", b"Fab").replace(b"10k", b"1k")
        )
        expected = self.source.replace(b"1 2 90", b"4 5 0", 1)
        self.assertEqual(patch(self.source, native, {"example": False}), expected)
        self.assertEqual(
            patch(self.source, native, {"example": True}), expected.replace(b"SilkS", b"Fab")
        )

    def test_invalid_reference_identity(self):
        with self.assertRaises(ValueError):
            patch(self.source, self.source.replace(b"example", b"new"), {"example": False})
        with self.assertRaises(ValueError):
            references(self.source + self.source)
        with self.assertRaises(ValueError):
            references(self.source[:-1])
