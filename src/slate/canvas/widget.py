"""InfiniteCanvas: a pannable, zoomable drawing surface showing one Page.

Two coordinate systems are used everywhere:

    world   where things are on the infinite page
    screen  widget pixels:  screen = world * page.scale + page.offset

The canvas keeps at most one *gesture* running (see gestures.py). It starts
one when input.py reports a press, according to the current tool.

The canvas doesn't know about the window. It reports back through `host`,
an object with: canvas_changed(), canvas_pressed(), selection_changed(),
layer_blocked() and view_changed().
"""

from gi.repository import Gdk, Gtk

from slate.canvas.gestures import Erase, Freehand, Gesture, LaserDrag, Pan, ShapeDrag
from slate.canvas.input import InputRouter
from slate.canvas.laser import LaserTrails
from slate.canvas.painting import Painter
from slate.canvas.selection import Selector
from slate.canvas.text import TextEditor
from slate.constants import MAX_SCALE, MIN_SCALE
from slate.core.geometry import bounds
from slate.tools import LASER, LINE, SELECT, SHAPE, TEXT


class InfiniteCanvas(Gtk.DrawingArea):
    handles_pen = True  # tells pen/clicks.py to leave presses here alone

    def __init__(self, document, tools, host):
        super().__init__(hexpand=True, vexpand=True, focusable=True)
        self.document = document  # core.files.Document: the page and its file
        self.page = document.page
        self.tools = tools  # shared by every canvas
        self.host = host

        self.gesture = None  # the Gesture in progress, if any
        self.pointer = (0.0, 0.0)  # last known pointer position, screen
        self.hovering = False  # pointer or pen is over the canvas
        self._eraser_end_hovering = False

        # Set by the window.
        self.discard_on_close = False
        self.save_warning = None  # last save error shown, to avoid repeats

        self.editor = TextEditor(self)
        self.selector = Selector(self)
        self.laser = LaserTrails(self)
        self.input = InputRouter(self)
        self.set_draw_func(Painter(self).paint)
        self.update_cursor()

    @property
    def selection(self):
        return self.selector.items

    # ----- view -------------------------------------------------------------------

    def screen_to_world(self, sx, sy):
        page = self.page
        return (sx - page.offset_x) / page.scale, (sy - page.offset_y) / page.scale

    def world_to_screen(self, wx, wy):
        page = self.page
        return wx * page.scale + page.offset_x, wy * page.scale + page.offset_y

    def view_size(self):
        """Widget size, with a sensible guess before the first layout."""
        return self.get_width() or 1280, self.get_height() or 720

    def visible_world_rect(self):
        x0, y0 = self.screen_to_world(0, 0)
        x1, y1 = self.screen_to_world(self.get_width(), self.get_height())
        return x0, y0, x1, y1

    def hover_point(self):
        """World position of the pointer if it is over the canvas, else None."""
        return self.screen_to_world(*self.pointer) if self.hovering else None

    def zoom_at(self, sx, sy, factor):
        """Zoom, keeping the point under (sx, sy) still."""
        page = self.page
        scale = min(MAX_SCALE, max(MIN_SCALE, page.scale * factor))
        if scale == page.scale:
            return
        wx, wy = self.screen_to_world(sx, sy)
        page.scale = scale
        page.offset_x, page.offset_y = sx - wx * scale, sy - wy * scale
        self.queue_draw()

    def zoom_center(self, factor):
        self.zoom_at(self.get_width() / 2.0, self.get_height() / 2.0, factor)

    def pan_by(self, dx, dy):
        self.page.offset_x += dx
        self.page.offset_y += dy
        self.queue_draw()

    def center_on(self, wx, wy):
        self.page.offset_x = self.get_width() / 2.0 - wx * self.page.scale
        self.page.offset_y = self.get_height() / 2.0 - wy * self.page.scale
        self.queue_draw()

    def reset_view(self):
        """100% zoom, centred on whatever is drawn."""
        self.page.scale = 1.0
        items = self.page.visible_items()
        if items:
            x0, y0, x1, y1 = bounds(items)
            self.center_on((x0 + x1) / 2.0, (y0 + y1) / 2.0)
        else:
            self.page.offset_x = self.page.offset_y = 0.0
            self.queue_draw()

    # ----- gestures (driven by input.py) ----------------------------------------------

    def start_gesture(self, x, y, pressure, tilt, erase=False, pan=False):
        self.pointer = (x, y)
        self.host.canvas_pressed()
        self.gesture = self._new_gesture(x, y, pressure, tilt, erase, pan)
        self.update_cursor()

    def _new_gesture(self, x, y, pressure, tilt, erase, pan):
        """Which gesture a press starts. `erase` means the pen's eraser end."""
        tool = self.tools.tool
        if pan or self.tools.space_held:
            return Pan(self, x, y)
        if tool == LASER and not erase:  # changes nothing, so any layer will do
            return LaserDrag(self, x, y)
        if not self.page.layer.visible:
            self.host.layer_blocked()
            return Gesture(self)
        if erase or self.tools.is_eraser:
            self.editor.commit()
            return Erase(self, x, y)
        if tool == TEXT:
            self.editor.press(*self.screen_to_world(x, y))
            return Gesture(self)
        if tool == SELECT:
            return self.selector.press(x, y)
        if tool in (LINE, SHAPE):
            return ShapeDrag(self, x, y)
        return Freehand(self, x, y, pressure, tilt)

    def switch_to_eraser(self, x, y):
        """The press turned out to be the eraser end after drawing had begun."""
        if isinstance(self.gesture, Freehand):
            self.gesture.cancel()
            self.gesture = Erase(self, x, y)
            self.update_cursor()

    def release_gesture_at(self, sample):
        if isinstance(self.gesture, Freehand):
            self.gesture.release_at(sample)

    def finish_gesture(self):
        gesture, self.gesture = self.gesture, None
        if gesture is not None:
            gesture.finish()
        self.update_cursor()

    def is_busy(self):
        return self.input.is_busy()

    def cancel_gesture(self):
        """Complete any drag or text now (before undo, save, switching page)."""
        self.input.finish()
        self.editor.commit()

    def is_editing_text(self):
        return self.editor.active

    # ----- cursor ----------------------------------------------------------------------

    def set_hover(self, hovering, x=None, y=None, eraser_end=None):
        changed = hovering != self.hovering
        self.hovering = hovering
        if x is not None:
            self.pointer = (x, y)
        if eraser_end is not None and eraser_end != self._eraser_end_hovering:
            self._eraser_end_hovering = eraser_end
            changed = True
        if changed:
            self.update_cursor()
        if changed or self.shows_eraser_ring() or self.tools.tool == LASER:
            self.queue_draw()

    def shows_eraser_ring(self):
        if isinstance(self.gesture, Pan) or self.tools.space_held:
            return False
        if self.gesture is not None and self.gesture.is_erasing:
            return True
        return self.hovering and (self.tools.is_eraser or self._eraser_end_hovering)

    def update_cursor(self):
        if self.gesture is not None and self.gesture.cursor:
            name = self.gesture.cursor
        elif self.tools.space_held:
            name = "grab"
        elif self.shows_eraser_ring() or self.tools.tool == LASER:
            name = "none"  # the eraser ring or laser dot is the cursor
        else:
            name = {TEXT: "text", SELECT: "default"}.get(self.tools.tool, "crosshair")
        self.set_cursor(Gdk.Cursor.new_from_name(name, None))
