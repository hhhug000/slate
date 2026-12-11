"""The Select tool, and the edits that work on a selection (or paste into one).

Selected items always belong to the selected layer.
"""

import math
import time

from gi.repository import Gdk, GLib, Gtk

from slate.canvas.gestures import Gesture
from slate.core.geometry import bounds, items_in_lasso, topmost_at, transform_item
from slate.core.model import ImageItem, TextItem
from slate.drawing.render import draw_item

HANDLE_RADIUS_PX = 7.0  # the round resize handle
HANDLE_REACH_PX = 16.0
TAP_SLOP_PX = 4.0  # a shorter "drag" counts as a tap
DOUBLE_TAP_PX = 14.0  # pen taps jitter more than mouse clicks
PASTE_OFFSET_PX = 24.0


class Lasso(Gesture):
    """Drawing a loop around things.

    `under` is the PDF page the press landed on, if any. It is selected when
    the loop catches nothing. That covers taps, however much a pen wobbles.
    """

    def __init__(self, canvas, wx, wy, under=None):
        super().__init__(canvas)
        self.loop = [(wx, wy)]
        self.under = under

    def move(self, samples):
        self.loop.append(self.canvas.screen_to_world(samples[-1][0], samples[-1][1]))
        self.canvas.queue_draw()

    def finish(self):
        xs, ys = [x for x, _y in self.loop], [y for _x, y in self.loop]
        size = max(max(xs) - min(xs), max(ys) - min(ys)) * self.canvas.page.scale
        chosen = items_in_lasso(self.canvas.page.items, self.loop) if size >= TAP_SLOP_PX else []
        if not chosen and self.under is not None:
            chosen = [self.under]
        self.canvas.selector.set(chosen)


class Transform(Gesture):
    """Moving the selection, or resizing it by its corner handle."""

    def __init__(self, canvas, wx, wy, resize=False):
        super().__init__(canvas)
        self.grab = (wx, wy)
        self.resize = resize
        self.factor, self.origin, self.dx, self.dy = 1.0, (0.0, 0.0), 0.0, 0.0
        canvas.queue_draw()

    def move(self, samples):
        wx, wy = self.canvas.screen_to_world(samples[-1][0], samples[-1][1])
        gx, gy = self.grab
        if not self.resize:
            self.dx, self.dy = wx - gx, wy - gy
        else:  # about the top-left corner, keeping proportions
            x0, y0, x1, y1 = bounds(self.canvas.selection)
            w, h = max(x1 - x0, 1e-6), max(y1 - y0, 1e-6)
            start = (gx - x0) * w + (gy - y0) * h
            now = (wx - x0) * w + (wy - y0) * h
            self.factor = min(50.0, max(0.05, now / start)) if start > 0 else 1.0
            self.origin = (x0, y0)
        self.canvas.queue_draw()

    def apply_to(self, x, y):
        ox, oy = self.origin
        return ox + (x - ox) * self.factor + self.dx, oy + (y - oy) * self.factor + self.dy

    def hidden_items(self):
        return set(self.canvas.selection)

    def draw(self, cr):
        ox, oy = self.origin
        cr.save()
        cr.translate(ox + self.dx, oy + self.dy)
        cr.scale(self.factor, self.factor)
        cr.translate(-ox, -oy)
        for item in self.canvas.selection:
            draw_item(cr, item, self.canvas.page.scale)
        cr.restore()

    def finish(self):
        canvas, page = self.canvas, self.canvas.page
        selected = canvas.selection
        x0, y0, x1, y1 = bounds(selected)
        moved = math.hypot(self.dx, self.dy) * page.scale
        grown = abs(self.factor - 1.0) * max(x1 - x0, y1 - y0) * page.scale
        if max(moved, grown) >= TAP_SLOP_PX:
            new = {item: transform_item(item, self.factor, self.origin, self.dx, self.dy) for item in selected}
            canvas.selector.replace([new.get(item, item) for item in page.items], list(new.values()))
        else:  # a tap inside a group picks just the item under it
            hit = topmost_at(page.items, *self.grab, HANDLE_REACH_PX / 2 / page.scale)
            if hit is not None:
                canvas.selector.set([hit])
        canvas.queue_draw()


