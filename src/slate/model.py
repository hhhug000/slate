"""Data model: canvas items, pages and undo/redo history. No GTK imports.

Item types (all in world coordinates, all with an axis-aligned bounding
box min_x/min_y/max_x/max_y used for culling and hit testing):

  Stroke    freehand ink with per-point width
  Line      straight line, optional arrowheads and dashes
  Shape     rectangle / ellipse / triangle, optional fill
  TextItem  a block of text (measured by the renderer)
"""

import math

SHAPE_KINDS = ("rect", "ellipse", "triangle")
FILL_MODES = ("none", "tint", "solid")


class Item:
    __slots__ = ()

    def intersects(self, min_x, min_y, max_x, max_y):
        return not (
            self.max_x < min_x
            or self.min_x > max_x
            or self.max_y < min_y
            or self.min_y > max_y
        )


class Stroke(Item):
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


class Line(Item):
    """Straight line from (x0, y0) to (x1, y1); `head` is the arrowhead length."""

    __slots__ = ("x0", "y0", "x1", "y1", "width", "color", "arrow_start", "arrow_end",
                 "dashed", "head", "min_x", "min_y", "max_x", "max_y")

    def __init__(self, color, x0, y0, x1, y1, width, arrow_start=False, arrow_end=False,
                 dashed=False, head=0.0):
        self.color = tuple(color)
        self.x0, self.y0 = x0, y0
        self.width = width
        self.arrow_start, self.arrow_end = arrow_start, arrow_end
        self.dashed = dashed
        self.head = head
        self.set_end(x1, y1)

    def set_end(self, x1, y1):
        self.x1, self.y1 = x1, y1
        pad = self.width / 2.0 + (self.head if (self.arrow_start or self.arrow_end) else 0.0)
        self.min_x, self.max_x = min(self.x0, x1) - pad, max(self.x0, x1) + pad
        self.min_y, self.max_y = min(self.y0, y1) - pad, max(self.y0, y1) + pad


class Shape(Item):
    """Rectangle, ellipse or triangle spanning the corners (x0, y0)-(x1, y1)."""

    __slots__ = ("kind", "x0", "y0", "x1", "y1", "width", "color", "fill",
                 "min_x", "min_y", "max_x", "max_y")

    def __init__(self, kind, color, x0, y0, x1, y1, width, fill="none"):
        if kind not in SHAPE_KINDS:
            raise ValueError(f"unknown shape {kind!r}")
        if fill not in FILL_MODES:
            raise ValueError(f"unknown fill {fill!r}")
        self.kind = kind
        self.color = tuple(color)
        self.x0, self.y0 = x0, y0
        self.width = width
        self.fill = fill
        self.set_end(x1, y1)

    def set_end(self, x1, y1):
        self.x1, self.y1 = x1, y1
        pad = self.width / 2.0
        self.min_x, self.max_x = min(self.x0, x1) - pad, max(self.x0, x1) + pad
        self.min_y, self.max_y = min(self.y0, y1) - pad, max(self.y0, y1) + pad

    def box(self):
        return min(self.x0, self.x1), min(self.y0, self.y1), max(self.x0, self.x1), max(self.y0, self.y1)

    def outline(self, segments=72):
        """Closed outline as a list of (x, y); the first point is not repeated."""
        x0, y0, x1, y1 = self.box()
        if self.kind == "rect":
            return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        if self.kind == "triangle":
            return [((x0 + x1) / 2.0, y0), (x1, y1), (x0, y1)]
        cx, cy, rx, ry = (x0 + x1) / 2.0, (y0 + y1) / 2.0, (x1 - x0) / 2.0, (y1 - y0) / 2.0
        return [(cx + rx * math.cos(2 * math.pi * i / segments),
                 cy + ry * math.sin(2 * math.pi * i / segments)) for i in range(segments)]

    def contains(self, x, y):
        """Point inside the filled area."""
        x0, y0, x1, y1 = self.box()
        if not (x0 <= x <= x1 and y0 <= y <= y1):
            return False
        if self.kind == "rect":
            return True
        if self.kind == "ellipse":
            rx, ry = (x1 - x0) / 2.0, (y1 - y0) / 2.0
            if rx <= 0 or ry <= 0:
                return False
            return ((x - (x0 + rx)) / rx) ** 2 + ((y - (y0 + ry)) / ry) ** 2 <= 1.0
        (ax, ay), (bx, by), (cx, cy) = self.outline()
        d1 = (x - bx) * (ay - by) - (ax - bx) * (y - by)
        d2 = (x - cx) * (by - cy) - (bx - cx) * (y - cy)
        d3 = (x - ax) * (cy - ay) - (cx - ax) * (y - ay)
        return not ((d1 < 0 or d2 < 0 or d3 < 0) and (d1 > 0 or d2 > 0 or d3 > 0))


