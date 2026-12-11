"""Drawing one frame of the canvas.

Finished items are cached in two bitmaps: the background plus layers up to
the selected one, and the layers above it. While you draw, only the live
item is repainted, sandwiched between them so it appears in its own layer.
The cache is rebuilt when the page, view, window size or hidden items change.
"""

import math

import cairo
from gi.repository import GLib

from slate.constants import BACKGROUND
from slate.drawing.render import draw_dot_grid, draw_item
from slate.tools import LASER


class Painter:
    def __init__(self, canvas):
        self.canvas = canvas
        self._below = None
        self._above = None
        self._key = None

    def paint(self, _area, cr, width, height):
        canvas, page = self.canvas, self.canvas.page
        canvas.selector.prune_later()
        gesture = canvas.gesture
        hidden = gesture.hidden_items() if gesture else ()
        key = (page.version, page.active, page.offset_x, page.offset_y, page.scale, width, height, bool(hidden))
        if self._below is None or key != self._key:
            self._rebuild(cr.get_target(), width, height, hidden)
            self._key = key
            # Tell the window afterwards: widgets must not change mid-frame.
            GLib.idle_add(lambda: canvas.host.view_changed() or GLib.SOURCE_REMOVE)

        cr.set_source_surface(self._below, 0, 0)
        cr.paint()
        if gesture or canvas.editor.active:
            cr.save()
            self._apply_view(cr)
            if gesture:
                gesture.draw(cr)
            if canvas.editor.active:
                canvas.editor.draw(cr)
            cr.restore()
        if self._above is not None:
            cr.set_source_surface(self._above, 0, 0)
            cr.paint()

        # Overlays, in screen coordinates.
        canvas.selector.draw_overlay(cr)
        if canvas.shows_eraser_ring():
            self._draw_eraser_ring(cr)
        using_laser = canvas.tools.tool == LASER
        if using_laser or canvas.laser.trails:
            show_dot = using_laser and (canvas.hovering or canvas.input.is_busy())
            canvas.laser.draw(cr, canvas.pointer if show_dot else None)

    def _rebuild(self, target, width, height, hidden):
        page = self.canvas.page
        self._below = target.create_similar(cairo.Content.COLOR, width, height)
        cr = cairo.Context(self._below)
        cr.set_source_rgb(*BACKGROUND)
        cr.paint()
        draw_dot_grid(cr, width, height, page.offset_x, page.offset_y, page.scale)
        self._draw_layers(cr, page.layers[:page.active + 1], hidden)
        above = page.layers[page.active + 1:]
        self._above = None
        if any(layer.visible and layer.items for layer in above):
            self._above = target.create_similar(cairo.Content.COLOR_ALPHA, width, height)
            self._draw_layers(cairo.Context(self._above), above)

    def _apply_view(self, cr):
        page = self.canvas.page
        cr.translate(page.offset_x, page.offset_y)
        cr.scale(page.scale, page.scale)
        cr.set_line_cap(cairo.LineCap.ROUND)
        cr.set_line_join(cairo.LineJoin.ROUND)

    def _draw_layers(self, cr, layers, hidden=()):
        x0, y0, x1, y1 = self.canvas.visible_world_rect()
        self._apply_view(cr)
        for layer in layers:
            if not layer.visible:
                continue
            for item in layer.items:
                # Skipping off-screen items keeps huge pages fast.
                if item.intersects(x0, y0, x1, y1) and item not in hidden:
                    draw_item(cr, item, self.canvas.page.scale)

    def _draw_eraser_ring(self, cr):
        cr.save()
        cr.new_path()
        cr.arc(*self.canvas.pointer, self.canvas.tools.eraser_radius, 0, 2 * math.pi)
        cr.set_line_width(3.0)
        cr.set_source_rgba(1, 1, 1, 0.8)
        cr.stroke_preserve()
        cr.set_line_width(1.2)
        cr.set_source_rgba(0.1, 0.1, 0.12, 0.75)
        cr.stroke()
        cr.restore()
