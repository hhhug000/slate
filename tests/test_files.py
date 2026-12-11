import base64
import json
import os
import tempfile
import unittest

from slate.core.files import ChangedOnDisk, Document, OldLibrary, Recent, read_notebook, unused_path, write_atomic
from slate.core.images import ImageSource
from slate.core.model import ImageItem, Stroke
from slate.core.page import Page

PICTURE = b"\x89PNG not really, just bytes"


def stroke():
    return Stroke((0, 0, 0, 1), [(0, 0, 2), (10, 10, 2)])


def picture():
    return ImageItem(ImageSource.from_bytes(PICTURE), 0, 0, 10, 10, 10, 10)


class TempCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = os.path.realpath(temp.name)

    def path(self, name):
        return os.path.join(self.folder, name)


class DocumentTests(TempCase):
    def test_nothing_is_written_without_a_chosen_file(self):
        document = Document(Page("Page 1"))
        self.assertFalse(document.unsaved)
        document.page.add_item(stroke())
        self.assertTrue(document.unsaved)
        self.assertFalse(document.save())
        self.assertEqual(os.listdir(self.folder), [])

    def test_blank_page_is_not_worth_asking_about(self):
        document = Document(Page("Page 1"))
        document.page.add_item(stroke())
        document.page.undo()
        self.assertFalse(document.unsaved)

    def test_one_self_contained_file(self):
        document = Document(Page("Page 1", [picture()]))
        document.save_as(self.path("Lesson.slate"))
        self.assertEqual(os.listdir(self.folder), ["Lesson.slate"])
        page = read_notebook(self.path("Lesson.slate"))[0][0]
        self.assertEqual((page.title, page.items[0].source.data()), ("Lesson", PICTURE))

    def test_keeps_the_file_up_to_date(self):
        document = Document(Page("Page 1"))
        document.save_as(self.path("a.slate"))
        self.assertFalse(document.save())  # nothing changed
        document.page.add_item(stroke())
        self.assertTrue(document.unsaved)
        self.assertTrue(document.save())
        self.assertFalse(document.unsaved)
        self.assertEqual(len(read_notebook(self.path("a.slate"))[0][0].items), 1)

    def test_never_overwrites_outside_changes(self):
        document = Document(Page("Page 1"))
        document.save_as(self.path("a.slate"))
        with open(self.path("a.slate"), "w") as handle:
            handle.write("written by something else")
        document.page.add_item(stroke())
        with self.assertRaises(ChangedOnDisk):
            document.save()
        os.remove(self.path("a.slate"))
        with self.assertRaises(ChangedOnDisk):  # nor bring back a moved file
            document.save()
        document.save_as(self.path("b.slate"))
        self.assertFalse(document.unsaved)

    def test_failed_save_as_changes_nothing(self):
        document = Document(Page("Mine"))
        with self.assertRaises(OSError):
            document.save_as(self.path("no/such/folder.slate"))
        self.assertEqual((document.path, document.page.title), (None, "Mine"))

    def test_atomic_write_keeps_permissions_and_symlinks(self):
        real, link = self.path("real"), self.path("link")
        write_atomic(real, b"1")
        os.chmod(real, 0o600)
        os.symlink(real, link)
        write_atomic(link, b"2")
        self.assertTrue(os.path.islink(link))
        self.assertEqual(os.stat(real).st_mode & 0o777, 0o600)
        with open(real, "rb") as handle:
            self.assertEqual(handle.read(), b"2")
        self.assertEqual(sorted(os.listdir(self.folder)), ["link", "real"])


class RecentTests(TempCase):
    def test_remembers_order_and_skips_missing(self):
        recent = Recent(self.path("state/recent.json"))
        for name in ("a", "b"):
            Document(Page(name)).save_as(self.path(f"{name}.slate"))
            recent.add(self.path(f"{name}.slate"))
        again = Recent(self.path("state/recent.json"))
        self.assertEqual([os.path.basename(e.path) for e in again.entries()], ["b.slate", "a.slate"])
        self.assertEqual(again.folder, self.folder)
        os.rename(self.path("b.slate"), self.path("away"))
        self.assertEqual(len(again.entries()), 1)
        self.assertEqual(len(again.paths), 2)  # it may come back
        again.remove(self.path("a.slate"))
        self.assertTrue(os.path.exists(self.path("a.slate")))

    def test_corrupt_state_starts_fresh(self):
        write_atomic(self.path("recent.json"), b"[1,2")
        self.assertEqual(Recent(self.path("recent.json")).paths, [])

    def test_unused_path(self):
        write_atomic(self.path("A-B.slate"), b"x")
        self.assertEqual(unused_path(self.folder, "A/B"), self.path("A-B 2.slate"))


class MigrationTests(TempCase):
    def old_canvas(self, name, items):
        library = self.path("library")
        os.makedirs(os.path.join(library, "assets"), exist_ok=True)
        document = {"format": "slate", "version": 4, "pages": [
            {"title": "Page 1", "layers": [{"name": "Layer 1", "items": items}]}]}
        write_atomic(os.path.join(library, name), json.dumps(document).encode())

    def test_converts_to_self_contained_files_and_keeps_originals(self):
        digest = ImageSource.from_bytes(PICTURE).digest
        image = {"type": "image", "at": [0, 0], "extent": [10, 10], "pixels": [10, 10], "asset": digest}
        self.old_canvas("one.slate", [image])
        self.old_canvas("two.slate", [dict(image, asset="0" * 64)])  # picture is missing
        write_atomic(self.path("library/assets/" + digest), PICTURE)
        old = OldLibrary(self.path("library"))
        target = self.path("mine")
        os.mkdir(target)
        done, failed = old.migrate(target)
        self.assertEqual((done, failed), ([os.path.join(target, "Page 1.slate")], 1))
        with open(done[0]) as handle:
            item = json.load(handle)["pages"][0]["layers"][0]["items"][0]
        self.assertEqual(base64.b64decode(item["data"]), PICTURE)
        self.assertTrue(os.path.exists(self.path("library/moved/one.slate")))
        self.assertEqual(old.files(), [self.path("library/two.slate")])  # left alone


if __name__ == "__main__":
    unittest.main()