class TextItem(Item):
    """Text with its top-left corner at (x, y); `size` is the font size.

    width/height are measured by the renderer (render.measure_text) and are
    refreshed when the text is first laid out, since fonts differ between
    machines.
    """

    __slots__ = ("x", "y", "text", "size", "color", "width", "height",
                 "min_x", "min_y", "max_x", "max_y", "_layout")

    def __init__(self, color, x, y, text, size, width=0.0, height=0.0):
        self.color = tuple(color)
        self.x, self.y = x, y
        self.text = text
        self.size = size
        self._layout = None
        self.set_extents(width, height)

    def set_extents(self, width, height):
        self.width, self.height = width, height
        self.min_x, self.min_y = self.x, self.y
        self.max_x, self.max_y = self.x + width, self.y + height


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


def _cut_polyline(points, centers, radius):
    """Split a dense [(x, y, w)] polyline where eraser circles cover it.

    A point is dropped when its round cap would reach into a circle, so
    the remaining pieces end at the eraser boundary. Returns point runs
    with at least two points.
    """
    runs, run = [], []
    for x, y, w in points:
        reach = radius + w / 2.0
        reach_sq = reach * reach
        if any((x - cx) ** 2 + (y - cy) ** 2 < reach_sq for cx, cy in centers):
            if len(run) >= 2:
                runs.append(run)
            run = []
        else:
            run.append((x, y, w))
    if len(run) >= 2:
        runs.append(run)
    return runs


def _densify(points, step):
    """Insert points so consecutive (x, y, w) samples are <= step apart."""
    dense = [points[0]]
    for (ax, ay, aw), (bx, by, bw) in zip(points, points[1:]):
        n = int(math.hypot(bx - ax, by - ay) / step)
        for i in range(1, n + 1):
            t = i / (n + 1)
            dense.append((ax + (bx - ax) * t, ay + (by - ay) * t, aw + (bw - aw) * t))
        dense.append((bx, by, bw))
    return dense


def erase_from_stroke(stroke, centers, radius):
    """Cut the parts of `stroke` covered by eraser circles out of it.

    centers: [(x, y)] eraser positions, radius in world units. Returns None
    when the stroke is untouched, otherwise the remaining pieces (possibly
    none). The stroke is resampled to radius/3 spacing first so cuts are
    clean even where input points were far apart.
    """
    if not any(stroke_hit(stroke, x, y, radius) for x, y in centers):
        return None
    if len(stroke.points) == 1:
        return []
    dense = _densify(stroke.points, max(radius / 3.0, 1e-3))
    return [Stroke(stroke.color, run) for run in _cut_polyline(dense, centers, radius)]


def _line_hit(item, x, y, radius):
    reach = radius + item.width / 2.0
    return _dist_sq_point_segment(x, y, item.x0, item.y0, item.x1, item.y1) <= reach * reach


def _shape_hit(item, x, y, radius):
    if item.fill != "none" and item.contains(x, y):
        return True
    reach_sq = (radius + item.width / 2.0) ** 2
    pts = item.outline()
    for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1]):
        if _dist_sq_point_segment(x, y, ax, ay, bx, by) <= reach_sq:
            return True
    return False


def _text_hit(item, x, y, radius):
    nx = min(max(x, item.min_x), item.max_x)
    ny = min(max(y, item.min_y), item.max_y)
    return (x - nx) ** 2 + (y - ny) ** 2 <= radius * radius


def item_hit(item, x, y, radius):
    """True if a circle at (x, y) with `radius` touches the item."""
    if not item.intersects(x - radius, y - radius, x + radius, y + radius):
        return False
    if isinstance(item, Stroke):
        return stroke_hit(item, x, y, radius)
    if isinstance(item, Line):
        return _line_hit(item, x, y, radius)
    if isinstance(item, Shape):
        return _shape_hit(item, x, y, radius)
    return _text_hit(item, x, y, radius)


