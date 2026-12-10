"""Data model: strokes, pages and undo/redo history. No GTK imports."""

import math


class Stroke:
    """A freehand stroke in world coordinates.

    points: list of (x, y, width) with width in world units.
    color:  (r, g, b, a); alpha < 1 is rendered as a flat translucent layer.
    The axis-aligned bounding box (min_x, min_y, max_x, max_y) includes the
    half line width so culling and hit testing never clip a thick stroke.
    """

    __slots__ = ("points", "color", "min_x", "min_y", "max_x", "max_y", "_lod")

    def __init__(self, color, points=()):
        self.color = tuple(color)
        self.points = []
        self._lod = {}  # zoom level -> decimated points
        self.min_x = self.min_y = math.inf
        self.max_x = self.max_y = -math.inf
        for x, y, w in points:
            self.add_point(x, y, w)

    def add_point(self, x, y, w):
        self.points.append((x, y, w))
        if self._lod:
            self._lod.clear()
        r = w / 2.0
        if x - r < self.min_x:
            self.min_x = x - r
        if y - r < self.min_y:
            self.min_y = y - r
        if x + r > self.max_x:
            self.max_x = x + r
        if y + r > self.max_y:
            self.max_y = y + r

    def intersects(self, min_x, min_y, max_x, max_y):
        return not (
            self.max_x < min_x
            or self.min_x > max_x
            or self.max_y < min_y
            or self.min_y > max_y
        )

    def points_for_scale(self, scale):
        """Points decimated so consecutive samples are >= ~1 px apart on screen.

        Cached per power-of-two zoom level, so zoomed-out views of dense
        notebooks render a fraction of the original points.
        """
        if len(self.points) <= 3 or scale >= 1.0:
            return self.points
        level = int(math.floor(math.log2(1.0 / scale)))
        cached = self._lod.get(level)
        if cached is None:
            min_dist_sq = (2.0 ** level) ** 2
            pts = self.points
            cached = [pts[0]]
            lx, ly, _ = pts[0]
            for p in pts[1:-1]:
                if (p[0] - lx) ** 2 + (p[1] - ly) ** 2 >= min_dist_sq:
                    cached.append(p)
                    lx, ly = p[0], p[1]
            cached.append(pts[-1])
            self._lod[level] = cached
        return cached


def _dist_sq_point_segment(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    length_sq = dx * dx + dy * dy
    if length_sq <= 1e-12:
        ex, ey = px - ax, py - ay
        return ex * ex + ey * ey
    t = ((px - ax) * dx + (py - ay) * dy) / length_sq
    t = 0.0 if t < 0.0 else 1.0 if t > 1.0 else t
    ex, ey = px - (ax + t * dx), py - (ay + t * dy)
    return ex * ex + ey * ey


def stroke_hit(stroke, x, y, radius):
    """True if a circle at (x, y) with `radius` touches the stroke."""
    if not stroke.intersects(x - radius, y - radius, x + radius, y + radius):
        return False
    pts = stroke.points
    if len(pts) == 1:
        px, py, w = pts[0]
        reach = radius + w / 2.0
        return (px - x) ** 2 + (py - y) ** 2 <= reach * reach
    for i in range(len(pts) - 1):
        ax, ay, aw = pts[i]
        bx, by, bw = pts[i + 1]
        reach = radius + max(aw, bw) / 2.0
        if _dist_sq_point_segment(x, y, ax, ay, bx, by) <= reach * reach:
            return True
    return False


def erase_from_stroke(stroke, centers, radius):
    """Cut the parts of `stroke` covered by eraser circles out of it.

    centers: [(x, y)] eraser positions, radius in world units. Returns None
    when the stroke is untouched, otherwise the list of remaining pieces
    (possibly empty). The stroke is first resampled to radius/3 spacing so
    cuts are clean even where the input points were far apart. A point is
    removed when its round cap would reach into a circle, so the remaining
    pieces' edges stop at the eraser boundary.
    """
    if not any(stroke_hit(stroke, x, y, radius) for x, y in centers):
        return None
    step = max(radius / 3.0, 1e-3)
    dense = [stroke.points[0]]
    for (ax, ay, aw), (bx, by, bw) in zip(stroke.points, stroke.points[1:]):
        n = int(math.hypot(bx - ax, by - ay) / step)
        for i in range(1, n + 1):
            t = i / (n + 1)
            dense.append((ax + (bx - ax) * t, ay + (by - ay) * t, aw + (bw - aw) * t))
        dense.append((bx, by, bw))

    pieces, run = [], []
    for x, y, w in dense:
        reach = radius + w / 2.0
        reach_sq = reach * reach
        if any((x - cx) ** 2 + (y - cy) ** 2 < reach_sq for cx, cy in centers):
            if len(run) >= 2:
                pieces.append(Stroke(stroke.color, run))
            run = []
        else:
            run.append((x, y, w))
    if len(run) >= 2 or (run and len(stroke.points) == 1):
        pieces.append(Stroke(stroke.color, run))
    return pieces


class Page:
    """One infinite canvas: strokes, view transform and undo history.

    History actions:
      ("add", stroke)
      ("erase", [(index, stroke), ...])   in removal order
      ("clear", [stroke, ...])
      ("replace", strokes_before, strokes_after)   e.g. a pixel-eraser pass
    """

    def __init__(self, title="Page 1", strokes=None, view=(0.0, 0.0, 1.0)):
        self.title = title
        self.strokes = list(strokes or [])
        self.offset_x, self.offset_y, self.scale = view
        self.undo_stack = []
        self.redo_stack = []
        self.version = 0  # bumped on every stroke-list change (render cache key)

    def _changed(self):
        self.version += 1

    def push(self, action):
        self.undo_stack.append(action)
        self.redo_stack.clear()
        self._changed()

    def add_stroke(self, stroke):
        self.strokes.append(stroke)
        self.push(("add", stroke))

    def remove_stroke(self, stroke):
        """Remove without recording history; returns the index it had."""
        index = self.strokes.index(stroke)
        del self.strokes[index]
        self._changed()
        return index

    def replace_stroke(self, index, pieces):
        """Swap one stroke for its remaining pieces, without recording history."""
        self.strokes[index:index + 1] = pieces
        self._changed()

    def clear(self):
        if not self.strokes:
            return False
        old = self.strokes
        self.strokes = []
        self.push(("clear", old))
        return True

    def can_undo(self):
        return bool(self.undo_stack)

    def can_redo(self):
        return bool(self.redo_stack)

    def undo(self):
        if not self.undo_stack:
            return False
        action = self.undo_stack.pop()
        kind, payload = action[0], action[1]
        if kind == "add":
            self.strokes.remove(payload)
        elif kind == "erase":
            for index, stroke in reversed(payload):
                self.strokes.insert(index, stroke)
        elif kind == "clear":
            self.strokes = list(payload)
        elif kind == "replace":
            self.strokes = list(action[1])
        self.redo_stack.append(action)
        self._changed()
        return True

    def redo(self):
        if not self.redo_stack:
            return False
        action = self.redo_stack.pop()
        kind, payload = action[0], action[1]
        if kind == "add":
            self.strokes.append(payload)
        elif kind == "erase":
            for _index, stroke in payload:
                self.strokes.remove(stroke)
        elif kind == "clear":
            self.strokes = []
        elif kind == "replace":
            self.strokes = list(action[2])
        self.undo_stack.append(action)
        self._changed()
        return True
