"""Turning GDK pen/mouse events into drawing samples.

A sample is (x, y, pressure, tilt) in widget coordinates, with pressure in
0..1 and tilt as a 0..1 "beyond normal grip" amount (see tilt_amount).
"""

import math
import sys

from gi.repository import Gdk

from slate.constants import DEFAULT_PRESSURE, TILT_DEADZONE

DEBUG_INPUT = False  # set by `slate --debug-input`

_AX_X = int(Gdk.AxisUse.X)
_AX_Y = int(Gdk.AxisUse.Y)
_AX_PRESSURE = int(Gdk.AxisUse.PRESSURE)
_AX_XTILT = int(Gdk.AxisUse.XTILT)
_AX_YTILT = int(Gdk.AxisUse.YTILT)


def debug(*parts):
    if DEBUG_INPUT:
        print("[slate input]", *parts, file=sys.stderr, flush=True)


def pressure_to_width_factor(pressure):
    """Map normalized stylus pressure (0..1) to a width multiplier."""
    p = min(1.0, max(0.0, pressure))
    return 0.18 + 1.12 * (p ** 0.85)


def tilt_amount(xtilt, ytilt):
    """0..1: how far the pen leans beyond a normal writing grip."""
    t = min(1.0, math.hypot(xtilt, ytilt))
    return max(0.0, (t - TILT_DEADZONE) / (1.0 - TILT_DEADZONE))


def is_eraser(tool):
    return tool is not None and tool.get_tool_type() == Gdk.DeviceToolType.ERASER


def describe_event(event):
    """One-line summary of a GDK event for --debug-input."""
    if event is None:
        return "event=None"
    parts = [f"type={event.get_event_type().value_nick}"]
    device = event.get_device()
    if device is not None:
        parts.append(f"device={device.get_name()!r}")
        parts.append(f"source={device.get_source().value_nick}")
    tool = event.get_device_tool()
    parts.append(f"tool={tool.get_tool_type().value_nick if tool else None}")
    if event.get_event_type() in (Gdk.EventType.BUTTON_PRESS, Gdk.EventType.BUTTON_RELEASE):
        parts.append(f"button={event.get_button()}")
    ok, pressure = event.get_axis(Gdk.AxisUse.PRESSURE)
    if ok:
        parts.append(f"pressure={pressure:.3f}")
    okx, xt = event.get_axis(Gdk.AxisUse.XTILT)
    oky, yt = event.get_axis(Gdk.AxisUse.YTILT)
    if okx or oky:
        parts.append(f"tilt=({xt:.2f},{yt:.2f})")
    return " ".join(parts)


def _pressure_tilt(get_axis, has_tool):
    """Shared axis reading for gestures and events. get_axis(use) -> (ok, value)."""
    ok, pressure = get_axis(Gdk.AxisUse.PRESSURE)
    if not ok or not has_tool:
        pressure = DEFAULT_PRESSURE
    okx, xt = get_axis(Gdk.AxisUse.XTILT)
    oky, yt = get_axis(Gdk.AxisUse.YTILT)
    tilt = tilt_amount(xt if okx else 0.0, yt if oky else 0.0) if has_tool else 0.0
    return pressure, tilt


def gesture_pressure(gesture):
    """(ok, pressure) straight from a Gtk.GestureStylus, no defaults."""
    ok, pressure = gesture.get_axis(Gdk.AxisUse.PRESSURE)
    return ok, pressure


def gesture_axes(gesture):
    """(pressure, tilt) from a Gtk.GestureStylus during down/motion/up."""
    return _pressure_tilt(gesture.get_axis, True)


def event_axes(event):
    """(pressure, tilt, eraser) from any Gdk.Event; mice get defaults."""
    if event is None:
        return DEFAULT_PRESSURE, 0.0, False
    tool = event.get_device_tool()
    pressure, tilt = _pressure_tilt(event.get_axis, tool is not None)
    return pressure, tilt, is_eraser(tool)


def samples_from_coords(coords, dx=0.0, dy=0.0):
    """Samples from a list of Gdk.TimeCoord, shifted by (dx, dy)."""
    out = []
    for coord in coords or ():
        axes = coord.axes
        if axes is None or len(axes) <= _AX_YTILT:
            continue
        flags = int(coord.flags)
        # Mice report history without position axes (all zeros); using
        # them would draw lines to the top-left corner.
        need = int(Gdk.AxisFlags.X) | int(Gdk.AxisFlags.Y)
        if flags & need != need:
            continue
        pressure = axes[_AX_PRESSURE] if flags & int(Gdk.AxisFlags.PRESSURE) else DEFAULT_PRESSURE
        xt = axes[_AX_XTILT] if flags & int(Gdk.AxisFlags.XTILT) else 0.0
        yt = axes[_AX_YTILT] if flags & int(Gdk.AxisFlags.YTILT) else 0.0
        out.append((axes[_AX_X] + dx, axes[_AX_Y] + dy, pressure, tilt_amount(xt, yt)))
    return out


def gesture_backlog(gesture):
    """Coalesced intermediate samples from Gtk.GestureStylus.get_backlog().

    GTK already translates backlog coordinates into widget space. Reading
    them keeps fast handwriting curved instead of polygonal.
    """
    try:
        ok, backlog = gesture.get_backlog()
    except (TypeError, ValueError):
        return []
    return samples_from_coords(backlog) if ok else []


def event_history(event, widget_x, widget_y):
    """Coalesced samples from a motion event's history, in widget space.

    History is in surface coordinates; the offset between the event's own
    surface position and its known widget position converts them.
    """
    if event is None or event.get_event_type() != Gdk.EventType.MOTION_NOTIFY:
        return []
    if event.get_device_tool() is None:
        # Mice: history adds nothing visible and its coordinates have proven
        # unreliable (stray lines to the corner). Use only the event itself.
        return []
    try:
        coords = event.get_history()
        ok, ex, ey = event.get_position()
    except (TypeError, ValueError):
        return []
    if not coords or not ok:
        return []
    return samples_from_coords(coords, widget_x - ex, widget_y - ey)


def plausible_samples(samples, prev_x, prev_y, margin=24.0):
    """Drop samples that lie far outside the path from the previous point.

    Coalesced samples always fall between the previous position and the
    newest one. Anything well outside that box (plus a margin scaled to the
    distance moved) is a bogus coordinate and would draw a stray line.
    The newest sample is always kept.
    """
    if len(samples) < 2:
        return samples
    cx, cy = samples[-1][0], samples[-1][1]
    pad = margin + 0.5 * math.hypot(cx - prev_x, cy - prev_y)
    x0, x1 = min(prev_x, cx) - pad, max(prev_x, cx) + pad
    y0, y1 = min(prev_y, cy) - pad, max(prev_y, cy) + pad
    kept = [s for s in samples[:-1] if x0 <= s[0] <= x1 and y0 <= s[1] <= y1]
    if len(kept) != len(samples) - 1:
        debug(f"dropped {len(samples) - 1 - len(kept)} implausible sample(s)")
    kept.append(samples[-1])
    return kept