def _erase_from_line(line, centers, radius):
    """Cut a straight line into shorter lines; arrowheads stay on surviving ends."""
    length = math.hypot(line.x1 - line.x0, line.y1 - line.y0)
    n = max(1, int(length / max(radius / 3.0, 1e-3)))
    params = [i / n for i in range(n + 1)]
    pts = [(line.x0 + (line.x1 - line.x0) * t, line.y0 + (line.y1 - line.y0) * t, line.width) for t in params]
    pieces = []
    for run in _cut_polyline(pts, centers, radius):
        (ax, ay, _), (bx, by, _) = run[0], run[-1]
        starts_at_origin = run[0] == pts[0]
        ends_at_end = run[-1] == pts[-1]
        pieces.append(Line(line.color, ax, ay, bx, by, line.width,
                           arrow_start=line.arrow_start and starts_at_origin,
                           arrow_end=line.arrow_end and ends_at_end,
                           dashed=line.dashed, head=line.head))
    return pieces


def _erase_from_outline(shape, centers, radius):
    """Turn an unfilled shape's outline into freehand pieces around the cut."""
    outline = shape.outline()
    closed = [(x, y, shape.width) for x, y in outline + outline[:1]]
    dense = _densify(closed, max(radius / 3.0, 1e-3))[:-1]
    # Start the ring at an erased point so no piece wraps around the seam.
    reach_sq = (radius + shape.width / 2.0) ** 2
    start = next(
        (i for i, (x, y, _w) in enumerate(dense)
         if any((x - cx) ** 2 + (y - cy) ** 2 < reach_sq for cx, cy in centers)),
        None,
    )
    if start is None:
        return None  # the eraser only grazed between outline samples
    ring = dense[start:] + dense[:start]
    return [Stroke(shape.color, run) for run in _cut_polyline(ring, centers, radius)]


def erase_item(item, centers, radius):
    """Pixel-erase `item`. None if untouched, else its replacement items.

    Freehand strokes, lines and unfilled shape outlines are cut; filled
    shapes and text are removed whole when touched.
    """
    if not any(item_hit(item, x, y, radius) for x, y in centers):
        return None
    if isinstance(item, Stroke):
        return erase_from_stroke(item, centers, radius)
    if isinstance(item, Line):
        return _erase_from_line(item, centers, radius)
    if isinstance(item, Shape) and item.fill == "none":
        return _erase_from_outline(item, centers, radius)
    return []


class Page:
    """One infinite canvas: items, view transform and undo history.

    History actions:
      ("add", item)
      ("erase", [(index, item), ...])   in removal order
      ("clear", [item, ...])
      ("replace", items_before, items_after)   pixel eraser, text edits
    """

    def __init__(self, title="Page 1", items=None, view=(0.0, 0.0, 1.0)):
        self.title = title
        self.items = list(items or [])
        self.offset_x, self.offset_y, self.scale = view
        self.undo_stack = []
        self.redo_stack = []
        self.version = 0  # bumped on every item-list change (render cache key)

    def _changed(self):
        self.version += 1

    def push(self, action):
        self.undo_stack.append(action)
        self.redo_stack.clear()
        self._changed()

    def add_item(self, item):
        self.items.append(item)
        self.push(("add", item))

    def remove_item(self, item):
        """Remove without recording history; returns the index it had."""
        index = self.items.index(item)
        del self.items[index]
        self._changed()
        return index

    def insert_item(self, index, item):
        """Put an item back at `index` without recording history."""
        self.items.insert(index, item)
        self._changed()

    def replace_item(self, index, pieces):
        """Swap one item for its replacement pieces, without recording history."""
        self.items[index:index + 1] = pieces
        self._changed()

    def clear(self):
        if not self.items:
            return False
        old = self.items
        self.items = []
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
            self.items.remove(payload)
        elif kind == "erase":
            for index, stroke in reversed(payload):
                self.items.insert(index, stroke)
        elif kind == "clear":
            self.items = list(payload)
        elif kind == "replace":
            self.items = list(action[1])
        self.redo_stack.append(action)
        self._changed()
        return True

    def redo(self):
        if not self.redo_stack:
            return False
        action = self.redo_stack.pop()
        kind, payload = action[0], action[1]
        if kind == "add":
            self.items.append(payload)
        elif kind == "erase":
            for _index, stroke in payload:
                self.items.remove(stroke)
        elif kind == "clear":
            self.items = []
        elif kind == "replace":
            self.items = list(action[2])
        self.undo_stack.append(action)
        self._changed()
        return True