class Selector:
    def __init__(self, canvas):
        self.canvas = canvas
        self.items = []
        self._last_tap = None  # (time, x, y), for double taps

    # ----- the selection itself ------------------------------------------------

    def set(self, items):
        had_selection = bool(self.items)
        self.items = list(items)
        if had_selection != bool(self.items):
            self.canvas.host.selection_changed()
        self.canvas.queue_draw()

    def clear(self):
        self.set([])

    def is_stale(self):
        """True if something selected has since been erased or undone."""
        return bool(self.items) and any(item not in self.canvas.page.items for item in self.items)

    def prune(self):
        if self.is_stale():
            present = set(self.canvas.page.items)
            self.set([item for item in self.items if item in present])

    # ----- pressing with the Select tool ----------------------------------------

    def press(self, x, y):
        """Work out what a press means and return the gesture for the drag."""
        canvas = self.canvas
        canvas.grab_focus()  # for Delete, Ctrl+A, Ctrl+D, Escape
        double = self._is_double_tap(x, y)
        wx, wy = canvas.screen_to_world(x, y)
        if canvas.editor.active:  # text opened by a double tap
            if canvas.editor.contains(wx, wy):
                return Gesture(canvas)
            canvas.editor.commit()
        self.prune()
        page = canvas.page
        reach = HANDLE_REACH_PX / 2 / page.scale
        if double:
            hit = topmost_at(page.items, wx, wy, reach)
            if isinstance(hit, TextItem):
                self.clear()
                canvas.editor.edit_item(hit)
                return Gesture(canvas)
        if self.items:
            x0, y0, x1, y1 = bounds(self.items)
            hx, hy = canvas.world_to_screen(x1, y1)
            if math.hypot(x - hx, y - hy) <= HANDLE_REACH_PX:
                return Transform(canvas, wx, wy, resize=True)
            if x0 <= wx <= x1 and y0 <= wy <= y1:
                return Transform(canvas, wx, wy)
        hit = topmost_at(page.items, wx, wy, reach)
        # A PDF page often fills the view, so dragging across an unselected one
        # draws a loop (to circle writing on it) instead of moving the page.
        is_pdf_page = isinstance(hit, ImageItem) and hit.paper
        if hit is not None and not is_pdf_page:
            self.set([hit])
            return Transform(canvas, wx, wy)
        self.clear()
        return Lasso(canvas, wx, wy, under=hit)

    def _is_double_tap(self, x, y):
        now, last = time.monotonic(), self._last_tap
        self._last_tap = (now, x, y)
        limit = Gtk.Settings.get_default().get_property("gtk-double-click-time") / 1000.0
        if last is None or now - last[0] > limit or math.hypot(x - last[1], y - last[2]) > DOUBLE_TAP_PX:
            return False
        self._last_tap = None  # a third tap starts over
        return True

    # ----- edits (each one undo step) ---------------------------------------------

    def replace(self, new_items, new_selection):
        self.canvas.page.set_items(new_items)
        self.set(new_selection)
        self.canvas.host.canvas_changed()

    def _ready(self):
        """Finish anything in progress and drop vanished items first."""
        self.canvas.cancel_gesture()
        self.prune()
        return bool(self.items) and self.canvas.page.layer.visible

    def delete(self):
        if self._ready():
            gone = set(self.items)
            self.replace([item for item in self.canvas.page.items if item not in gone], [])

    def duplicate(self):
        if self._ready():
            offset = PASTE_OFFSET_PX / self.canvas.page.scale
            copies = [transform_item(item, dx=offset, dy=offset) for item in self.items]
            self.replace(self.canvas.page.items + copies, copies)

    def copy(self):
        """Detached copies of the selected items, in drawing order."""
        self.canvas.cancel_gesture()
        self.prune()
        chosen = set(self.items)
        return [transform_item(item) for item in self.canvas.page.items if item in chosen]

    def select_all(self):
        if self.canvas.page.layer.visible:
            self.set(self.canvas.page.items)

    def paste(self, items, at=None):
        """Paste copies centred on `at`, else under the pointer or mid-view."""
        canvas = self.canvas
        canvas.cancel_gesture()
        if not items:
            return
        page = canvas.page
        if not page.layer.visible:
            canvas.host.layer_blocked()
            return
        width, height = canvas.view_size()
        tx, ty = at or canvas.hover_point() or canvas.screen_to_world(width / 2.0, height / 2.0)
        x0, y0, x1, y1 = bounds(items)
        dx, dy = tx - (x0 + x1) / 2.0, ty - (y0 + y1) / 2.0
        # Never land exactly on an identical spot: it would look like nothing happened.
        step = PASTE_OFFSET_PX / page.scale
        taken = [(i.min_x, i.min_y) for i in page.items]
        while any(abs(x - (x0 + dx)) < step / 4 and abs(y - (y0 + dy)) < step / 4 for x, y in taken):
            dx, dy = dx + step, dy + step
        copies = [transform_item(item, dx=dx, dy=dy) for item in items]
        self.replace(page.items + copies, copies)

    def paste_picture(self, source, pixel_width, pixel_height, at=None):
        """Place a picture at its natural size, shrunk to fit the view."""
        view_width, view_height = self.canvas.view_size()
        fit = min(1.0, 0.8 * view_width / pixel_width, 0.8 * view_height / pixel_height)
        scale = self.canvas.page.scale
        picture = ImageItem(source, 0.0, 0.0, pixel_width * fit / scale, pixel_height * fit / scale,
                            pixel_width, pixel_height)
        self.paste([picture], at)

    def add_pdf_pages(self, layer, pages):
        """Put PDF pages on `layer`, beneath its other items so writing that is
        already there stays visible."""
        self.canvas.cancel_gesture()
        self.clear()
        page = self.canvas.page
        if layer in page.layers:
            page.set_active(layer)
        items = list(page.items)
        existing = [i for i, item in enumerate(items) if isinstance(item, ImageItem) and item.paper]
        at = existing[-1] + 1 if existing else 0
        items[at:at] = pages
        self.replace(items, pages if len(pages) == 1 else [])

    # ----- keyboard ---------------------------------------------------------------

    def handle_key(self, keyval, state):
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        if ctrl and keyval in (Gdk.KEY_a, Gdk.KEY_A):
            self.select_all()
        elif ctrl and keyval in (Gdk.KEY_d, Gdk.KEY_D):
            self.duplicate()
        elif keyval in (Gdk.KEY_Delete, Gdk.KEY_KP_Delete, Gdk.KEY_BackSpace):
            self.delete()
        elif keyval == Gdk.KEY_Escape:
            self.clear()
        else:
            return False
        return True

    # ----- drawing -------------------------------------------------------------------

    def draw_overlay(self, cr):
        """The loop being drawn, or the box and handle, in screen coordinates."""
        canvas = self.canvas
        gesture = canvas.gesture
        cr.save()
        cr.set_source_rgba(0.21, 0.52, 0.89, 0.95)
        cr.set_line_width(1.5)
        if isinstance(gesture, Lasso):
            cr.set_dash([5.0, 4.0])
            cr.move_to(*canvas.world_to_screen(*gesture.loop[0]))
            for point in gesture.loop[1:]:
                cr.line_to(*canvas.world_to_screen(*point))
            cr.stroke()
        if self.items:
            x0, y0, x1, y1 = bounds(self.items)
            if isinstance(gesture, Transform):
                (x0, y0), (x1, y1) = gesture.apply_to(x0, y0), gesture.apply_to(x1, y1)
            sx0, sy0 = canvas.world_to_screen(x0, y0)
            sx1, sy1 = canvas.world_to_screen(x1, y1)
            cr.set_dash([5.0, 4.0])
            cr.rectangle(sx0, sy0, sx1 - sx0, sy1 - sy0)
            cr.stroke()
            cr.set_dash([])
            cr.arc(sx1, sy1, HANDLE_RADIUS_PX, 0, 2 * math.pi)
            cr.set_source_rgb(1, 1, 1)
            cr.fill_preserve()
            cr.set_source_rgba(0.21, 0.52, 0.89, 1)
            cr.set_line_width(2.0)
            cr.stroke()
        cr.restore()

    def prune_later(self):
        """prune() from inside a draw, where widgets must not be changed."""
        if self.is_stale():
            GLib.idle_add(lambda: self.prune() or GLib.SOURCE_REMOVE)
