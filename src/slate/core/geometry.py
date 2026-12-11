"""Geometry for selecting, moving and resizing items. No GTK imports."""

from slate.core.erasing import item_hit
from slate.core.model import ImageItem, Line, Shape, Stroke, TextItem


def bounds(items):
    return (min(i.min_x for i in items), min(i.min_y for i in items),
            max(i.max_x for i in items), max(i.max_y for i in items))


def point_in_polygon(x, y, polygon):
    inside = False
    for (ax, ay), (bx, by) in zip(polygon, polygon[1:] + polygon[:1]):
        if (ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay):
            inside = not inside
    return inside


def _sample_points(item):
    if isinstance(item, Stroke):
        return [(x, y) for x, y, _w in item.points]
    if isinstance(item, Line):
        return [(item.x0 + (item.x1 - item.x0) * i / 8, item.y0 + (item.y1 - item.y0) * i / 8) for i in range(9)]
    if isinstance(item, Shape):
        return item.outline(24)
    return [(item.min_x + (item.max_x - item.min_x) * i / 2, item.min_y + (item.max_y - item.min_y) * j / 2)
            for i in range(3) for j in range(3)]


def items_in_lasso(items, polygon):
    """Items with more than half of their sample points inside the loop."""
    if len(polygon) < 3:
        return []
    chosen = []
    for item in items:
        points = _sample_points(item)
        if 2 * sum(point_in_polygon(x, y, polygon) for x, y in points) > len(points):
            chosen.append(item)
    return chosen


def topmost_at(items, x, y, radius):
    return next((item for item in reversed(items) if item_hit(item, x, y, radius)), None)


def transform_item(item, factor=1.0, origin=(0.0, 0.0), dx=0.0, dy=0.0):
    """A copy of `item` scaled by `factor` about `origin`, then moved."""
    ox, oy = origin

    def fx(x):
        return ox + (x - ox) * factor + dx

    def fy(y):
        return oy + (y - oy) * factor + dy

    if isinstance(item, Stroke):
        return Stroke(item.color, [(fx(x), fy(y), w * factor) for x, y, w in item.points])
    if isinstance(item, Line):
        return Line(item.color, fx(item.x0), fy(item.y0), fx(item.x1), fy(item.y1), item.width * factor,
                    item.arrow_start, item.arrow_end, item.dashed, item.head * factor)
    if isinstance(item, Shape):
        return Shape(item.kind, item.color, fx(item.x0), fy(item.y0), fx(item.x1), fy(item.y1),
                     item.width * factor, item.fill)
    if isinstance(item, TextItem):
        return TextItem(item.color, fx(item.x), fy(item.y), item.text, item.size * factor,
                        item.width * factor, item.height * factor)
    if isinstance(item, ImageItem):
        return ImageItem(item.source, fx(item.x), fy(item.y), item.width * factor, item.height * factor,
                         item.pixel_width, item.pixel_height, item.paper)
    raise TypeError(f"cannot transform {type(item).__name__}")
