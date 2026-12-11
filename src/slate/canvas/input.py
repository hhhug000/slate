"""Turning pen, mouse, touchpad and keyboard events into canvas gestures.

Pen and mouse share one pipeline: begin(), move(), end(). Whichever source
sees a press first *owns* it until release.

* STYLUS (Gtk.GestureStylus) is a tablet pen reported properly: pressure,
  tilt, coalesced "backlog" points and the eraser end.
* DRAG (Gtk.GestureDrag, primary button) is the mouse, and also a pen if the
  stylus gesture doesn't pick up the press. If the stylus fires afterwards
  for the same press, ownership moves to it.
* MIDDLE (middle or right button, including pen side buttons) pans.
* TIP is the "pressure-tip" fallback. Some setups (the official XP-Pen
  driver on KDE Wayland) never deliver a pen-tip press to GTK: the pen only
  hovers. Hover events still carry pressure, so a stroke starts when pressure
  rises above TIP_ON_PRESSURE and ends below TIP_OFF_PRESSURE. It re-arms only
  after the pen has been lifted.

If the owner's release never arrives (a pen leaving range mid-drag), the
next press finishes the old gesture instead of being ignored.
"""

import math
import time

from gi.repository import Gdk, Gtk

from slate.constants import TIP_OFF_PRESSURE, TIP_ON_PRESSURE
from slate.pen import stylus
from slate.tools import SELECT

STYLUS, DRAG, MIDDLE, TIP = "stylus", "drag", "middle", "pressure-tip"

TIP_STALE_SECONDS = 0.3  # a pressure-tip stroke with no events this long is over
PAN_BUTTONS = (Gdk.BUTTON_MIDDLE, Gdk.BUTTON_SECONDARY)


