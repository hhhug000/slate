"""Render canvases to PNG and PDF bytes. Hidden layers are left out."""

import io

import cairo

from slate.constants import BACKGROUND
from slate.core.model import ImageItem
from slate.drawing.render import draw_item
from slate.core.geometry import bounds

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
        draw_item(cr, item, full_detail=True)  # whatever the output size


def _paper_frames(page):
    """One frame per imported PDF page, if all the writing sits on them.

    Otherwise None, and the canvas is exported as a single page so nothing
    written beside the document gets cut off.
    """
    items = page.visible_items()
    papers = [i for i in items if isinstance(i, ImageItem) and i.paper]
    if not papers:
        return None
    for item in items:
        if item in papers:
            continue
        cx, cy = (item.min_x + item.max_x) / 2, (item.min_y + item.max_y) / 2
        if not any(p.min_x <= cx <= p.max_x and p.min_y <= cy <= p.max_y for p in papers):
            return None
    return [([i for i in items if i.intersects(p.min_x, p.min_y, p.max_x, p.max_y)],
             p.min_x, p.min_y, p.width, p.height) for p in papers]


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
    frames = []
    for page in pages:
        frames.extend(_paper_frames(page) or [f for f in [_frame(page)] if f is not None])
    if not frames:
        raise NothingToExport("there is nothing drawn")
    out = io.BytesIO()
    surface = cairo.PDFSurface(out, 1, 1)
    for items, x0, y0, width, height in frames:
        scale = min(PDF_SCALE, PDF_MAX_SIDE / max(width, height))
        surface.set_size(width * scale, height * scale)
        cr = cairo.Context(surface)
        cr.rectangle(0, 0, width * scale, height * scale)
        cr.clip()
        _paint(cr, items, x0, y0, scale)
        cr.show_page()
    surface.finish()
    return out.getvalue()
