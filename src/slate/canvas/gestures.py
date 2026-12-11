"""One class per kind of drag.

A gesture is created when the pen or mouse goes down, receives movement, and
is finished when it lifts. Positions arrive as screen "samples":
(x, y, pressure, tilt). Anything being dragged out is drawn live by the
gesture itself and only becomes part of the page in finish().
"""

import math
import time

from gi.repository import GLib

from slate.constants import (
    DEFAULT_PRESSURE,
    HIGHLIGHT_ALPHA,
    HIGHLIGHT_WIDTH_FACTOR,
    MIN_POINT_DIST_PX,
    SNAP_HOLD_SECONDS,
    SNAP_HOLD_SLOP_PX,
    TILT_MAX_WIDEN,
    TILT_MIN_ALPHA,
)
from slate.core.erasing import erase_item, item_hit
from slate.core.model import ImageItem, Line, Shape, Stroke
from slate.core.snapping import recognize
from slate.drawing.render import draw_item
from slate.pen import stylus
from slate.tools import ARROWS, HIGHLIGHTER, LINE, PIXEL_ERASER

MIN_SHAPE_PX = 3.0  # smaller lines/shapes are accidental taps


class Gesture:
    """A press that does nothing. Base class for the real ones."""

    cursor = None  # cursor name to show while running, if special
    is_erasing = False

    def __init__(self, canvas):
        self.canvas = canvas

    def move(self, samples):
        """The pointer moved; `samples` is never empty."""

    def finish(self):
        """The pointer lifted: commit whatever was being made."""

    def cancel(self):
        """Abandon it without changing the page."""

    def draw(self, cr):
        """Draw in-progress work, in world coordinates."""

    def hidden_items(self):
        """Page items this gesture draws itself, so the page shouldn't."""
        return ()


class Pan(Gesture):
    cursor = "grabbing"

    def __init__(self, canvas, x, y):
        super().__init__(canvas)
        self.start = (x, y)
        self.origin = (canvas.page.offset_x, canvas.page.offset_y)

    def move(self, samples):
        x, y = samples[-1][0], samples[-1][1]
        page = self.canvas.page
        page.offset_x = self.origin[0] + (x - self.start[0])
        page.offset_y = self.origin[1] + (y - self.start[1])
        self.canvas.queue_draw()


