"""Decoding images and rasterizing PDFs (GDK, GdkPixbuf, and Poppler if present)."""

import io
import sys
from collections import OrderedDict

import cairo
import gi
from gi.repository import Gdk, GdkPixbuf, GLib

try:
    gi.require_version("Poppler", "0.18")
    from gi.repository import Poppler
except (ImportError, ValueError):
    Poppler = None

MAX_IMAGE_SIDE = 4096  # larger pictures are scaled down on the way in
MAX_PDF_PAGES = 200
PDF_PIXELS_PER_POINT = 8.0 / 3.0  # 2 pixels per world unit
PDF_MAX_SIDE = 3000
CACHE_BYTES = 256 * 1024 * 1024
# GDK's name for cairo's ARGB32, which is a native-endian 32-bit word.
CAIRO_FORMAT = (Gdk.MemoryFormat.B8G8R8A8_PREMULTIPLIED if sys.byteorder == "little"
                else Gdk.MemoryFormat.A8R8G8B8_PREMULTIPLIED)


class MediaError(ValueError):
    pass


def prepare_image(data):
    """(bytes, width, height) ready to store. Raises MediaError.

    PNG and JPEG are kept as they are; anything else, rotated photos and
    oversized pictures are re-encoded.
    """
    try:
        loader = GdkPixbuf.PixbufLoader()
        loader.write(data)
        loader.close()
        original = loader.get_pixbuf()
        kind = loader.get_format().get_name()
    except GLib.Error as exc:
        raise MediaError(f"not a readable image ({exc.message})") from exc
    if original is None:
        raise MediaError("not a readable image")
    pixbuf = original.apply_embedded_orientation()
    rotated = original.get_option("orientation") not in (None, "1")
    width, height = pixbuf.get_width(), pixbuf.get_height()
    shrink = MAX_IMAGE_SIDE / max(width, height)
    if shrink < 1.0:
        width, height = max(1, round(width * shrink)), max(1, round(height * shrink))
        pixbuf = pixbuf.scale_simple(width, height, GdkPixbuf.InterpType.BILINEAR)
    if kind not in ("png", "jpeg") or rotated or shrink < 1.0:
        _ok, data = pixbuf.save_to_bufferv("png", [], [])
    return bytes(data), width, height


class _SurfaceCache:
    """Decoded images, least recently used dropped first.

    `level` halves the resolution each step, so a zoomed-out view of many
    large pages stays small in memory.
    """

    def __init__(self):
        self._surfaces = OrderedDict()
        self._bytes = 0

    def get(self, source, level):
        key = (source.digest, level)
        if key in self._surfaces:
            self._surfaces.move_to_end(key)
            return self._surfaces[key]
        try:
            surface = self._decode(source.data(), level)
        except (OSError, GLib.Error, cairo.Error, MemoryError):
            return None  # drawn as a placeholder; try again next time
        self._surfaces[key] = surface
        self._bytes += surface.get_stride() * surface.get_height()
        while self._bytes > CACHE_BYTES and len(self._surfaces) > 1:
            _key, old = self._surfaces.popitem(last=False)
            self._bytes -= old.get_stride() * old.get_height()
        return surface

    @staticmethod
    def _decode(data, level):
        texture = Gdk.Texture.new_from_bytes(GLib.Bytes.new(data))
        downloader = Gdk.TextureDownloader.new(texture)
        downloader.set_format(CAIRO_FORMAT)
        pixels, stride = downloader.download_bytes()
        width, height = texture.get_width(), texture.get_height()
        full = cairo.ImageSurface.create_for_data(bytearray(pixels.get_data()), cairo.Format.ARGB32,
                                                  width, height, stride)
        if not level:
            return full
        small = cairo.ImageSurface(cairo.Format.ARGB32, max(1, width >> level), max(1, height >> level))
        cr = cairo.Context(small)
        cr.scale(small.get_width() / width, small.get_height() / height)
        cr.set_source_surface(full, 0, 0)
        cr.get_source().set_filter(cairo.Filter.GOOD)
        cr.paint()
        return small


surfaces = _SurfaceCache()


class PdfDocument:
    """Rasterizes one page at a time so the window can stay responsive."""

    def __init__(self, data):
        if Poppler is None:
            raise MediaError("PDF import needs Poppler (see the README for the package name)")
        try:
            self._document = Poppler.Document.new_from_bytes(GLib.Bytes.new(data), None)
        except GLib.Error as exc:
            raise MediaError(exc.message) from exc
        self.page_count = self._document.get_n_pages()
        if self.page_count < 1:
            raise MediaError("the PDF has no pages")
        if self.page_count > MAX_PDF_PAGES:
            raise MediaError(f"the PDF has {self.page_count} pages; the limit is {MAX_PDF_PAGES}")

    def page_size(self, index):
        """(width, height) of a page in points."""
        return self._document.get_page(index).get_size()

    def render(self, index):
        """(png bytes, pixel width, pixel height, width pt, height pt)."""
        page = self._document.get_page(index)
        width_pt, height_pt = page.get_size()
        scale = min(PDF_PIXELS_PER_POINT, PDF_MAX_SIDE / max(width_pt, height_pt))
        width, height = max(1, round(width_pt * scale)), max(1, round(height_pt * scale))
        surface = cairo.ImageSurface(cairo.Format.RGB24, width, height)
        cr = cairo.Context(surface)
        cr.set_source_rgb(1, 1, 1)
        cr.paint()
        cr.scale(scale, scale)
        page.render(cr)
        out = io.BytesIO()
        surface.write_to_png(out)
        return out.getvalue(), width, height, width_pt, height_pt
