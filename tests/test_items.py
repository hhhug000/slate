import unittest

from slate.core.erasing import erase_item, item_hit
from slate.core.model import Line, Shape, TextItem
from slate.core.page import Page
from slate.core.storage import deserialize_notebook, serialize_notebook

BLACK = (0, 0, 0, 1)


class LineTests(unittest.TestCase):
    def test_hit_and_bbox(self):
        line = Line(BLACK, 0, 0, 100, 0, 2, arrow_end=True, head=10)
        self.assertEqual((line.min_x, line.max_x), (-11, 111))
        self.assertTrue(item_hit(line, 50, 3, 2))
        self.assertFalse(item_hit(line, 50, 10, 2))

    def test_pixel_erase_splits_and_keeps_arrow_on_its_end(self):
        line = Line(BLACK, 0, 0, 100, 0, 2, arrow_start=True, arrow_end=True, dashed=True, head=10)
        left, right = erase_item(line, [(50, 0)], 5)
        self.assertTrue(left.arrow_start and not left.arrow_end)
        self.assertTrue(right.arrow_end and not right.arrow_start)
        self.assertTrue(left.dashed and right.dashed)
        self.assertLessEqual(left.x1, 44.0 + 1e-6)
        self.assertGreaterEqual(right.x0, 56.0 - 1e-6)


class ShapeTests(unittest.TestCase):
    def test_outline_and_fill_hits(self):
        outline = Shape("rect", BLACK, 0, 0, 100, 50, 2)
        self.assertTrue(item_hit(outline, 0, 25, 1))
        self.assertFalse(item_hit(outline, 50, 25, 1))  # empty middle
        filled = Shape("ellipse", BLACK, 0, 0, 100, 50, 2, fill="tint")
        self.assertTrue(item_hit(filled, 50, 25, 1))
        self.assertFalse(item_hit(filled, 2, 2, 0.5))  # corner is outside the ellipse
        tri = Shape("triangle", BLACK, 0, 0, 100, 100, 2, fill="solid")
        self.assertTrue(item_hit(tri, 50, 60, 0.5))
        self.assertFalse(item_hit(tri, 5, 10, 0.5))

    def test_pixel_erase(self):
        ring = erase_item(Shape("ellipse", BLACK, 0, 0, 100, 100, 2), [(100, 50)], 5)
        self.assertEqual(len(ring), 1)  # one gap -> one open piece, no seam split
        self.assertEqual(erase_item(Shape("rect", BLACK, 0, 0, 100, 100, 2, "solid"), [(50, 50)], 5), [])
        self.assertIsNone(erase_item(Shape("rect", BLACK, 0, 0, 100, 100, 2), [(50, 50)], 5))

    def test_bad_kind(self):
        with self.assertRaises(ValueError):
            Shape("star", BLACK, 0, 0, 1, 1, 1)


class TextTests(unittest.TestCase):
    def test_hit_and_erase(self):
        text = TextItem(BLACK, 10, 10, "Hi", 20, 30, 24)
        self.assertTrue(item_hit(text, 20, 20, 1))
        self.assertFalse(item_hit(text, 100, 100, 1))
        self.assertEqual(erase_item(text, [(20, 20)], 1), [])


class StorageTests(unittest.TestCase):
    def test_roundtrip_all_types(self):
        items = [
            Line(BLACK, 0, 0, 10, 10, 2, arrow_end=True, dashed=True, head=6),
            Shape("triangle", (1, 0, 0, 1), 0, 0, 20, 30, 3, "tint"),
            TextItem((0, 0, 1, 1), 5, 6, "Hello\nworld", 24, 60, 56),
        ]
        pages, _ = deserialize_notebook(serialize_notebook([Page("P", items)]))
        line, shape, text = pages[0].items
        self.assertTrue(line.arrow_end and line.dashed and not line.arrow_start)
        self.assertEqual((shape.kind, shape.fill, shape.width), ("triangle", "tint", 3))
        self.assertEqual((text.text, text.size, text.width), ("Hello\nworld", 24, 60))

    def test_reads_version_1(self):
        raw = (b'{"format":"slate","version":1,"pages":[{"title":"Old","strokes":'
               b'[{"color":[0,0,0,1],"points":[[1,2,3],[4,5,3]]}]}]}')
        pages, _ = deserialize_notebook(raw)
        self.assertEqual(len(pages[0].items), 1)


if __name__ == "__main__":
    unittest.main()