class Freehand(Gesture):
    """Pen and highlighter strokes, including hold-to-snap.

    If the pointer rests for SNAP_HOLD_SECONDS and the stroke looks like a
    shape, the stroke is swapped for the clean shape before it is lifted.
    """

    def __init__(self, canvas, x, y, pressure, tilt):
        super().__init__(canvas)
        self.highlighting = canvas.tools.tool == HIGHLIGHTER
        alpha = HIGHLIGHT_ALPHA if self.highlighting else 1.0
        self.stroke = Stroke((*canvas.tools.rgb, alpha))
        self.snapped = None  # the clean shape, once snapped
        self._tilt_sum, self._tilt_count = 0.0, 0
        self._rest = None  # (x, y, since): where the pointer has stayed
        self._rest_timer = None
        self._add_sample(x, y, pressure, tilt)
        self._watch_for_rest(x, y)
        canvas.queue_draw()

    def move(self, samples):
        x, y = samples[-1][0], samples[-1][1]
        if self.snapped is None:
            for sample in samples:
                self._add_sample(*sample)
            self._watch_for_rest(x, y)
        elif isinstance(self.snapped, Line):  # its end still follows the pen
            self.snapped.set_end(*self.canvas.screen_to_world(x, y))
        self.canvas.queue_draw()

    def release_at(self, sample):
        """The final position reported along with a pen lift."""
        if self.snapped is None:
            self._add_sample(*sample)

    def cancel(self):
        self._stop_rest_timer()

    def finish(self):
        self._stop_rest_timer()
        page = self.canvas.page
        if not self.stroke.points:
            return
        page.add_item(self.stroke)
        if self.snapped is not None:
            # A second undo step, so one undo brings back the rough drawing.
            before = list(page.items)
            page.replace_item(len(before) - 1, [self.snapped])
            page.record_replacement(before)
        self.canvas.host.canvas_changed()
        self.canvas.queue_draw()

    def draw(self, cr):
        if self.snapped is not None:
            draw_item(cr, self.snapped, self.canvas.page.scale)
        elif self.stroke.points:
            draw_item(cr, self.stroke, self.canvas.page.scale)

    # ----- building the stroke ---------------------------------------------

    def _add_sample(self, sx, sy, pressure, tilt):
        stroke, tools, scale = self.stroke, self.canvas.tools, self.canvas.page.scale
        wx, wy = self.canvas.screen_to_world(sx, sy)
        last = stroke.points[-1] if stroke.points else None
        if last and math.hypot(wx - last[0], wy - last[1]) * scale < MIN_POINT_DIST_PX:
            return
        if self.highlighting:  # even width, no pressure or tilt
            stroke.add_point(wx, wy, tools.base_width * HIGHLIGHT_WIDTH_FACTOR / scale)
            return
        if not tools.pressure:
            pressure = DEFAULT_PRESSURE
        width = tools.base_width * stylus.pressure_to_width_factor(pressure)
        width *= (1.0 + TILT_MAX_WIDEN * tilt) / scale
        if last:
            width = last[2] * 0.35 + width * 0.65  # light pressure smoothing
        stroke.add_point(wx, wy, width)
        # A tilted pen also softens the whole stroke, by its average tilt.
        self._tilt_sum += tilt
        self._tilt_count += 1
        alpha = 1.0 - (1.0 - TILT_MIN_ALPHA) * self._tilt_sum / self._tilt_count
        stroke.color = (*stroke.color[:3], alpha)

    # ----- hold to snap -------------------------------------------------------

    def _watch_for_rest(self, x, y):
        if not self.canvas.tools.snap:
            return
        if self._rest is None or math.hypot(x - self._rest[0], y - self._rest[1]) > SNAP_HOLD_SLOP_PX:
            self._rest = (x, y, time.monotonic())
        if self._rest_timer is None:
            self._rest_timer = GLib.timeout_add(60, self._check_rest)

    def _check_rest(self):
        if time.monotonic() - self._rest[2] < SNAP_HOLD_SECONDS:
            return GLib.SOURCE_CONTINUE
        self._rest_timer = None
        self.snap()
        return GLib.SOURCE_REMOVE

    def _stop_rest_timer(self):
        if self._rest_timer is not None:
            GLib.source_remove(self._rest_timer)
            self._rest_timer = None

    def snap(self):
        """Replace the stroke with a clean shape, if it looks like one."""
        canvas, stroke = self.canvas, self.stroke
        found = recognize([canvas.world_to_screen(x, y) for x, y, _w in stroke.points])
        if found is None or (self.highlighting and found[0] != "line"):
            return
        kind, data = found
        width = sum(w for _x, _y, w in stroke.points) / len(stroke.points)
        if kind == "line":
            start, end = (canvas.screen_to_world(*p) for p in data)
            if self.highlighting:  # stays a stroke so it still blends like a highlighter
                self.snapped = self._straight_stroke([start, end], width)
            else:
                self.snapped = Line(stroke.color, *start, *end, width)
        elif kind == "polygon":
            corners = [canvas.screen_to_world(*p) for p in data]
            self.snapped = self._straight_stroke(corners + corners[:1], width)
        else:
            x0, y0 = canvas.screen_to_world(data[0], data[1])
            x1, y1 = canvas.screen_to_world(data[2], data[3])
            self.snapped = Shape(kind, stroke.color, x0, y0, x1, y1, width)
        canvas.queue_draw()

    def _straight_stroke(self, vertices, width):
        """Straight edges as a stroke, densely sampled so corners stay sharp."""
        step = 2.0 / self.canvas.page.scale
        stroke = Stroke(self.stroke.color)
        for (ax, ay), (bx, by) in zip(vertices, vertices[1:]):
            n = max(1, int(math.hypot(bx - ax, by - ay) / step))
            for i in range(n):
                stroke.add_point(ax + (bx - ax) * i / n, ay + (by - ay) * i / n, width)
        stroke.add_point(*vertices[-1], width)
        return stroke


