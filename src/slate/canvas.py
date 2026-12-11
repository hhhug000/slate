"""InfiniteCanvas: a pannable, zoomable Gtk.DrawingArea bound to one Page."""

import math
import time

import cairo
from gi.repository import Gdk, GLib, Gtk, Pango

from slate import stylus
from slate.constants import (
    BACKGROUND,
    HIGHLIGHT_ALPHA,
    HIGHLIGHT_WIDTH_FACTOR,
    LASER_FADE_SECONDS,
    MAX_SCALE,
    MIN_POINT_DIST_PX,
    SNAP_HOLD_SECONDS,
    SNAP_HOLD_SLOP_PX,
    MIN_SCALE,
    DEFAULT_PRESSURE,
    TILT_MAX_WIDEN,
    TILT_MIN_ALPHA,
    TIP_OFF_PRESSURE,
    TIP_ON_PRESSURE,
)
from slate.model import ImageItem, Line, Shape, Stroke, TextItem, erase_item, item_hit
from slate.render import draw_dot_grid, draw_item, measure_text, text_layout
from slate.selection import bounds, items_in_lasso, topmost_at, transform_item
from slate.snapping import recognize
from slate.tools import ARROWS, HIGHLIGHTER, LASER, LINE, PIXEL_ERASER, SELECT, SHAPE, TEXT

# Input sources that can own a gesture.
STYLUS, DRAG, MIDDLE, TIP = "stylus", "drag", "middle", "pressure-tip"

TIP_STALE_SECONDS = 0.3  # a pressure-tip stroke with no events for this long is over
PAN_BUTTONS = (Gdk.BUTTON_MIDDLE, Gdk.BUTTON_SECONDARY)  # incl. pen barrel buttons
MIN_SHAPE_PX = 3.0  # shapes/lines smaller than this on screen are accidental taps
HANDLE_RADIUS_PX = 7.0  # resize handle of a selection
HANDLE_REACH_PX = 16.0
TAP_SLOP_PX = 4.0  # a "drag" shorter than this is a tap
DOUBLE_TAP_PX = 14.0  # pen taps jitter more than mouse clicks
PASTE_OFFSET_PX = 24.0


class _TextEdit:
    """Text being typed on the canvas (world coordinates)."""

    def __init__(self, x, y, size, color, text="", original=None, index=None, before=None):
        self.x, self.y = x, y
        self.size = size
        self.color = color
        self.text = text
        self.original = original  # TextItem being edited, or None for new text
        self.index = index  # its position in page.items
        self.before = before  # page.items before editing began (for undo)


