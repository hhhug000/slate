import unittest

from slate.core.model import Stroke
from slate.core.page import Page
from slate.core.storage import deserialize_notebook, serialize_notebook


class StorageTests(unittest.TestCase):
    def test_roundtrip(self):
        a = Stroke((0.1, 0.2, 0.3, 1.0), [(0, 0, 2), (10, 0, 2.5)])
        b = Stroke((1, 0, 0, 0.8), [(100, 100, 4)])
        data = serialize_notebook([Page("X", [a, b], (5, 6, 2.0)), Page("Y")], 1)
        pages, selected = deserialize_notebook(data)
        self.assertEqual(selected, 1)
        self.assertEqual([p.title for p in pages], ["X", "Y"])
        self.assertEqual((pages[0].offset_x, pages[0].offset_y, pages[0].scale), (5, 6, 2.0))
        self.assertEqual(pages[0].items[0].points, a.points)
        self.assertEqual(pages[0].items[1].color, (1, 0, 0, 0.8))

    def test_rejects_invalid_files(self):
        for bad in (b"nope", b"[]", b'{"format":"x"}', b'{"format":"slate","version":99,"pages":[]}',
                    b'{"format":"slate","version":1}'):
            with self.assertRaises(ValueError):
                deserialize_notebook(bad)

    def test_skips_corrupt_strokes(self):
        raw = (b'{"format":"slate","version":1,"pages":[{"title":"P","strokes":'
               b'[{"color":[0,0,0],"points":[[1,2,3]]},{"color":"x"},{"points":[]}]}]}')
        pages, _ = deserialize_notebook(raw)
        self.assertEqual(len(pages[0].items), 1)
        self.assertEqual(pages[0].items[0].color[3], 1.0)


if __name__ == "__main__":
    unittest.main()
