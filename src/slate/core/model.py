"""The things that can be on a canvas.

Item types (all in world coordinates, all with an axis-aligned bounding
box min_x/min_y/max_x/max_y used for culling and hit testing):

  Stroke    freehand ink with per-point width
  Line      straight line, optional arrowheads and dashes
  Shape     rectangle / ellipse / triangle, optional fill
  TextItem  a block of text (measured by the renderer)
  ImageItem a pasted picture or an imported PDF page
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


class ImageItem(Item):
    """A picture with its top-left corner at (x, y).

    `source` (images.ImageSource) is shared between copies. `paper` marks an
    imported PDF page. Erasers leave images alone; remove them by selecting.
    """

    __slots__ = ("source", "x", "y", "width", "height", "pixel_width", "pixel_height", "paper",
                 "min_x", "min_y", "max_x", "max_y")

    def __init__(self, source, x, y, width, height, pixel_width, pixel_height, paper=False):
        self.source = source
        self.x, self.y = x, y
        self.width, self.height = width, height
        self.pixel_width, self.pixel_height = pixel_width, pixel_height
        self.paper = paper
        self.min_x, self.min_y = x, y
        self.max_x, self.max_y = x + width, y + height
