"""InfiniteCanvas: a pannable, zoomable Gtk.DrawingArea bound to one Page."""

import math
import time

import cairo
from gi.repository import Gdk, Gtk

from slate import stylus
from slate.constants import (
    BACKGROUND,
    ERASER_RADIUS_PX,
    MAX_SCALE,
    MIN_POINT_DIST_PX,
    MIN_SCALE,
    TILT_MAX_WIDEN,
    TILT_MIN_ALPHA,
    TIP_OFF_PRESSURE,
    TIP_ON_PRESSURE,
)
from slate.model import Stroke, erase_from_stroke, stroke_hit
from slate.render import draw_dot_grid, draw_stroke
from slate.tools import PIXEL_ERASER

# Input sources that can own a gesture.
STYLUS, DRAG, MIDDLE, TIP = "stylus", "drag", "middle", "pressure-tip"

TIP_STALE_SECONDS = 0.3  # a pressure-tip stroke with no events for this long is over
PAN_BUTTONS = (Gdk.BUTTON_MIDDLE, Gdk.BUTTON_SECONDARY)  # incl. pen barrel buttons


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

    def __init__(self, page, tools, on_changed):
        super().__init__()
        self.page = page
        self.tools = tools
        self.on_changed = on_changed  # called after any stroke/history change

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
        self._cache = None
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

    def zoom_center(self, factor):
        self.zoom_at(self.get_width() / 2.0, self.get_height() / 2.0, factor)

    def pan_by(self, dx, dy):
        self.page.offset_x += dx
        self.page.offset_y += dy
        self.queue_draw()

    def reset_view(self):
        p = self.page
        p.scale = 1.0
        if p.strokes:
            x0 = min(s.min_x for s in p.strokes)
            y0 = min(s.min_y for s in p.strokes)
            x1 = max(s.max_x for s in p.strokes)
            y1 = max(s.max_y for s in p.strokes)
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
        elif self._show_eraser_ring():
            name = "none"  # the eraser outline is the cursor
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
        if self.tools.space_held or owner == MIDDLE:
            self._start_pan()
        elif erase or self.tools.is_eraser:
            self._start_erase(x, y)
        else:
            self._start_stroke()
            self._add_sample(x, y, pressure, tilt)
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
            self.queue_draw()
        elif self._mode == "erase":
            for sx, sy, _p, _t in samples:
                self._erase_at(sx, sy)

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
        if mode == "draw" and self._live is not None:
            if self._live.points:
                self.page.add_stroke(self._live)
                self.on_changed()
            self._live = None
            self.queue_draw()
        elif mode == "erase" and self._erase_kind == PIXEL_ERASER:
            if self._erase_changed:
                self.page.push(("replace", self._erase_before, list(self.page.strokes)))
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

    def cancel_gesture(self):
        """Commit any in-progress gesture (before undo, save, page switch)."""
        if self._owner is not None:
            self._finish()

    # ----- drawing / erasing / panning -----------------------------------------

    def _start_pan(self):
        self._mode = "pan"
        self._pan_origin = (self.page.offset_x, self.page.offset_y)

    def _start_stroke(self):
        self._mode = "draw"
        r, g, b = self.tools.rgb
        self._live = Stroke((r, g, b, 1.0))
        self._live_tilt_sum = 0.0
        self._live_tilt_n = 0

    def _start_erase(self, x, y):
        self._mode = "erase"
        self._live = None
        self._erase_kind = self.tools.eraser_for_input()
        self._erased = []
        self._erase_before = list(self.page.strokes)
        self._erase_changed = False
        self._last_erase = None
        self._erase_at(x, y)

    def _add_sample(self, sx, sy, pressure, tilt):
        """Add one input sample (screen coords) to the live stroke."""
        stroke = self._live
        scale = self.page.scale
        wx, wy = self.screen_to_world(sx, sy)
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
        radius = ERASER_RADIUS_PX / page.scale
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
            for index in range(len(page.strokes) - 1, -1, -1):
                stroke = page.strokes[index]
                if not stroke.intersects(x0, y0, x1, y1):
                    continue
                pieces = erase_from_stroke(stroke, samples, radius)
                if pieces is not None:
                    page.replace_stroke(index, pieces)
                    self._erase_changed = True
            return
        for stroke in list(page.strokes):
            if any(stroke_hit(stroke, x, y, radius) for x, y in samples):
                self._erased.append((page.remove_stroke(stroke), stroke))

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
        cr.arc(x, y, ERASER_RADIUS_PX, 0, 2 * math.pi)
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
        if changed or self._show_eraser_ring():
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
        key = (page.version, page.offset_x, page.offset_y, page.scale, width, height)
        if self._cache is None or self._cache_key != key:
            # Committed strokes are cached so drawing a live stroke only
            # repaints one stroke on top of a bitmap.
            self._cache = cr.get_target().create_similar(cairo.Content.COLOR, width, height)
            self._render_committed(cairo.Context(self._cache), width, height)
            self._cache_key = key
        cr.set_source_surface(self._cache, 0, 0)
        cr.paint()
        if self._show_eraser_ring():
            self._draw_eraser_ring(cr)
        if self._live is not None and self._live.points:
            cr.translate(page.offset_x, page.offset_y)
            cr.scale(page.scale, page.scale)
            cr.set_line_cap(cairo.LineCap.ROUND)
            cr.set_line_join(cairo.LineJoin.ROUND)
            draw_stroke(cr, self._live, page.scale)

    def _render_committed(self, cr, width, height):
        page = self.page
        cr.set_source_rgb(*BACKGROUND)
        cr.paint()
        draw_dot_grid(cr, width, height, page.offset_x, page.offset_y, page.scale)
        x0, y0, x1, y1 = self.visible_world_rect()
        cr.translate(page.offset_x, page.offset_y)
        cr.scale(page.scale, page.scale)
        cr.set_line_cap(cairo.LineCap.ROUND)
        cr.set_line_join(cairo.LineJoin.ROUND)
        for stroke in page.strokes:
            if stroke.intersects(x0, y0, x1, y1):  # viewport culling
                draw_stroke(cr, stroke, page.scale)
