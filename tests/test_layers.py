import json
import unittest

from slate.core.model import Stroke
from slate.core.page import Page
from slate.core.storage import deserialize_notebook, serialize_notebook


def stroke(y=0):
    return Stroke((0, 0, 0, 1), [(0, y, 2), (10, y, 2)])


class LayerTests(unittest.TestCase):
    def test_edits_only_touch_selected_layer(self):
        page = Page()
        bottom = page.layer
        page.add_item(stroke())
        top = page.add_layer()
        self.assertEqual((page.layers, page.layer, page.items), ([bottom, top], top, []))
        page.add_item(stroke(5))
        self.assertTrue(page.clear())
        self.assertEqual((len(bottom.items), top.items), (1, []))

    def test_undo_returns_to_the_layer_it_changes(self):
        page = Page()
        bottom = page.layer
        page.add_item(stroke())
        top = page.add_layer()
        page.add_item(stroke(5))
        page.set_active(bottom)
        page.undo()
        self.assertIs(page.layer, top)
        self.assertEqual((len(top.items), len(bottom.items)), (0, 1))

    def test_delete_and_reorder_are_undoable(self):
        page = Page()
        a = page.layer
        page.add_item(stroke())
        b = page.add_layer()
        self.assertTrue(page.move_layer(b, -1))
        self.assertEqual(page.layers, [b, a])
        self.assertFalse(page.move_layer(b, -1))
        self.assertTrue(page.delete_layer(a))
        self.assertEqual(page.layers, [b])
        self.assertFalse(page.delete_layer(b))  # the last one stays
        page.undo()
        self.assertEqual(page.layers, [b, a])
        self.assertEqual(len(a.items), 1)
        page.undo()
        self.assertEqual(page.layers, [a, b])
        page.redo()
        page.redo()
        self.assertEqual(page.layers, [b])
        while page.undo():
            pass
        self.assertEqual((page.layers, a.items), ([a], []))

    def test_hidden_layers_are_not_visible(self):
        page = Page()
        page.add_item(stroke())
        page.add_layer()
        page.add_item(stroke(5))
        page.set_layer_visible(page.layers[0], False)
        self.assertEqual(page.visible_items(), page.layers[1].items)
        self.assertTrue(page.has_items())

    def test_roundtrip(self):
        page = Page("P")
        page.add_item(stroke())
        page.add_layer()
        page.rename_layer(page.layer, "Answers")
        page.set_layer_visible(page.layer, False)
        loaded = deserialize_notebook(serialize_notebook([page]))[0][0]
        self.assertEqual([(l.name, l.visible, len(l.items)) for l in loaded.layers],
                         [("Layer 1", True, 1), ("Answers", False, 0)])
        self.assertEqual(loaded.active, 1)

    def test_version_2_becomes_one_layer(self):
        raw = {"format": "slate", "version": 2, "pages": [{"title": "Old", "items": [
            {"type": "stroke", "color": [0, 0, 0, 1], "points": [[1, 2, 3]]}]}]}
        page = deserialize_notebook(json.dumps(raw).encode())[0][0]
        self.assertEqual((len(page.layers), len(page.items)), (1, 1))


if __name__ == "__main__":
    unittest.main()