class ShapeDrag(Gesture):
    """The Line and Shape tools: drag from one corner to the other."""

    def __init__(self, canvas, x, y):
        super().__init__(canvas)
        tools, scale = canvas.tools, canvas.page.scale
        wx, wy = canvas.screen_to_world(x, y)
        width = tools.base_width / scale
        if tools.tool == LINE:
            arrow_start, arrow_end = ARROWS[tools.arrow]
            head = (10.0 + 2.4 * tools.base_width) / scale
            self.item = Line(tools.rgba, wx, wy, wx, wy, width, arrow_start, arrow_end, tools.dashed, head)
        else:
            self.item = Shape(tools.shape_kind, tools.rgba, wx, wy, wx, wy, width, tools.fill)

    def move(self, samples):
        item = self.item
        wx, wy = self.canvas.screen_to_world(samples[-1][0], samples[-1][1])
        dx, dy = wx - item.x0, wy - item.y0
        if self.canvas.tools.shift_held:
            if isinstance(item, Line):  # 15 degree steps
                step = math.pi / 12.0
                angle = round(math.atan2(dy, dx) / step) * step
                length = math.hypot(dx, dy)
                dx, dy = math.cos(angle) * length, math.sin(angle) * length
            else:  # square, circle, equal-sided box
                side = max(abs(dx), abs(dy))
                dx, dy = math.copysign(side, dx), math.copysign(side, dy)
        item.set_end(item.x0 + dx, item.y0 + dy)
        self.canvas.queue_draw()

    def finish(self):
        item, page = self.item, self.canvas.page
        if max(abs(item.x1 - item.x0), abs(item.y1 - item.y0)) * page.scale >= MIN_SHAPE_PX:
            page.add_item(item)
            self.canvas.host.canvas_changed()
        self.canvas.queue_draw()

    def draw(self, cr):
        draw_item(cr, self.item, self.canvas.page.scale)


class Erase(Gesture):
    """Both erasers. The whole drag becomes a single undo step.

    The stroke eraser removes items it touches. The pixel eraser cuts them,
    keeping the parts outside the circle. Neither touches pictures.
    """

    is_erasing = True

    def __init__(self, canvas, x, y):
        super().__init__(canvas)
        self.pixel = canvas.tools.eraser_for_input() == PIXEL_ERASER
        self.removed = []  # stroke eraser: [(index, item)]
        self.before = list(canvas.page.items)  # pixel eraser: for undo
        self.changed = False
        self.last = None  # previous eraser position, world
        self._erase_at(x, y)

    def move(self, samples):
        for x, y, _pressure, _tilt in samples:
            self._erase_at(x, y)

    def finish(self):
        page = self.canvas.page
        if self.pixel and self.changed:
            page.record_replacement(self.before)
        elif not self.pixel and self.removed:
            page.record_removals(self.removed)
        else:
            return
        self.canvas.host.canvas_changed()

    def _erase_at(self, sx, sy):
        page = self.canvas.page
        wx, wy = self.canvas.screen_to_world(sx, sy)
        radius = self.canvas.tools.eraser_radius / page.scale
        centres = self._along_path(wx, wy, radius * (0.4 if self.pixel else 1.0))
        self.canvas.queue_draw()  # the eraser outline follows the pointer
        if not self.pixel:
            for item in list(page.items):
                if not isinstance(item, ImageItem) and any(item_hit(item, x, y, radius) for x, y in centres):
                    self.removed.append((page.remove_item(item), item))
            return
        x0 = min(x for x, _ in centres) - radius
        y0 = min(y for _, y in centres) - radius
        x1 = max(x for x, _ in centres) + radius
        y1 = max(y for _, y in centres) + radius
        for index in range(len(page.items) - 1, -1, -1):
            item = page.items[index]
            if item.intersects(x0, y0, x1, y1):
                pieces = erase_item(item, centres, radius)
                if pieces is not None:
                    page.replace_item(index, pieces)
                    self.changed = True

    def _along_path(self, wx, wy, spacing):
        """Points from the last position to here, so fast swipes skip nothing."""
        points = [(wx, wy)]
        if self.last is not None:
            lx, ly = self.last
            steps = int(math.hypot(wx - lx, wy - ly) / spacing)
            for i in range(1, steps + 1):
                t = i / (steps + 1)
                points.append((lx + (wx - lx) * t, ly + (wy - ly) * t))
        self.last = (wx, wy)
        return points


class LaserDrag(Gesture):
    """Leaves a fading trail; changes nothing on the page."""

    def __init__(self, canvas, x, y):
        super().__init__(canvas)
        canvas.laser.start_trail()
        canvas.laser.add_point(x, y)

    def move(self, samples):
        for sample in samples:
            self.canvas.laser.add_point(sample[0], sample[1])
