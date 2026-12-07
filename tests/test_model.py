import unittest

from slate.model import Page, Stroke, stroke_hit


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
        p.add_stroke(a)
        p.add_stroke(b)
        p.push(("erase", [(p.remove_stroke(a), a)]))
        self.assertEqual(p.strokes, [b])
        p.undo()
        self.assertEqual(p.strokes, [a, b])
        p.redo()
        self.assertEqual(p.strokes, [b])
        self.assertTrue(p.clear())
        self.assertEqual(p.strokes, [])
        p.undo()
        p.undo()
        self.assertEqual(p.strokes, [a, b])
        while p.redo():
            pass
        self.assertEqual(p.strokes, [])
        self.assertFalse(p.can_redo())

    def test_new_action_clears_redo(self):
        p = Page()
        p.add_stroke(Stroke((0, 0, 0, 1), [(0, 0, 1)]))
        p.undo()
        self.assertTrue(p.can_redo())
        p.add_stroke(Stroke((0, 0, 0, 1), [(1, 1, 1)]))
        self.assertFalse(p.can_redo())


if __name__ == "__main__":
    unittest.main()
