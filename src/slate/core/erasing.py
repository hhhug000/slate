"""Hit testing, and cutting items apart for the pixel eraser.

All coordinates are world units. An eraser is a circle (x, y, radius); a
fast swipe is passed as several circle centres at once.
"""

import math

from slate.core.model import ImageItem, Line, Shape, Stroke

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
    if isinstance(item, ImageItem) or not any(item_hit(item, x, y, radius) for x, y in centers):
        return None
    if isinstance(item, Stroke):
        return erase_from_stroke(item, centers, radius)
    if isinstance(item, Line):
        return _erase_from_line(item, centers, radius)
    if isinstance(item, Shape) and item.fill == "none":
        return _erase_from_outline(item, centers, radius)
    return []
