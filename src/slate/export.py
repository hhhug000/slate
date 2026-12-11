"""Render canvases to PNG and PDF bytes. Hidden layers are left out."""

import io

import cairo

from slate.constants import BACKGROUND
from slate.render import draw_item
from slate.selection import bounds

MARGIN = 32.0  # world units of paper around the content
PNG_SCALE = 2.0  # pixels per world unit
PNG_MAX_SIDE = 8000
PDF_SCALE = 0.75  # points per world unit (96 dpi screen -> 72 dpi paper)
PDF_MAX_SIDE = 14400.0  # largest page PDF viewers accept


class NothingToExport(ValueError):
    pass


def _frame(page):
    """(items, x0, y0, width, height) in world units, or None if blank."""
    items = page.visible_items()
    if not items:
        return None
    x0, y0, x1, y1 = bounds(items)
    return items, x0 - MARGIN, y0 - MARGIN, x1 - x0 + 2 * MARGIN, y1 - y0 + 2 * MARGIN


def _paint(cr, items, x0, y0, scale):
    cr.set_source_rgb(*BACKGROUND)
    cr.paint()
    cr.scale(scale, scale)
    cr.translate(-x0, -y0)
    cr.set_line_cap(cairo.LineCap.ROUND)
    cr.set_line_join(cairo.LineJoin.ROUND)
    for item in items:
        draw_item(cr, item)  # full detail, whatever the output size


def png_bytes(page):
    frame = _frame(page)
    if frame is None:
        raise NothingToExport("this page is blank")
    items, x0, y0, width, height = frame
    scale = min(PNG_SCALE, PNG_MAX_SIDE / max(width, height))
    surface = cairo.ImageSurface(cairo.Format.RGB24, max(1, round(width * scale)), max(1, round(height * scale)))
    _paint(cairo.Context(surface), items, x0, y0, scale)
    out = io.BytesIO()
    surface.write_to_png(out)
    return out.getvalue()


def pdf_bytes(pages):
    """One PDF page per canvas, each sized to its content; blank ones skipped."""
    frames = [f for f in map(_frame, pages) if f is not None]
    if not frames:
        raise NothingToExport("there is nothing drawn")
    out = io.BytesIO()
    surface = cairo.PDFSurface(out, 1, 1)
    for items, x0, y0, width, height in frames:
        scale = min(PDF_SCALE, PDF_MAX_SIDE / max(width, height))
        surface.set_size(width * scale, height * scale)
        cr = cairo.Context(surface)
        _paint(cr, items, x0, y0, scale)
        cr.show_page()
    surface.finish()
    return out.getvalue()
