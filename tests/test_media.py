import json
import os
import tempfile
import unittest

import cairo

import slate  # noqa: F401  (selects library versions)
from slate import media
from slate.export import pdf_bytes, png_bytes
from slate.images import ImageSource
from slate.library import Library
from slate.model import ImageItem, Layer, Line, Page, erase_item
from slate.selection import transform_item
from slate.storage import deserialize_notebook, serialize_notebook


def png(width=40, height=20):
    import io

    surface = cairo.ImageSurface(cairo.Format.RGB24, width, height)
    cr = cairo.Context(surface)
    cr.set_source_rgb(1, 0, 0)
    cr.paint()
    out = io.BytesIO()
    surface.write_to_png(out)
    return out.getvalue()


def image(paper=False, y=0):
    return ImageItem(ImageSource.from_bytes(png()), 0, y, 400, 200, 40, 20, paper)


class ImageTests(unittest.TestCase):
    def test_erasers_leave_images_and_copies_share_bytes(self):
        item = image()
        self.assertIsNone(erase_item(item, [(10, 10)], 5))
        copy = transform_item(item, 2.0, dx=5)
        self.assertIs(copy.source, item.source)
        self.assertEqual((copy.x, copy.width), (5, 800))

    def test_exported_notebook_embeds_images(self):
        raw = serialize_notebook([Page("P", [image()])])
        loaded = deserialize_notebook(raw)[0][0].items[0]
        self.assertEqual(loaded.source.data(), png())

    def test_library_stores_each_image_once_outside_the_canvas(self):
        with tempfile.TemporaryDirectory() as folder:
            library = Library(folder)
            item = image()
            library.save("a", Page("A", [item, transform_item(item, dx=500)]))
            self.assertEqual(os.listdir(os.path.join(folder, "assets")), [item.source.digest])
            self.assertLess(os.path.getsize(library.path("a")), 1000)
            self.assertEqual(library.load("a").page.items[1].source.data(), png())
            self.assertEqual(len(library.entries()), 1)

    def test_missing_asset_keeps_its_reference(self):
        with tempfile.TemporaryDirectory() as folder:
            library = Library(folder)
            library.save("a", Page("A", [image()]))
            os.remove(os.path.join(folder, "assets", image().source.digest))
            library.save("a", library.load("a").page)
            with open(library.path("a")) as handle:
                saved = json.load(handle)["pages"][0]["layers"][0]["items"]
            self.assertEqual(saved[0]["asset"], image().source.digest)

    def test_asset_names_cannot_escape_the_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(ValueError):
                Library(folder).assets.get("../../etc/passwd")

    def test_prepare_image(self):
        data, width, height = media.prepare_image(png())
        self.assertEqual((data, width, height), (png(), 40, 20))
        _data, width, height = media.prepare_image(png(5000, 100))
        self.assertEqual((width, height), (4096, 82))
        with self.assertRaises(media.MediaError):
            media.prepare_image(b"not an image")

    def test_image_export(self):
        self.assertTrue(png_bytes(Page("P", [image()])).startswith(b"\x89PNG"))


@unittest.skipIf(media.Poppler is None, "Poppler is not installed")
class PdfTests(unittest.TestCase):
    def test_render_pages(self):
        data = pdf_bytes([Page("A", [Line((0, 0, 0, 1), 0, 0, 100, 0, 2)])] * 3)
        document = media.PdfDocument(data)
        self.assertEqual(document.page_count, 3)
        png_data, width, height, width_pt, height_pt = document.render(0)
        self.assertTrue(png_data.startswith(b"\x89PNG"))
        self.assertAlmostEqual(width / height, width_pt / height_pt, delta=0.05)

    def test_not_a_pdf(self):
        with self.assertRaises(media.MediaError):
            media.PdfDocument(b"%PDF-garbage")

    def test_annotated_pdf_exports_page_for_page(self):
        pages = Layer("PDF", [image(True, 0), image(True, 224)])
        notes = Layer("Notes", [Line((0, 0, 0, 1), 10, 10, 100, 10, 2)])
        document = media.PdfDocument(pdf_bytes([Page("P", layers=[pages, notes])]))
        self.assertEqual(document.page_count, 2)
        self.assertEqual(document.render(0)[3:], (300, 150))
        notes.items.append(Line((0, 0, 0, 1), 600, 10, 700, 10, 2))  # beside the document
        self.assertEqual(media.PdfDocument(pdf_bytes([Page("P", layers=[pages, notes])])).page_count, 1)


if __name__ == "__main__":
    unittest.main()
