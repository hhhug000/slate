import unittest

from slate.drawing.export import NothingToExport, pdf_bytes, png_bytes
from slate.core.model import Line, Shape, Stroke, TextItem
from slate.core.page import Page
from slate.core.geometry import items_in_lasso, topmost_at, transform_item

BLACK = (0, 0, 0, 1)
SQUARE = [(0, 0), (100, 0), (100, 100), (0, 100)]


class SelectionTests(unittest.TestCase):
    def test_lasso_needs_most_of_an_item(self):
        inside = Stroke(BLACK, [(10, 10, 2), (50, 50, 2)])
        mostly_out = Line(BLACK, 90, 50, 400, 50, 2)
        shape = Shape("rect", BLACK, 20, 20, 60, 60, 2)
        self.assertEqual(items_in_lasso([inside, mostly_out, shape], SQUARE), [inside, shape])
        self.assertEqual(items_in_lasso([inside], SQUARE[:2]), [])

    def test_topmost_wins(self):
        a, b = Line(BLACK, 0, 0, 100, 0, 4), Line(BLACK, 0, 0, 100, 0, 4)
        self.assertIs(topmost_at([a, b], 50, 0, 2), b)
        self.assertIsNone(topmost_at([a, b], 50, 50, 2))

    def test_transform_copies_every_type(self):
        stroke = transform_item(Stroke(BLACK, [(0, 0, 2), (10, 0, 2)]), dx=5, dy=7)
        self.assertEqual(stroke.points, [(5, 7, 2), (15, 7, 2)])
        original = Line(BLACK, 10, 10, 20, 10, 2, arrow_end=True, head=8)
        line = transform_item(original, 2.0, (10, 10))
        self.assertEqual((line.x1, line.width, line.head, original.x1), (30, 4, 16, 20))
        shape = transform_item(Shape("ellipse", BLACK, 0, 0, 10, 20, 2, "tint"), 0.5)
        self.assertEqual((shape.x1, shape.y1, shape.fill), (5, 10, "tint"))
        text = transform_item(TextItem(BLACK, 4, 4, "a", 20, 10, 24), 2.0, (4, 4), 1, 0)
        self.assertEqual((text.x, text.size, text.width), (5, 40, 20))


class ExportTests(unittest.TestCase):
    def page(self):
        page = Page("P", [Stroke(BLACK, [(0, 0, 4), (200, 100, 4)])])
        page.add_layer()
        page.add_item(TextItem(BLACK, 0, 0, "Hello", 24, 60, 30))
        return page

    def test_png_and_pdf(self):
        self.assertTrue(png_bytes(self.page()).startswith(b"\x89PNG"))
        self.assertTrue(pdf_bytes([self.page(), Page("blank"), self.page()]).startswith(b"%PDF"))

    def test_png_size_follows_content_and_is_capped(self):
        data = png_bytes(Page("P", [Line(BLACK, 0, 0, 100, 0, 2)]))
        self.assertEqual((int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")), (332, 132))
        huge = png_bytes(Page("P", [Line(BLACK, 0, 0, 100000, 0, 2)]))
        self.assertEqual(int.from_bytes(huge[16:20], "big"), 8000)

    def test_hidden_only_is_nothing_to_export(self):
        page = Page("P", [Line(BLACK, 0, 0, 10, 0, 2)])
        page.set_layer_visible(page.layer, False)
        with self.assertRaises(NothingToExport):
            png_bytes(page)
        with self.assertRaises(NothingToExport):
            pdf_bytes([page, Page("blank")])


if __name__ == "__main__":
    unittest.main()