class InfiniteCanvas(Gtk.DrawingArea):
    """View transform: screen = world * scale + offset.

    Input design
    ------------
    Pen and mouse share one pipeline (_input_begin/_input_move/_input_end).
    Whichever controller sees a press first *owns* it until release:

    * Gtk.GestureStylus handles tablet pens: pressure, tilt, backlog and
      the eraser tip.
    * Gtk.GestureDrag handles the mouse, and also tablet pens if the
      stylus gesture does not pick up the press (driver/compositor
      combinations differ). It reads pressure, tilt, eraser and motion
      history straight from the events, so pens still draw with pressure.
    * If the drag gesture saw the press first and the stylus gesture fires
      afterwards for the same press, ownership moves to the stylus.
    * Pressure-tip fallback: some driver/compositor setups (e.g. the
      official XP-Pen driver with the tip mapped to a mouse click, on KDE
      Wayland) never deliver a tip press to GTK; the pen only hovers. Hover
      events still carry pressure, so a stroke starts when pressure rises
      above TIP_ON_PRESSURE and ends when it drops below TIP_OFF_PRESSURE.
      After any stroke the fallback re-arms only once pressure falls back
      below TIP_OFF_PRESSURE, so it never restarts a stroke on lift-off.
    * Self-healing: if the controller that owns a gesture is no longer
      active (its release was never delivered, e.g. a pen leaving
      proximity mid-pan), the next press recovers instead of being ignored.
    """

    def __init__(self, page, tools, on_changed, on_press=None, on_blocked=None, on_view=None,
                 on_selection=None):
        super().__init__()
        self.page = page
        self.tools = tools
        self.on_changed = on_changed  # called after any item/history change
        self.on_press = on_press  # called when any press/tap starts on the canvas
        self.on_blocked = on_blocked  # called on trying to edit a hidden layer
        self.on_view = on_view  # called after pan, zoom, resize or content change
        self._text = None  # _TextEdit while typing
        self.on_selection = on_selection  # called when the selection appears or goes
        self.selection = []  # selected items, all on the selected layer
        self._lasso = []  # world points of the loop being drawn
        self._tap_page = None  # PDF page to select if this press is only a tap
        self._drag_transform = None  # (factor, origin, dx, dy) while moving/resizing
        self._last_tap = None  # (time, x, y) of the previous select-tool press
        self._trails = []  # laser: lists of (world x, world y, time)
        self._hold = None  # (x, y, since): where the pen has been resting
        self._hold_timer = None
        self._rough = None  # freehand stroke a snapped shape replaced
        self._laser_timer = None

        self.set_hexpand(True)
        self.set_vexpand(True)
        self.set_draw_func(self._draw)

        self._pointer = (0.0, 0.0)
        self._last_input = (0.0, 0.0)  # last position fed to the active gesture
        self._owner = None  # STYLUS | DRAG | MIDDLE while a gesture is active
        self._mode = None  # None | "draw" | "erase" | "pan"
        self._live = None  # Stroke being drawn
        self._live_tilt_sum = 0.0
        self._live_tilt_n = 0
        self._erased = []  # [(index, stroke)] during a stroke-eraser gesture
        self._erase_kind = None  # tools.STROKE_ERASER or tools.PIXEL_ERASER
        self._erase_before = None  # stroke list before a pixel-eraser gesture
        self._erase_changed = False
        self._hover = False  # pointer/pen is over the canvas
        self._hover_eraser_tip = False  # pen's eraser end is hovering
        self._last_erase = None  # last eraser position (world)
        self._pan_origin = None  # (offset_x, offset_y) when panning began
        self._press_pos = (0.0, 0.0)  # widget coords where the gesture began
        self._drag_origin = (0.0, 0.0)  # GestureDrag start point
        self._zoom_start_scale = 1.0
        self._cache = None  # background + layers up to the selected one
        self._cache_above = None  # layers above the selected one (or None)
        self._cache_key = None
        self._hover_logged = 0
        self._debug_n = 0
        self._tip_armed = True
        self._tip_last_event = 0.0

        # Tablet pen: pressure, tilt, backlog, eraser tip.
        pen = Gtk.GestureStylus()
        pen.connect("down", self._on_stylus_down)
        pen.connect("motion", self._on_stylus_motion)
        pen.connect("up", self._on_stylus_up)
        pen.connect("proximity", self._on_stylus_proximity)
        pen.connect("cancel", lambda *_: self._input_end(STYLUS))
        self.add_controller(pen)

        # Mouse (and pen fallback) with the primary button.
        drag = Gtk.GestureDrag(button=Gdk.BUTTON_PRIMARY)
        drag.connect("drag-begin", self._on_drag_begin)
        drag.connect("drag-update", self._on_drag_update)
        drag.connect("drag-end", lambda *_: self._input_end(DRAG))
        drag.connect("cancel", lambda *_: self._input_end(DRAG))
        self.add_controller(drag)

        # Middle/right-button pan (mouse, or the pen's barrel buttons).
        pan = Gtk.GestureDrag(button=0)
        pan.connect("drag-begin", self._on_pan_begin)
        pan.connect("drag-update", self._on_pan_update)
        pan.connect("drag-end", lambda *_: self._input_end(MIDDLE))
        pan.connect("cancel", lambda *_: self._input_end(MIDDLE))
        self.add_controller(pan)

        self._gestures = {STYLUS: pen, DRAG: drag, MIDDLE: pan}

        scroll = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.BOTH_AXES)
        scroll.connect("scroll", self._on_scroll)
        self.add_controller(scroll)

        pinch = Gtk.GestureZoom()
        pinch.connect("begin", self._on_pinch_begin)
        pinch.connect("scale-changed", self._on_pinch_changed)
        self.add_controller(pinch)

        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self._on_pointer_motion)
        motion.connect("enter", self._on_pointer_motion)
        motion.connect("leave", lambda *_: self._set_hover(False))
        self.add_controller(motion)

        # Keyboard + input method for the text tool.
        self.set_focusable(True)
        self._im = Gtk.IMMulticontext()
        self._im.set_client_widget(self)
        self._im.connect("commit", self._on_im_commit)
        keys = Gtk.EventControllerKey()
        keys.set_im_context(self._im)
        keys.connect("key-pressed", self._on_key_pressed)
        self.add_controller(keys)
        focus = Gtk.EventControllerFocus()
        focus.connect("enter", lambda *_: self._im.focus_in())
        focus.connect("leave", lambda *_: self._im.focus_out())
        self.add_controller(focus)

        if stylus.DEBUG_INPUT:
            legacy = Gtk.EventControllerLegacy()
            legacy.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
            legacy.connect("event", self._on_debug_event)
            self.add_controller(legacy)

        self.update_cursor()

    # ----- coordinates & view -------------------------------------------------

    def screen_to_world(self, sx, sy):
        p = self.page
        return (sx - p.offset_x) / p.scale, (sy - p.offset_y) / p.scale

    def world_to_screen(self, wx, wy):
        p = self.page
        return wx * p.scale + p.offset_x, wy * p.scale + p.offset_y

    def visible_world_rect(self):
        x0, y0 = self.screen_to_world(0, 0)
        x1, y1 = self.screen_to_world(self.get_width(), self.get_height())
        return x0, y0, x1, y1

    def zoom_at(self, sx, sy, factor):
        p = self.page
        new_scale = min(MAX_SCALE, max(MIN_SCALE, p.scale * factor))
        if new_scale == p.scale:
            return
        wx, wy = self.screen_to_world(sx, sy)
        p.scale = new_scale
        p.offset_x = sx - wx * new_scale
        p.offset_y = sy - wy * new_scale
        self.queue_draw()

    def center_on(self, wx, wy):
        p = self.page
        p.offset_x = self.get_width() / 2.0 - wx * p.scale
        p.offset_y = self.get_height() / 2.0 - wy * p.scale
        self.queue_draw()

    def zoom_center(self, factor):
        self.zoom_at(self.get_width() / 2.0, self.get_height() / 2.0, factor)

    def pan_by(self, dx, dy):
        self.page.offset_x += dx
        self.page.offset_y += dy
        self.queue_draw()

    def reset_view(self):
        p = self.page
        p.scale = 1.0
        items = p.visible_items()
        if items:
            x0 = min(s.min_x for s in items)
            y0 = min(s.min_y for s in items)
            x1 = max(s.max_x for s in items)
            y1 = max(s.max_y for s in items)
            p.offset_x = self.get_width() / 2.0 - (x0 + x1) / 2.0
            p.offset_y = self.get_height() / 2.0 - (y0 + y1) / 2.0
        else:
            p.offset_x = p.offset_y = 0.0
        self.queue_draw()

    def update_cursor(self):
        if self._mode == "pan":
            name = "grabbing"
        elif self.tools.space_held:
            name = "grab"
        elif self._show_eraser_ring() or self.tools.tool == LASER:
            name = "none"  # the eraser outline / laser dot is the cursor
        elif self.tools.tool == TEXT:
            name = "text"
        elif self.tools.tool == SELECT:
            name = "default"
        else:
            name = "crosshair"
        self.set_cursor(Gdk.Cursor.new_from_name(name, None))

    # ----- shared input pipeline ---------------------------------------------

    def _owner_is_stale(self):
        owner = self._owner
        if owner == TIP:
            return time.monotonic() - self._tip_last_event > TIP_STALE_SECONDS
        gesture = self._gestures.get(owner)
        return gesture is not None and not gesture.is_active()

    def _recover_if_stale(self):
        """Finish a gesture whose release never arrived. Returns True if idle."""
        if self._owner is None:
            return True
        if self._owner_is_stale():
            stylus.debug(f"recovering from stale owner={self._owner} mode={self._mode}")
            self._finish()
            return True
        return False

    def _input_begin(self, owner, x, y, pressure, tilt, erase):
        if not self._recover_if_stale():
            return False
        self._owner = owner
        self._press_pos = (x, y)
        self._pointer = self._last_input = (x, y)
        if self.on_press is not None:
            self.on_press()
        if self.tools.space_held or owner == MIDDLE:
            self._start_pan()
        elif self.tools.tool == LASER and not erase:  # changes nothing, so any layer
            self._mode = "laser"
            self._trails.append([])
            self._add_laser_point(x, y)
        elif not self.page.layer.visible:
            self._mode = "noop"  # nothing can be changed on a hidden layer
            if self.on_blocked is not None:
                self.on_blocked()
        elif erase or self.tools.is_eraser:
            self.commit_text()
            self._start_erase(x, y)
        elif self.tools.tool == TEXT:
            self._text_press(x, y)
        elif self.tools.tool == SELECT:
            self._select_press(x, y)
        elif self.tools.tool in (LINE, SHAPE):
            self._start_shape(x, y)
        else:
            self._start_stroke()
            self._add_sample(x, y, pressure, tilt)
            self._watch_hold(x, y)
            self.queue_draw()
        self.update_cursor()
        return True

    def _input_move(self, owner, samples):
        if self._owner != owner or not samples:
            return
        prev_x, prev_y = self._last_input
        samples = stylus.plausible_samples(samples, prev_x, prev_y)
        x, y = samples[-1][0], samples[-1][1]
        self._pointer = self._last_input = (x, y)
        if self._mode == "pan":
            px, py = self._press_pos
            ox, oy = self._pan_origin
            self.page.offset_x = ox + (x - px)
            self.page.offset_y = oy + (y - py)
            self.queue_draw()
        elif self._mode == "draw":
            for sample in samples:
                self._add_sample(*sample)
            self._watch_hold(x, y)
            self.queue_draw()
        elif self._mode == "snapped":
            if isinstance(self._live, Line):  # a snapped line's end still follows the pen
                self._live.set_end(*self.screen_to_world(x, y))
                self.queue_draw()
        elif self._mode == "erase":
            for sx, sy, _p, _t in samples:
                self._erase_at(sx, sy)
        elif self._mode == "shape":
            self._update_shape(x, y)
        elif self._mode == "laser":
            for sample in samples:
                self._add_laser_point(sample[0], sample[1])
        elif self._mode in ("lasso", "move", "resize"):
            self._select_motion(x, y)

    def _input_end(self, owner, final_sample=None):
        if self._owner != owner:
            return
        if final_sample is not None and self._mode == "draw":
            self._add_sample(*final_sample)
        self._finish()

    def _finish(self):
        mode = self._mode
        if self._owner is not None:
            self._tip_armed = False  # re-armed once the pen is lifted
        self._owner = None
        self._mode = None
        self._stop_hold_timer()
        if mode == "snapped":
            # Two undo steps: the first brings back the rough drawing.
            self.page.add_item(self._rough)
            before = list(self.page.items)
            self.page.replace_item(len(before) - 1, [self._live])
            self.page.push(("replace", before, list(self.page.items)))
            self._live = self._rough = None
            self.on_changed()
            self.queue_draw()
        elif mode == "lasso":
            self._finish_lasso()
        elif mode in ("move", "resize"):
            self._finish_transform()
        elif mode == "draw" and self._live is not None:
            if self._live.points:
                self.page.add_item(self._live)
                self.on_changed()
            self._live = None
            self.queue_draw()
        elif mode == "shape" and self._live is not None:
            item, scale = self._live, self.page.scale
            if max(abs(item.x1 - item.x0), abs(item.y1 - item.y0)) * scale >= MIN_SHAPE_PX:
                self.page.add_item(item)
                self.on_changed()
            self._live = None
            self.queue_draw()
        elif mode == "erase" and self._erase_kind == PIXEL_ERASER:
            if self._erase_changed:
                self.page.push(("replace", self._erase_before, list(self.page.items)))
                self.on_changed()
        elif mode == "erase" and self._erased:
            self.page.push(("erase", self._erased))
            self.on_changed()
        self._erased = []
        self._erase_before = None
        self._erase_changed = False
        self._last_erase = None
        self._pan_origin = None
        self.update_cursor()

    def is_busy(self):
        """A stroke, drag or erase is in progress."""
        return self._owner is not None

    def cancel_gesture(self):
        """Commit any in-progress gesture or text (before undo, save, page switch)."""
        if self._owner is not None:
            self._finish()
        self.commit_text()

    # ----- drawing / erasing / panning -----------------------------------------

    def _start_pan(self):
        self._mode = "pan"
        self._pan_origin = (self.page.offset_x, self.page.offset_y)

    def _start_stroke(self):
        self._mode = "draw"
        r, g, b = self.tools.rgb
        self._live = Stroke((r, g, b, HIGHLIGHT_ALPHA if self.tools.tool == HIGHLIGHTER else 1.0))
        self._live_tilt_sum = 0.0
        self._live_tilt_n = 0

    def _start_erase(self, x, y):
        self._mode = "erase"
        self._live = None
        self._erase_kind = self.tools.eraser_for_input()
        self._erased = []
        self._erase_before = list(self.page.items)
        self._erase_changed = False
        self._last_erase = None
        self._erase_at(x, y)

    def _add_sample(self, sx, sy, pressure, tilt):
        """Add one input sample (screen coords) to the live stroke."""
        stroke = self._live
        scale = self.page.scale
        wx, wy = self.screen_to_world(sx, sy)
        if stroke.color[3] == HIGHLIGHT_ALPHA:  # highlighter: even width, no tilt shading
            if not stroke.points or math.hypot(wx - stroke.points[-1][0],
                                               wy - stroke.points[-1][1]) * scale >= MIN_POINT_DIST_PX:
                stroke.add_point(wx, wy, self.tools.base_width * HIGHLIGHT_WIDTH_FACTOR / scale)
            return
        if not self.tools.pressure:
            pressure = DEFAULT_PRESSURE
        width_px = self.tools.base_width * stylus.pressure_to_width_factor(pressure)
        width_px *= 1.0 + TILT_MAX_WIDEN * tilt
        w = width_px / scale
        pts = stroke.points
        if pts:
            lx, ly, lw = pts[-1]
            if math.hypot(wx - lx, wy - ly) * scale < MIN_POINT_DIST_PX:
                return
            w = lw * 0.35 + w * 0.65  # light pressure smoothing
        stroke.add_point(wx, wy, w)
        self._live_tilt_sum += tilt
        self._live_tilt_n += 1
        avg_tilt = self._live_tilt_sum / self._live_tilt_n
        r, g, b, _ = stroke.color
        stroke.color = (r, g, b, 1.0 - (1.0 - TILT_MIN_ALPHA) * avg_tilt)

    def _erase_at(self, sx, sy):
        page = self.page
        wx, wy = self.screen_to_world(sx, sy)
        radius = self.tools.eraser_radius / page.scale
        pixel = self._erase_kind == PIXEL_ERASER
        # Sample along the eraser path so fast swipes don't skip strokes;
        # the pixel eraser samples densely so its cut edges stay smooth.
        spacing = radius * (0.4 if pixel else 1.0)
        samples = [(wx, wy)]
        if self._last_erase is not None:
            lx, ly = self._last_erase
            steps = int(math.hypot(wx - lx, wy - ly) / spacing)
            for i in range(1, steps + 1):
                t = i / (steps + 1)
                samples.append((lx + (wx - lx) * t, ly + (wy - ly) * t))
        self._last_erase = (wx, wy)
        self.queue_draw()  # eraser outline follows the pointer
        if pixel:
            x0 = min(x for x, _ in samples) - radius
            y0 = min(y for _, y in samples) - radius
            x1 = max(x for x, _ in samples) + radius
            y1 = max(y for _, y in samples) + radius
            for index in range(len(page.items) - 1, -1, -1):
                item = page.items[index]
                if not item.intersects(x0, y0, x1, y1):
                    continue
                pieces = erase_item(item, samples, radius)
                if pieces is not None:
                    page.replace_item(index, pieces)
                    self._erase_changed = True
            return
        for item in list(page.items):
            if not isinstance(item, ImageItem) and any(item_hit(item, x, y, radius) for x, y in samples):
                self._erased.append((page.remove_item(item), item))

    # ----- select & move --------------------------------------------------------------

    def _set_selection(self, items):
        had = bool(self.selection)
        self.selection = list(items)
        if had != bool(self.selection) and self.on_selection is not None:
            self.on_selection()
        self.queue_draw()

    def clear_selection(self):
        self._lasso = []
        self._set_selection([])

    def _prune_selection(self):
        """Drop selected items that were erased or undone."""
        present = set(self.page.items)
        if any(item not in present for item in self.selection):
            self._set_selection([item for item in self.selection if item in present])

    def _handle_position(self):
        _x0, _y0, x1, y1 = bounds(self.selection)
        return self.world_to_screen(x1, y1)

    def _is_double_tap(self, x, y):
        now, last = time.monotonic(), self._last_tap
        self._last_tap = (now, x, y)
        settings = Gtk.Settings.get_default()
        limit = settings.get_property("gtk-double-click-time") / 1000.0
        if last is None or now - last[0] > limit or math.hypot(x - last[1], y - last[2]) > DOUBLE_TAP_PX:
            return False
        self._last_tap = None  # a third tap starts over
        return True

    def _select_press(self, x, y):
        self.grab_focus()  # for Delete, Ctrl+A, Ctrl+D, Escape
        double = self._is_double_tap(x, y)
        wx, wy = self.screen_to_world(x, y)
        if self._text is not None:  # editing text opened by a double tap
            if self._inside_text_edit(wx, wy):
                self._mode = "noop"
                return
            self.commit_text()
        self._prune_selection()
        reach = HANDLE_REACH_PX / self.page.scale
        if double:
            hit = topmost_at(self.page.items, wx, wy, reach / 2)
            if isinstance(hit, TextItem):
                self._mode = "noop"
                self.clear_selection()
                self._edit_existing_text(hit)
                return
        if self.selection:
            hx, hy = self._handle_position()
            if math.hypot(x - hx, y - hy) <= HANDLE_REACH_PX:
                self._begin_transform("resize", wx, wy)
                return
            x0, y0, x1, y1 = bounds(self.selection)
            if x0 <= wx <= x1 and y0 <= wy <= y1:
                self._begin_transform("move", wx, wy)
                return
        hit = topmost_at(self.page.items, wx, wy, reach / 2)
        # A PDF page often fills the view, so dragging across an unselected one
        # draws a loop (to circle writing on it); a tap selects the page.
        paper = isinstance(hit, ImageItem) and hit.paper
        if hit is not None and not paper:
            self._set_selection([hit])
            self._begin_transform("move", wx, wy)
            return
        self._tap_page = hit
        self._set_selection([])
        self._mode = "lasso"
        self._lasso = [(wx, wy)]

    def _begin_transform(self, mode, wx, wy):
        self._mode = mode
        self._grab = (wx, wy)
        self._drag_transform = (1.0, (0.0, 0.0), 0.0, 0.0)
        self.queue_draw()

    def _select_motion(self, x, y):
        wx, wy = self.screen_to_world(x, y)
        if self._mode == "lasso":
            self._lasso.append((wx, wy))
        elif self._mode == "move":
            gx, gy = self._grab
            self._drag_transform = (1.0, (0.0, 0.0), wx - gx, wy - gy)
        else:  # resize about the top-left corner, keeping proportions
            x0, y0, x1, y1 = bounds(self.selection)
            w, h = max(x1 - x0, 1e-6), max(y1 - y0, 1e-6)
            gx, gy = self._grab
            start = (gx - x0) * w + (gy - y0) * h
            now = (wx - x0) * w + (wy - y0) * h
            factor = min(50.0, max(0.05, now / start)) if start > 0 else 1.0
            self._drag_transform = (factor, (x0, y0), 0.0, 0.0)
        self.queue_draw()

    def _finish_lasso(self):
        loop, self._lasso = self._lasso, []
        page, self._tap_page = self._tap_page, None
        xs, ys = [x for x, _y in loop], [y for _x, y in loop]
        if max(max(xs) - min(xs), max(ys) - min(ys)) * self.page.scale < TAP_SLOP_PX:
            self._set_selection([page] if page is not None else [])
        else:
            self._set_selection(items_in_lasso(self.page.items, loop))

    def _finish_transform(self):
        factor, origin, dx, dy = self._drag_transform
        self._drag_transform = None
        scale = self.page.scale
        x0, y0, x1, y1 = bounds(self.selection)
        moved = math.hypot(dx, dy) * scale
        grown = abs(factor - 1.0) * max(x1 - x0, y1 - y0) * scale
        if max(moved, grown) >= TAP_SLOP_PX:
            replacements = {item: transform_item(item, factor, origin, dx, dy) for item in self.selection}
            self._replace_items([replacements.get(item, item) for item in self.page.items],
                                list(replacements.values()))
        else:
            # A tap inside a selection picks just the item under it.
            hit = topmost_at(self.page.items, *self._grab, HANDLE_REACH_PX / 2 / scale)
            if hit is not None:
                self._set_selection([hit])
        self.queue_draw()

    def _replace_items(self, new_items, new_selection):
        """One undoable change to the selected layer."""
        before = list(self.page.items)
        self.page.items = new_items
        self.page.push(("replace", before, list(new_items)))
        self._set_selection(new_selection)
        self.on_changed()

    def delete_selection(self):
        self.cancel_gesture()
        self._prune_selection()
        if self.selection and self.page.layer.visible:
            gone = set(self.selection)
            self._replace_items([item for item in self.page.items if item not in gone], [])

    def duplicate_selection(self):
        self.cancel_gesture()
        self._prune_selection()
        if self.selection and self.page.layer.visible:
            offset = 24.0 / self.page.scale
            copies = [transform_item(item, dx=offset, dy=offset) for item in self.selection]
            self._replace_items(self.page.items + copies, copies)

    def copy_selection(self):
        """Detached copies of the selected items, in drawing order."""
        self.cancel_gesture()
        self._prune_selection()
        chosen = set(self.selection)
        return [transform_item(item) for item in self.page.items if item in chosen]

    def hover_point(self):
        """World position of the pointer if it is over the canvas, else None."""
        return self.screen_to_world(*self._pointer) if self._hover else None

    def view_size(self):
        """Widget size, with a sensible guess before the first layout."""
        return self.get_width() or 1280, self.get_height() or 720

    def add_pages(self, layer, pages):
        """Put PDF pages on `layer` as one undo step, beneath its other items
        so writing already there stays visible."""
        self.cancel_gesture()
        self.clear_selection()
        if layer in self.page.layers:
            self.page.set_active(layer)
        items = list(self.page.items)
        papers = [i for i, item in enumerate(items) if isinstance(item, ImageItem) and item.paper]
        at = papers[-1] + 1 if papers else 0
        items[at:at] = pages
        self._replace_items(items, pages if len(pages) == 1 else [])

    def paste_items(self, items, at=None):
        """Paste copies at `at`, else under the pointer or mid-view, and select them."""
        self.cancel_gesture()
        if not items:
            return
        if not self.page.layer.visible:
            if self.on_blocked is not None:
                self.on_blocked()
            return
        width, height = self.view_size()
        tx, ty = at or self.hover_point() or self.screen_to_world(width / 2.0, height / 2.0)
        x0, y0, x1, y1 = bounds(items)
        dx, dy = tx - (x0 + x1) / 2.0, ty - (y0 + y1) / 2.0
        # Never land exactly on an identical spot, which would look like nothing happened.
        step = PASTE_OFFSET_PX / self.page.scale
        taken = [(i.min_x, i.min_y) for i in self.page.items]
        while any(abs(x - (x0 + dx)) < step / 4 and abs(y - (y0 + dy)) < step / 4 for x, y in taken):
            dx, dy = dx + step, dy + step
        copies = [transform_item(item, dx=dx, dy=dy) for item in items]
        self._replace_items(self.page.items + copies, copies)

    def paste_image(self, source, pixel_width, pixel_height, at=None):
        """Place a picture at its natural size, shrunk to fit the view."""
        view_width, view_height = self.view_size()
        fit = min(1.0, 0.8 * view_width / pixel_width, 0.8 * view_height / pixel_height)
        width = pixel_width * fit / self.page.scale
        height = pixel_height * fit / self.page.scale
        self.paste_items([ImageItem(source, 0.0, 0.0, width, height, pixel_width, pixel_height)], at)

    def select_all(self):
        if self.page.layer.visible:
            self._set_selection(self.page.items)

    def _selection_key(self, keyval, state):
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        if ctrl and keyval in (Gdk.KEY_a, Gdk.KEY_A):
            self.select_all()
        elif ctrl and keyval in (Gdk.KEY_d, Gdk.KEY_D):
            self.duplicate_selection()
        elif keyval in (Gdk.KEY_Delete, Gdk.KEY_KP_Delete, Gdk.KEY_BackSpace):
            self.delete_selection()
        elif keyval == Gdk.KEY_Escape:
            self.clear_selection()
        else:
            return False
        return True

    def _draw_selection(self, cr):
        """Loop being drawn, or the box and resize handle, in screen space."""
        cr.save()
        cr.set_source_rgba(0.21, 0.52, 0.89, 0.95)
        cr.set_line_width(1.5)
        if self._lasso:
            cr.set_dash([5.0, 4.0])
            cr.move_to(*self.world_to_screen(*self._lasso[0]))
            for point in self._lasso[1:]:
                cr.line_to(*self.world_to_screen(*point))
            cr.stroke()
        if self.selection:
            x0, y0, x1, y1 = bounds(self.selection)
            if self._drag_transform is not None:
                factor, (ox, oy), dx, dy = self._drag_transform
                x0, x1 = (ox + (v - ox) * factor + dx for v in (x0, x1))
                y0, y1 = (oy + (v - oy) * factor + dy for v in (y0, y1))
            sx0, sy0 = self.world_to_screen(x0, y0)
            sx1, sy1 = self.world_to_screen(x1, y1)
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

    # ----- lines & shapes -----------------------------------------------------------

    def _start_shape(self, x, y):
        self._mode = "shape"
        wx, wy = self.screen_to_world(x, y)
        scale = self.page.scale
        width = self.tools.base_width / scale
        if self.tools.tool == LINE:
            arrow_start, arrow_end = ARROWS[self.tools.arrow]
            head = (10.0 + 2.4 * self.tools.base_width) / scale
            self._live = Line(self.tools.rgba, wx, wy, wx, wy, width, arrow_start, arrow_end,
                              self.tools.dashed, head)
        else:
            self._live = Shape(self.tools.shape_kind, self.tools.rgba, wx, wy, wx, wy, width, self.tools.fill)

    def _update_shape(self, x, y):
        item = self._live
        wx, wy = self.screen_to_world(x, y)
        dx, dy = wx - item.x0, wy - item.y0
        if self.tools.shift_held:
            if isinstance(item, Line):  # snap to 15° steps
                step = math.pi / 12.0
                angle = round(math.atan2(dy, dx) / step) * step
                length = math.hypot(dx, dy)
                dx, dy = math.cos(angle) * length, math.sin(angle) * length
            else:  # square / circle / equal-sided box
                side = max(abs(dx), abs(dy))
                dx, dy = math.copysign(side, dx), math.copysign(side, dy)
        item.set_end(item.x0 + dx, item.y0 + dy)
        self.queue_draw()

    # ----- text ------------------------------------------------------------------------

    def is_editing_text(self):
        return self._text is not None

    def _text_press(self, x, y):
        self._mode = "noop"  # the rest of this press is ignored
        page = self.page
        wx, wy = self.screen_to_world(x, y)
        pad = 4.0 / page.scale
        editing = self._text
        if editing is not None:
            if self._inside_text_edit(wx, wy):
                return  # tapping inside the text being edited keeps editing
            self.commit_text()
        hit = next(
            (item for item in reversed(page.items)
             if isinstance(item, TextItem)
             and item.min_x - pad <= wx <= item.max_x + pad and item.min_y - pad <= wy <= item.max_y + pad),
            None,
        )
        if hit is not None:
            self._edit_existing_text(hit)
            return
        elif editing is not None:
            return  # a tap outside the text just finishes it
        else:
            size = self.tools.text_px / page.scale
            self._text = _TextEdit(wx, wy - size * 0.65, size, self.tools.rgba)
        self.grab_focus()
        self.queue_draw()

    def _inside_text_edit(self, wx, wy):
        edit, pad = self._text, 4.0 / self.page.scale
        width, height = measure_text(edit.text, edit.size)
        return edit.x - pad <= wx <= edit.x + width + pad and edit.y - pad <= wy <= edit.y + height + pad

    def _edit_existing_text(self, item):
        """Lift a TextItem off the page and edit it in place."""
        before = list(self.page.items)
        index = self.page.remove_item(item)
        self._text = _TextEdit(item.x, item.y, item.size, item.color, item.text, item, index, before)
        self.grab_focus()
        self.queue_draw()

    def commit_text(self):
        """Finish text editing: add, update or (if emptied) remove the text."""
        edit = self._text
        if edit is None:
            return
        self._text = None
        page = self.page
        text = edit.text if edit.text.strip() else ""
        new = None
        if text:
            width, height = measure_text(text, edit.size)
            new = TextItem(edit.color, edit.x, edit.y, text, edit.size, width, height)
        original = edit.original
        if original is None:
            if new is not None:
                page.add_item(new)
                self.on_changed()
        elif new is not None and (new.text, new.size, new.color) == (original.text, original.size, original.color):
            page.insert_item(edit.index, original)  # unchanged: no undo step
        else:
            if new is not None:
                page.insert_item(edit.index, new)
            page.push(("replace", edit.before, list(page.items)))
            self.on_changed()
        self.queue_draw()

    def overrides_for_save(self):
        """Keep existing text in the file while it is lifted out for editing."""
        if self._text is None or self._text.original is None:
            return {}
        items = list(self.page.items)
        items.insert(self._text.index, self._text.original)
        return {self.page.layer: items}

    def apply_tool_options(self, option):
        """Apply a changed color or text size to the text being edited."""
        if self._text is None:
            return
        if option == "color_key":
            self._text.color = self.tools.rgba
        elif option == "text_size":
            self._text.size = self.tools.text_px / self.page.scale
        self.queue_draw()

    def _on_im_commit(self, _im, string):
        if self._text is not None:
            self._text.text += string
            self.queue_draw()

    def _on_key_pressed(self, _controller, keyval, _keycode, state):
        if self._text is None:
            return self.tools.tool == SELECT and self._selection_key(keyval, state)
        if state & Gdk.ModifierType.CONTROL_MASK and keyval in (Gdk.KEY_v, Gdk.KEY_V):
            self.get_clipboard().read_text_async(None, self._on_text_pasted)
            return True
        if keyval == Gdk.KEY_Escape:
            self.commit_text()
            return True
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            if state & Gdk.ModifierType.CONTROL_MASK:
                self.commit_text()
            else:
                self._text.text += "\n"
                self.queue_draw()
            return True
        if keyval == Gdk.KEY_BackSpace:
            self._text.text = self._text.text[:-1]
            self.queue_draw()
            return True
        return False

    def _on_text_pasted(self, clipboard, result):
        try:
            text = clipboard.read_text_finish(result)
        except GLib.Error:
            return  # clipboard holds no text
        if text and self._text is not None:
            self._text.text += text.replace("\r\n", "\n")
            self.queue_draw()

    def _draw_text_editor(self, cr):
        edit = self._text
        scale = self.page.scale
        preview = TextItem(edit.color, edit.x, edit.y, edit.text, edit.size)
        layout = text_layout(cr, preview)
        if edit.text:
            draw_item(cr, preview)
        pad = 4.0 / scale
        cr.rectangle(edit.x - pad, edit.y - pad, preview.width + 2 * pad, preview.height + 2 * pad)
        cr.set_source_rgba(0.21, 0.52, 0.89, 0.9)
        cr.set_line_width(1.2 / scale)
        cr.set_dash([4.0 / scale, 3.0 / scale])
        cr.stroke()
        cr.set_dash([])
        strong, _weak = layout.get_cursor_pos(len(edit.text.encode("utf-8")))
        cx = edit.x + strong.x / Pango.SCALE
        cy = edit.y + strong.y / Pango.SCALE
        cr.move_to(cx, cy)
        cr.line_to(cx, cy + strong.height / Pango.SCALE)
        r, g, b, _a = edit.color
        cr.set_source_rgb(r, g, b)
        cr.set_line_width(max(1.5 / scale, edit.size * 0.06))
        cr.stroke()

    # ----- shape snapping ---------------------------------------------------------

    def _watch_hold(self, x, y):
        """Note whether the pen is resting; a timer snaps once it has long enough."""
        if not self.tools.snap:
            return
        if self._hold is None or math.hypot(x - self._hold[0], y - self._hold[1]) > SNAP_HOLD_SLOP_PX:
            self._hold = (x, y, time.monotonic())
        if self._hold_timer is None:
            self._hold_timer = GLib.timeout_add(60, self._check_hold)

    def _stop_hold_timer(self):
        if self._hold_timer is not None:
            GLib.source_remove(self._hold_timer)
            self._hold_timer = None
        self._hold = None

    def _check_hold(self):
        if self._mode != "draw" or self._hold is None:
            self._hold_timer = None
            return GLib.SOURCE_REMOVE
        if time.monotonic() - self._hold[2] < SNAP_HOLD_SECONDS:
            return GLib.SOURCE_CONTINUE
        self._hold_timer = None
        self.snap_live_stroke()
        return GLib.SOURCE_REMOVE

    def snap_live_stroke(self):
        """Swap the stroke being drawn for a clean shape, if it looks like one."""
        stroke = self._live
        if self._mode != "draw" or stroke is None:
            return False
        found = recognize([self.world_to_screen(x, y) for x, y, _w in stroke.points])
        highlight = stroke.color[3] == HIGHLIGHT_ALPHA
        if found is None or (highlight and found[0] != "line"):
            return False
        kind, data = found
        width = sum(w for _x, _y, w in stroke.points) / len(stroke.points)
        if kind == "line":
            start, end = (self.screen_to_world(*p) for p in data)
            if highlight:  # stays a stroke so it keeps blending like a highlighter
                snapped = self._straight_stroke(stroke.color, [start, end], width)
            else:
                snapped = Line(stroke.color, *start, *end, width)
        elif kind == "polygon":
            corners = [self.screen_to_world(*p) for p in data]
            snapped = self._straight_stroke(stroke.color, corners + corners[:1], width)
        else:
            x0, y0 = self.screen_to_world(data[0], data[1])
            x1, y1 = self.screen_to_world(data[2], data[3])
            snapped = Shape(kind, stroke.color, x0, y0, x1, y1, width)
        self._rough, self._live = stroke, snapped
        self._mode = "snapped"
        self.queue_draw()
        return True

    def _straight_stroke(self, color, vertices, width):
        """Straight edges as a stroke, densely sampled so corners stay sharp."""
        step = 2.0 / self.page.scale
        stroke = Stroke(color)
        for (ax, ay), (bx, by) in zip(vertices, vertices[1:]):
            n = max(1, int(math.hypot(bx - ax, by - ay) / step))
            for i in range(n):
                stroke.add_point(ax + (bx - ax) * i / n, ay + (by - ay) * i / n, width)
        stroke.add_point(*vertices[-1], width)
        return stroke

    # ----- laser pointer ----------------------------------------------------------

    def _add_laser_point(self, sx, sy):
        wx, wy = self.screen_to_world(sx, sy)
        self._trails[-1].append((wx, wy, time.monotonic()))
        if self._laser_timer is None:
            self._laser_timer = GLib.timeout_add(16, self._fade_laser)
        self.queue_draw()

    def _fade_laser(self):
        oldest = time.monotonic() - LASER_FADE_SECONDS
        keep_last = self._mode == "laser"  # the trail being drawn may be briefly empty
        trails = [[p for p in trail if p[2] > oldest] for trail in self._trails]
        self._trails = [t for i, t in enumerate(trails) if t or (keep_last and i == len(trails) - 1)]
        self.queue_draw()
        if any(self._trails):
            return GLib.SOURCE_CONTINUE
        self._laser_timer = None
        return GLib.SOURCE_REMOVE

    def clear_laser(self):
        self._trails = [[]] if self._mode == "laser" else []
        self.queue_draw()

    def _draw_laser(self, cr):
        now = time.monotonic()
        cr.save()
        cr.set_line_cap(cairo.LineCap.ROUND)
        for trail in self._trails:
            for (ax, ay, _at), (bx, by, bt) in zip(trail, trail[1:]):
                life = max(0.0, 1.0 - (now - bt) / LASER_FADE_SECONDS)
                start, end = self.world_to_screen(ax, ay), self.world_to_screen(bx, by)
                for width, alpha in ((11.0, 0.22), (4.0, 0.95)):  # glow, then core
                    cr.set_source_rgba(1.0, 0.1, 0.1, alpha * life)
                    cr.set_line_width(width * (0.4 + 0.6 * life))
                    cr.move_to(*start)
                    cr.line_to(*end)
                    cr.stroke()
        if self.tools.tool == LASER and (self._hover or self._mode == "laser"):
            x, y = self._pointer
            for radius, alpha in ((10.0, 0.25), (4.5, 1.0)):
                cr.arc(x, y, radius, 0, 2 * math.pi)
                cr.set_source_rgba(1.0, 0.1, 0.1, alpha)
                cr.fill()
        cr.restore()

    # ----- eraser outline ----------------------------------------------------------

    def _show_eraser_ring(self):
        if self._mode == "pan" or self.tools.space_held:
            return False
        return self._mode == "erase" or (self._hover and (self.tools.is_eraser or self._hover_eraser_tip))

    def _draw_eraser_ring(self, cr):
        x, y = self._pointer
        cr.save()
        cr.identity_matrix()
        cr.new_path()
        cr.arc(x, y, self.tools.eraser_radius, 0, 2 * math.pi)
        cr.set_line_width(3.0)
        cr.set_source_rgba(1, 1, 1, 0.8)
        cr.stroke_preserve()
        cr.set_line_width(1.2)
        cr.set_source_rgba(0.1, 0.1, 0.12, 0.75)
        cr.stroke()
        cr.restore()

    def _set_hover(self, hover, x=None, y=None, eraser_tip=None):
        changed = hover != self._hover
        self._hover = hover
        if not hover:
            # A pen arriving with pressure already applied (e.g. dragging the
            # thickness slider onto the canvas) must lift before it draws.
            self._tip_armed = False
        if x is not None:
            self._pointer = (x, y)
        if eraser_tip is not None and eraser_tip != self._hover_eraser_tip:
            self._hover_eraser_tip = eraser_tip
            changed = True
        if changed:
            self.update_cursor()
        if changed or self._show_eraser_ring() or self.tools.tool == LASER:
            self.queue_draw()

    # ----- Gtk.GestureStylus -------------------------------------------------------

    def _on_stylus_down(self, gesture, x, y):
        eraser = stylus.is_eraser(gesture.get_device_tool())
        pressure, tilt = stylus.gesture_axes(gesture)
        stylus.debug(f"stylus down ({x:.0f},{y:.0f}) p={pressure:.2f} tilt={tilt:.2f} eraser={eraser} owner={self._owner}")
        if self._owner in (DRAG, TIP) and not self._owner_is_stale():
            # A fallback path saw this press first: hand it to the stylus.
            self._owner = STYLUS
            if eraser and self._mode == "draw":
                self._start_erase(x, y)
                self.update_cursor()
        elif not self._input_begin(STYLUS, x, y, pressure, tilt, eraser):
            return
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)

    def _on_stylus_motion(self, gesture, x, y):
        if self._owner != STYLUS:
            return  # hovering, or another controller owns the gesture
        pressure, tilt = stylus.gesture_axes(gesture)
        samples = stylus.gesture_backlog(gesture)
        samples.append((x, y, pressure, tilt))
        self._input_move(STYLUS, samples)

    def _on_stylus_proximity(self, gesture, x, y):
        """Hover motion / proximity in-out. Drives the pressure-tip fallback."""
        ok, pressure = stylus.gesture_pressure(gesture)
        if self._owner is None:
            self._set_hover(True, x, y, eraser_tip=stylus.is_eraser(gesture.get_device_tool()))
        if stylus.DEBUG_INPUT and self._hover_logged % 40 == 0:
            tool = gesture.get_device_tool()
            stylus.debug(
                f"stylus hover ({x:.0f},{y:.0f}) tool={tool.get_tool_type().value_nick if tool else None} "
                f"pressure={'%.3f' % pressure if ok else 'n/a'} owner={self._owner}"
            )
        self._hover_logged += 1
        lifted = not ok or pressure <= TIP_OFF_PRESSURE
        if self._owner == TIP and self._owner_is_stale():
            # The lift-off of the previous stroke was never seen.
            stylus.debug("pressure-tip stroke went stale; finishing it")
            self._finish()
        if self._owner == TIP:
            self._tip_last_event = time.monotonic()
            if lifted:
                stylus.debug(f"pressure-tip up ({x:.0f},{y:.0f})")
                self._input_end(TIP)
            else:
                _p, tilt = stylus.gesture_axes(gesture)
                samples = stylus.gesture_backlog(gesture)
                samples.append((x, y, pressure, tilt))
                self._input_move(TIP, samples)
            return
        if lifted:
            if not self._tip_armed:
                stylus.debug("pressure-tip re-armed")
            self._tip_armed = True
            return
        if self._tip_armed and pressure >= TIP_ON_PRESSURE and self._recover_if_stale():
            stylus.debug(f"pressure-tip down ({x:.0f},{y:.0f}) p={pressure:.3f}")
            self._tip_last_event = time.monotonic()
            _p, tilt = stylus.gesture_axes(gesture)
            self._input_begin(TIP, x, y, pressure, tilt, stylus.is_eraser(gesture.get_device_tool()))

    def _on_stylus_up(self, gesture, x, y):
        stylus.debug(f"stylus up ({x:.0f},{y:.0f}) owner={self._owner}")
        pressure, tilt = stylus.gesture_axes(gesture)
        self._input_end(STYLUS, (x, y, pressure, tilt))

    # ----- Gtk.GestureDrag (mouse, and pen fallback) --------------------------------

    def _on_drag_begin(self, gesture, x, y):
        event = gesture.get_current_event()
        pressure, tilt, eraser = stylus.event_axes(event)
        stylus.debug(f"drag begin ({x:.0f},{y:.0f}) {stylus.describe_event(event)} owner={self._owner}")
        self._drag_origin = (x, y)
        if not self._input_begin(DRAG, x, y, pressure, tilt, eraser):
            gesture.set_state(Gtk.EventSequenceState.DENIED)

    def _on_drag_update(self, gesture, dx, dy):
        if self._owner != DRAG:
            return
        ox, oy = self._drag_origin
        x, y = ox + dx, oy + dy
        event = gesture.get_current_event()
        pressure, tilt, _eraser = stylus.event_axes(event)
        samples = stylus.event_history(event, x, y)
        samples.append((x, y, pressure, tilt))
        self._input_move(DRAG, samples)

    # ----- middle/right-button pan ----------------------------------------------------

    def _on_pan_begin(self, gesture, x, y):
        button = gesture.get_current_button()
        stylus.debug(f"pan begin button={button} owner={self._owner}")
        if button not in PAN_BUTTONS:
            gesture.set_state(Gtk.EventSequenceState.DENIED)
            return
        self._drag_origin = (x, y)
        if self._input_begin(MIDDLE, x, y, 0.0, 0.0, False):
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        else:
            gesture.set_state(Gtk.EventSequenceState.DENIED)

    def _on_pan_update(self, gesture, dx, dy):
        if self._owner != MIDDLE:
            return
        ox, oy = self._drag_origin
        self._input_move(MIDDLE, [(ox + dx, oy + dy, 0.0, 0.0)])

    # ----- scroll / pinch / pointer --------------------------------------------

    def _on_pointer_motion(self, _controller, x, y):
        self._set_hover(True, x, y)

    def _on_scroll(self, controller, dx, dy):
        state = controller.get_current_event_state()
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(state & Gdk.ModifierType.SHIFT_MASK)
        smooth = controller.get_unit() == Gdk.ScrollUnit.SURFACE
        if smooth and not ctrl:
            self.pan_by(-dx, -dy)  # two-finger touchpad scroll pans
        elif shift and not ctrl:
            self.pan_by(-(dy or dx) * 40.0, 0.0)
        else:
            amount = dy if dy else dx
            per_unit = 0.008 if smooth else 0.18
            px, py = self._pointer
            self.zoom_at(px, py, math.exp(-amount * per_unit))
        return True

    def _on_pinch_begin(self, _gesture, _sequence):
        self._zoom_start_scale = self.page.scale

    def _on_pinch_changed(self, gesture, scale_delta):
        ok, cx, cy = gesture.get_bounding_box_center()
        if not ok:
            cx, cy = self.get_width() / 2.0, self.get_height() / 2.0
        self.zoom_at(cx, cy, self._zoom_start_scale * scale_delta / self.page.scale)

    def _on_debug_event(self, controller, _event):
        # PyGObject passes None for the GdkEvent signal argument; ask the
        # controller for the event instead.
        self._debug_n += 1
        event = controller.get_current_event()
        if event is None:
            if self._debug_n % 40 == 1:
                stylus.debug("event (unavailable from PyGObject)")
            return False
        if event.get_event_type() in (
            Gdk.EventType.BUTTON_PRESS,
            Gdk.EventType.BUTTON_RELEASE,
            Gdk.EventType.PROXIMITY_IN,
            Gdk.EventType.PROXIMITY_OUT,
            Gdk.EventType.TOUCH_BEGIN,
        ) or (event.get_event_type() == Gdk.EventType.MOTION_NOTIFY and self._owner is not None):
            stylus.debug("event", stylus.describe_event(event))
        elif event.get_event_type() == Gdk.EventType.MOTION_NOTIFY and self._debug_n % 40 == 1:
            stylus.debug("event", stylus.describe_event(event))
        return False

    # ----- rendering -----------------------------------------------------------------

    def _draw(self, _area, cr, width, height):
        page = self.page
        self._prune_selection_quietly()
        lifted = self._drag_transform is not None  # selection drawn live instead
        key = (page.version, page.active, page.offset_x, page.offset_y, page.scale, width, height, lifted)
        if self._cache is None or self._cache_key != key:
            # Committed items are cached so drawing a live stroke only repaints
            # that stroke between two bitmaps, in its layer's place.
            target = cr.get_target()
            self._cache = target.create_similar(cairo.Content.COLOR, width, height)
            below = cairo.Context(self._cache)
            below.set_source_rgb(*BACKGROUND)
            below.paint()
            draw_dot_grid(below, width, height, page.offset_x, page.offset_y, page.scale)
            self._render_layers(below, page.layers[:page.active + 1], set(self.selection) if lifted else ())
            above = page.layers[page.active + 1:]
            self._cache_above = None
            if any(layer.visible and layer.items for layer in above):
                self._cache_above = target.create_similar(cairo.Content.COLOR_ALPHA, width, height)
                self._render_layers(cairo.Context(self._cache_above), above)
            self._cache_key = key
            if self.on_view is not None:
                # Not during the draw itself: widgets may not change mid-frame.
                GLib.idle_add(lambda: self.on_view() or GLib.SOURCE_REMOVE)
        cr.set_source_surface(self._cache, 0, 0)
        cr.paint()
        live = self._live
        if lifted:
            factor, (ox, oy), dx, dy = self._drag_transform
            cr.save()
            self._apply_view(cr)
            cr.translate(ox + dx, oy + dy)
            cr.scale(factor, factor)
            cr.translate(-ox, -oy)
            for item in self.selection:
                draw_item(cr, item, page.scale)
            cr.restore()
        if (live is not None and not (isinstance(live, Stroke) and not live.points)) or self._text is not None:
            cr.save()
            self._apply_view(cr)
            if live is not None:
                draw_item(cr, live, page.scale)
            if self._text is not None:
                self._draw_text_editor(cr)
            cr.restore()
        if self._cache_above is not None:
            cr.set_source_surface(self._cache_above, 0, 0)
            cr.paint()
        if self.selection or self._lasso:
            self._draw_selection(cr)
        if self._show_eraser_ring():
            self._draw_eraser_ring(cr)
        if self._trails or self.tools.tool == LASER:
            self._draw_laser(cr)

    def _prune_selection_quietly(self):
        """Like _prune_selection but safe during a draw (no widget changes)."""
        if self.selection and any(item not in self.page.items for item in self.selection):
            GLib.idle_add(lambda: self._prune_selection() or GLib.SOURCE_REMOVE)

    def _apply_view(self, cr):
        cr.translate(self.page.offset_x, self.page.offset_y)
        cr.scale(self.page.scale, self.page.scale)
        cr.set_line_cap(cairo.LineCap.ROUND)
        cr.set_line_join(cairo.LineJoin.ROUND)

    def _render_layers(self, cr, layers, skip=()):
        x0, y0, x1, y1 = self.visible_world_rect()
        self._apply_view(cr)
        for layer in layers:
            if not layer.visible:
                continue
            for item in layer.items:
                if item.intersects(x0, y0, x1, y1) and item not in skip:  # viewport culling
                    draw_item(cr, item, self.page.scale)
