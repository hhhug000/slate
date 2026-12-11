import unittest

from slate.core.erasing import erase_from_stroke, stroke_hit
from slate.core.model import Stroke
from slate.core.page import Page


class StrokeTests(unittest.TestCase):
    def test_bbox_includes_half_width(self):
        s = Stroke((0, 0, 0, 1), [(0, 0, 2), (10, 0, 2), (20, 5, 3)])
        self.assertEqual((s.min_x, s.min_y, s.max_x, s.max_y), (-1, -1, 21.5, 6.5))

    def test_hit_testing(self):
        s = Stroke((0, 0, 0, 1), [(0, 0, 2), (10, 0, 2)])
        self.assertTrue(stroke_hit(s, 5, 1.5, 1.0))
        self.assertFalse(stroke_hit(s, 5, 10, 1.0))
        dot = Stroke((0, 0, 0, 1), [(0, 0, 4)])
        self.assertTrue(stroke_hit(dot, 2.5, 0, 1.0))

    def test_lod_keeps_endpoints_and_caches(self):
        s = Stroke((0, 0, 0, 1), [(i * 0.5, 0, 1) for i in range(200)])
        lod = s.points_for_scale(0.1)
        self.assertLess(len(lod), 30)
        self.assertEqual(lod[0], s.points[0])
        self.assertEqual(lod[-1], s.points[-1])
        self.assertIs(lod, s.points_for_scale(0.1))
        self.assertIs(s.points_for_scale(1.0), s.points)


class HistoryTests(unittest.TestCase):
    def test_add_erase_clear_undo_redo(self):
        p = Page("A")
        a = Stroke((0, 0, 0, 1), [(0, 0, 1)])
        b = Stroke((0, 0, 0, 1), [(5, 5, 1)])
        p.add_item(a)
        p.add_item(b)
        p.record_removals([(p.remove_item(a), a)])
        self.assertEqual(p.items, [b])
        p.undo()
        self.assertEqual(p.items, [a, b])
        p.redo()
        self.assertEqual(p.items, [b])
        self.assertTrue(p.clear())
        self.assertEqual(p.items, [])
        p.undo()
        p.undo()
        self.assertEqual(p.items, [a, b])
        while p.redo():
            pass
        self.assertEqual(p.items, [])
        self.assertFalse(p.can_redo())

    def test_new_action_clears_redo(self):
        p = Page()
        p.add_item(Stroke((0, 0, 0, 1), [(0, 0, 1)]))
        p.undo()
        self.assertTrue(p.can_redo())
        p.add_item(Stroke((0, 0, 0, 1), [(1, 1, 1)]))
        self.assertFalse(p.can_redo())


class PixelEraseTests(unittest.TestCase):
    def line(self):
        return Stroke((0, 0, 0, 1), [(0, 0, 2), (100, 0, 2)])

    def test_untouched_stroke_returns_none(self):
        self.assertIsNone(erase_from_stroke(self.line(), [(50, 50)], 5))

    def test_middle_cut_splits_in_two(self):
        pieces = erase_from_stroke(self.line(), [(50, 0)], 5)
        self.assertEqual(len(pieces), 2)
        left, right = pieces
        # Remaining caps must not reach into the eraser circle (radius 5).
        self.assertLessEqual(left.max_x, 45.0 + 1e-6)
        self.assertGreaterEqual(right.min_x, 55.0 - 1e-6)
        self.assertGreater(left.max_x, 40.0)  # but nothing far beyond was lost
        self.assertLess(right.min_x, 60.0)

    def test_end_cut_and_full_erase(self):
        self.assertEqual(len(erase_from_stroke(self.line(), [(0, 0)], 5)), 1)
        self.assertEqual(erase_from_stroke(self.line(), [(x, 0) for x in range(0, 101, 5)], 5), [])

    def test_replace_undo_redo(self):
        p = Page()
        a = self.line()
        p.add_item(a)
        before = list(p.items)
        p.replace_item(0, erase_from_stroke(a, [(50, 0)], 5))
        p.record_replacement(before)
        self.assertEqual(len(p.items), 2)
        p.undo()
        self.assertEqual(p.items, [a])
        p.redo()
        self.assertEqual(len(p.items), 2)


if __name__ == "__main__":
    unittest.main()