class InputRouter:
    def __init__(self, canvas):
        self.canvas = canvas
        self.owner = None  # STYLUS, DRAG, MIDDLE or TIP while pressed
        self._last = (0.0, 0.0)  # last position passed to the gesture
        self._drag_start = (0.0, 0.0)
        self._tip_armed = True
        self._tip_last_event = 0.0
        self._pinch_scale = 1.0
        self._debug_count = 0
        self._attach_controllers()

    def _attach_controllers(self):
        add = self.canvas.add_controller

        pen = Gtk.GestureStylus()
        pen.connect("down", self.on_stylus_down)
        pen.connect("motion", self.on_stylus_motion)
        pen.connect("up", self.on_stylus_up)
        pen.connect("proximity", self.on_stylus_hover)
        pen.connect("cancel", lambda *_: self.end(STYLUS))
        add(pen)

        drag = Gtk.GestureDrag(button=Gdk.BUTTON_PRIMARY)
        drag.connect("drag-begin", self.on_drag_begin)
        drag.connect("drag-update", self.on_drag_update)
        drag.connect("drag-end", lambda *_: self.end(DRAG))
        drag.connect("cancel", lambda *_: self.end(DRAG))
        add(drag)

        pan = Gtk.GestureDrag(button=0)  # any button; filtered in on_pan_begin
        pan.connect("drag-begin", self.on_pan_begin)
        pan.connect("drag-update", self.on_pan_update)
        pan.connect("drag-end", lambda *_: self.end(MIDDLE))
        pan.connect("cancel", lambda *_: self.end(MIDDLE))
        add(pan)
        self._gestures = {STYLUS: pen, DRAG: drag, MIDDLE: pan}

        scroll = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.BOTH_AXES)
        scroll.connect("scroll", self._on_scroll)
        add(scroll)

        pinch = Gtk.GestureZoom()
        pinch.connect("begin", self._on_pinch_begin)
        pinch.connect("scale-changed", self._on_pinch)
        add(pinch)

        motion = Gtk.EventControllerMotion()
        motion.connect("motion", lambda _c, x, y: self.hover(x, y))
        motion.connect("enter", lambda _c, x, y: self.hover(x, y))
        motion.connect("leave", lambda *_: self.leave())
        add(motion)

        self._input_method = Gtk.IMMulticontext()
        self._input_method.set_client_widget(self.canvas)
        self._input_method.connect("commit", lambda _im, text: self.canvas.editor.insert(text))
        keys = Gtk.EventControllerKey()
        keys.set_im_context(self._input_method)
        keys.connect("key-pressed", self.on_key)
        add(keys)
        focus = Gtk.EventControllerFocus()
        focus.connect("enter", lambda *_: self._input_method.focus_in())
        focus.connect("leave", lambda *_: self._input_method.focus_out())
        add(focus)

        if stylus.DEBUG_INPUT:
            raw = Gtk.EventControllerLegacy()
            raw.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
            raw.connect("event", self._log_raw_event)
            add(raw)

    # ----- the shared pipeline ------------------------------------------------

    def is_busy(self):
        return self.owner is not None

    def begin(self, owner, x, y, pressure, tilt, erase):
        """Start a gesture. Returns False if another source holds the press."""
        if not self._recover_if_stale():
            return False
        self.owner = owner
        self._last = (x, y)
        self.canvas.start_gesture(x, y, pressure, tilt, erase=erase, pan=owner == MIDDLE)
        return True

    def move(self, owner, samples):
        if self.owner != owner or not samples:
            return
        samples = stylus.plausible_samples(samples, *self._last)
        x, y = samples[-1][0], samples[-1][1]
        self.canvas.pointer = self._last = (x, y)
        self.canvas.gesture.move(samples)

    def end(self, owner, final_sample=None):
        if self.owner == owner:
            if final_sample is not None:
                self.canvas.release_gesture_at(final_sample)
            self.finish()

    def finish(self):
        """Complete the current gesture, whoever owns it."""
        if self.owner is None:
            return
        self.owner = None
        self._tip_armed = False  # the pen must lift before it can draw again
        self.canvas.finish_gesture()

    def _owner_is_stale(self):
        if self.owner == TIP:
            return time.monotonic() - self._tip_last_event > TIP_STALE_SECONDS
        gesture = self._gestures.get(self.owner)
        return gesture is not None and not gesture.is_active()

    def _recover_if_stale(self):
        """Finish a gesture whose release never arrived. True if now idle."""
        if self.owner is None:
            return True
        if self._owner_is_stale():
            stylus.debug(f"recovering from stale owner={self.owner}")
            self.finish()
            return True
        return False

    # ----- hover --------------------------------------------------------------------

    def hover(self, x, y, eraser_end=None):
        self.canvas.set_hover(True, x, y, eraser_end)

    def leave(self):
        # A pen arriving with pressure already applied (say, dragging the
        # thickness slider onto the canvas) must lift before it draws.
        self._tip_armed = False
        self.canvas.set_hover(False)

    # ----- tablet pen ----------------------------------------------------------------

    def on_stylus_down(self, gesture, x, y):
        eraser = stylus.is_eraser(gesture.get_device_tool())
        pressure, tilt = stylus.gesture_axes(gesture)
        stylus.debug(f"stylus down ({x:.0f},{y:.0f}) p={pressure:.2f} eraser={eraser} owner={self.owner}")
        if self.owner in (DRAG, TIP) and not self._owner_is_stale():
            self.owner = STYLUS  # a fallback saw this press first
            if eraser:
                self.canvas.switch_to_eraser(x, y)
        elif not self.begin(STYLUS, x, y, pressure, tilt, eraser):
            return
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)

    def on_stylus_motion(self, gesture, x, y):
        if self.owner == STYLUS:
            self.move(STYLUS, self._pen_samples(gesture, x, y))

    def on_stylus_up(self, gesture, x, y):
        stylus.debug(f"stylus up ({x:.0f},{y:.0f}) owner={self.owner}")
        pressure, tilt = stylus.gesture_axes(gesture)
        self.end(STYLUS, (x, y, pressure, tilt))

    @staticmethod
    def _pen_samples(gesture, x, y):
        pressure, tilt = stylus.gesture_axes(gesture)
        return stylus.gesture_backlog(gesture) + [(x, y, pressure, tilt)]

    def on_stylus_hover(self, gesture, x, y):
        """Hover motion: updates the cursor and drives the pressure-tip fallback."""
        has_pressure, pressure = stylus.gesture_pressure(gesture)
        eraser = stylus.is_eraser(gesture.get_device_tool())
        if self.owner is None:
            self.hover(x, y, eraser)
        self._debug_count += 1
        if self._debug_count % 40 == 1:
            stylus.debug(f"stylus hover ({x:.0f},{y:.0f}) pressure={pressure if has_pressure else 'n/a'}")
        lifted = not has_pressure or pressure <= TIP_OFF_PRESSURE

        if self.owner == TIP and self._owner_is_stale():
            stylus.debug("pressure-tip lift was never seen; finishing the old stroke")
            self.finish()
        if self.owner == TIP:
            self._tip_last_event = time.monotonic()
            if lifted:
                stylus.debug("pressure-tip up")
                self.end(TIP)
            else:
                self.move(TIP, self._pen_samples(gesture, x, y))
        elif lifted:
            self._tip_armed = True
        elif self._tip_armed and pressure >= TIP_ON_PRESSURE and self._recover_if_stale():
            stylus.debug(f"pressure-tip down ({x:.0f},{y:.0f}) p={pressure:.3f}")
            self._tip_last_event = time.monotonic()
            _pressure, tilt = stylus.gesture_axes(gesture)
            self.begin(TIP, x, y, pressure, tilt, eraser)

    # ----- mouse ------------------------------------------------------------------------

    def on_drag_begin(self, gesture, x, y):
        event = gesture.get_current_event()
        pressure, tilt, eraser = stylus.event_axes(event)
        stylus.debug(f"drag begin ({x:.0f},{y:.0f}) {stylus.describe_event(event)} owner={self.owner}")
        self._drag_start = (x, y)
        if not self.begin(DRAG, x, y, pressure, tilt, eraser):
            gesture.set_state(Gtk.EventSequenceState.DENIED)

    def on_drag_update(self, gesture, dx, dy):
        if self.owner != DRAG:
            return
        x, y = self._drag_start[0] + dx, self._drag_start[1] + dy
        event = gesture.get_current_event()
        pressure, tilt, _eraser = stylus.event_axes(event)
        self.move(DRAG, stylus.event_history(event, x, y) + [(x, y, pressure, tilt)])

    def on_pan_begin(self, gesture, x, y):
        if gesture.get_current_button() in PAN_BUTTONS:
            self._drag_start = (x, y)
            if self.begin(MIDDLE, x, y, 0.0, 0.0, False):
                gesture.set_state(Gtk.EventSequenceState.CLAIMED)
                return
        gesture.set_state(Gtk.EventSequenceState.DENIED)

    def on_pan_update(self, _gesture, dx, dy):
        x, y = self._drag_start[0] + dx, self._drag_start[1] + dy
        self.move(MIDDLE, [(x, y, 0.0, 0.0)])

    # ----- scroll and pinch --------------------------------------------------------

    def _on_scroll(self, controller, dx, dy):
        state = controller.get_current_event_state()
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(state & Gdk.ModifierType.SHIFT_MASK)
        touchpad = controller.get_unit() == Gdk.ScrollUnit.SURFACE
        if touchpad and not ctrl:
            self.canvas.pan_by(-dx, -dy)  # two fingers pan
        elif shift and not ctrl:
            self.canvas.pan_by(-(dy or dx) * 40.0, 0.0)
        else:  # wheel, or Ctrl + touchpad: zoom at the pointer
            amount = dy if dy else dx
            per_unit = 0.008 if touchpad else 0.18
            self.canvas.zoom_at(*self.canvas.pointer, math.exp(-amount * per_unit))
        return True

    def _on_pinch_begin(self, _gesture, _sequence):
        self._pinch_scale = self.canvas.page.scale

    def _on_pinch(self, gesture, scale_delta):
        ok, x, y = gesture.get_bounding_box_center()
        if not ok:
            x, y = self.canvas.get_width() / 2.0, self.canvas.get_height() / 2.0
        self.canvas.zoom_at(x, y, self._pinch_scale * scale_delta / self.canvas.page.scale)

    # ----- keyboard -------------------------------------------------------------------

    def on_key(self, _controller, keyval, _keycode, state):
        if self.canvas.editor.active:
            return self.canvas.editor.handle_key(keyval, state)
        return self.canvas.tools.tool == SELECT and self.canvas.selector.handle_key(keyval, state)

    # ----- --debug-input ----------------------------------------------------------

    def _log_raw_event(self, controller, _event):
        # PyGObject passes None as the event argument; ask the controller.
        self._debug_count += 1
        event = controller.get_current_event()
        if event is None:
            return False
        kind = event.get_event_type()
        presses = (Gdk.EventType.BUTTON_PRESS, Gdk.EventType.BUTTON_RELEASE, Gdk.EventType.PROXIMITY_IN,
                   Gdk.EventType.PROXIMITY_OUT, Gdk.EventType.TOUCH_BEGIN)
        moving = kind == Gdk.EventType.MOTION_NOTIFY
        if kind in presses or (moving and (self.owner is not None or self._debug_count % 40 == 1)):
            stylus.debug("event", stylus.describe_event(event))
        return False
