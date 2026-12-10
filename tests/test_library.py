import os
import tempfile
import unittest

from slate.library import Document, Library
from slate.model import Page, Stroke


def stroke():
    return Stroke((0, 0, 0, 1), [(0, 0, 2), (10, 10, 2)])


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.library = Library(os.path.join(self.temp.name, "library"))

    def test_blank_new_canvas_is_not_written(self):
        document = Document(Page("Page 1"))
        document.save(self.library)
        self.assertEqual(self.library.entries(), [])

    def test_saved_when_drawn_or_renamed(self):
        drawn = Document(Page("Drawn"))
        drawn.page.add_item(stroke())
        drawn.save(self.library)
        named = Document(Page("Named"))
        named.renamed = True
        named.save(self.library)
        self.assertEqual({e.page.title for e in self.library.entries()}, {"Drawn", "Named"})

    def test_view_change_keeps_modified_time(self):
        document = Document(Page("A", [stroke()]))
        document.save(self.library, force=True)
        first = document.modified
        document.page.offset_x = 50
        document.save(self.library)
        entry = self.library.load(document.id)
        self.assertEqual((entry.modified, entry.page.offset_x), (first, 50))

    def test_clearing_is_persisted(self):
        document = Document(Page("A"))
        document.page.add_item(stroke())
        document.save(self.library)
        document.page.clear()
        document.save(self.library)
        self.assertEqual(self.library.load(document.id).page.items, [])

    def test_failed_save_stays_unsaved(self):
        blocker = os.path.join(self.temp.name, "file")
        open(blocker, "w").close()
        broken = Library(os.path.join(blocker, "library"))
        document = Document(Page("A"))
        document.page.add_item(stroke())
        with self.assertRaises(OSError):
            document.save(broken)
        document.save(self.library)  # retried later, still considered changed
        self.assertEqual(len(self.library.entries()), 1)

    def test_corrupt_files_are_skipped_and_kept(self):
        os.makedirs(self.library.directory)
        bad = self.library.path("bad")
        with open(bad, "w") as handle:
            handle.write("not json")
        self.assertEqual(self.library.entries(), [])
        self.assertTrue(os.path.exists(bad))

    def test_set_aside(self):
        self.library.save("abc", Page("A"))
        self.library.set_aside("abc")
        self.assertEqual(self.library.entries(), [])
        self.assertTrue(os.path.exists(os.path.join(self.library.directory, "deleted", "abc.slate")))


if __name__ == "__main__":
    unittest.main()
