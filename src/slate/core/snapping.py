"""Recognize a rough freehand drawing as a clean shape. No GTK imports.

Works on screen-pixel points so the tolerances mean the same at any zoom.
"""

import math

MIN_SIZE = 40.0  # smaller drawings (handwriting) are left alone
SAMPLES = 96
AXIS_SNAP = math.radians(5)  # lines this close to level/upright become exact
AXIS_ALIGNED = math.radians(12)  # polygon edges counted as level/upright


def _dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _segment_distance(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = dx * dx + dy * dy
    t = 0.0 if length == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length))
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def resample(points, count=SAMPLES):
    """`count` points evenly spaced along the path."""
    lengths = [0.0]
    for a, b in zip(points, points[1:]):
        lengths.append(lengths[-1] + _dist(a, b))
    total, out, i = lengths[-1], [], 0
    for n in range(count):
        target = total * n / (count - 1)
        while i < len(points) - 2 and lengths[i + 1] < target:
            i += 1
        span = lengths[i + 1] - lengths[i]
        t = 0.0 if span == 0 else (target - lengths[i]) / span
        a, b = points[i], points[i + 1]
        out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
    return out


def _simplify(points, tolerance):
    """Ramer-Douglas-Peucker."""
    if len(points) < 3:
        return list(points)
    worst, index = max((_segment_distance(p, points[0], points[-1]), i) for i, p in enumerate(points[1:-1], 1))
    if worst <= tolerance:
        return [points[0], points[-1]]
    return _simplify(points[:index + 1], tolerance)[:-1] + _simplify(points[index:], tolerance)


def _corners(loop, size):
    """Vertices of a closed outline."""
    cx = sum(x for x, _ in loop) / len(loop)
    cy = sum(y for _, y in loop) / len(loop)
    start = max(range(len(loop)), key=lambda i: _dist(loop[i], (cx, cy)))  # surely a corner
    ring = loop[start:] + loop[:start]
    far = max(range(len(ring)), key=lambda i: _dist(ring[i], ring[0]))
    tolerance = 0.06 * size
    corners = _simplify(ring[:far + 1], tolerance)[:-1] + _simplify(ring[far:] + ring[:1], tolerance)[:-1]
    # Drop doubled points and ones that barely bend the outline.
    changed = True
    while changed and len(corners) > 3:
        changed = False
        for i, point in enumerate(corners):
            before, after = corners[i - 1], corners[(i + 1) % len(corners)]
            a = math.atan2(before[1] - point[1], before[0] - point[0])
            b = math.atan2(after[1] - point[1], after[0] - point[0])
            angle = abs((a - b + math.pi) % (2 * math.pi) - math.pi)
            if _dist(point, after) < 0.1 * size or angle > math.radians(155):
                del corners[i]
                changed = True
                break
    return corners


def _level_or_upright(a, b):
    angle = math.atan2(abs(b[1] - a[1]), abs(b[0] - a[0]))
    return angle <= AXIS_ALIGNED or angle >= math.pi / 2 - AXIS_ALIGNED


def _box(points, square_within=0.12):
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
    w, h = x1 - x0, y1 - y0
    if abs(w - h) <= square_within * max(w, h):  # nearly square or circular: make it so
        side, cx, cy = (w + h) / 2, (x0 + x1) / 2, (y0 + y1) / 2
        x0, y0, x1, y1 = cx - side / 2, cy - side / 2, cx + side / 2, cy + side / 2
    return x0, y0, x1, y1


def recognize(points):
    """(kind, data) or None if it doesn't look like a shape.

    ("line", (start, end))
    ("rect" | "ellipse" | "triangle", (x0, y0, x1, y1))   level shapes
    ("polygon", [vertices])   any other triangle or four-sided figure
    """
    if len(points) < 3:
        return None
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    size = math.hypot(max(xs) - min(xs), max(ys) - min(ys))
    if size < MIN_SIZE:
        return None
    path = resample(points)
    length = sum(_dist(a, b) for a, b in zip(path, path[1:]))
    start, end = path[0], path[-1]
    chord = _dist(start, end)

    if chord > 0 and length / chord < 1.15:
        if max(_segment_distance(p, start, end) for p in path) <= max(5.0, 0.07 * chord):
            angle = math.atan2(end[1] - start[1], end[0] - start[0])
            nearest = round(angle / (math.pi / 2)) * (math.pi / 2)
            if abs(angle - nearest) <= AXIS_SNAP:
                end = (start[0] + chord * math.cos(nearest), start[1] + chord * math.sin(nearest))
            return "line", (start, end)
        return None

    if chord > 0.25 * size or length < 1.8 * size:
        return None  # an open curve

    x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
    rx, ry = (x1 - x0) / 2, (y1 - y0) / 2
    if min(rx, ry) < 0.12 * max(rx, ry):
        return None  # a flat back-and-forth scribble
    off_ellipse = sum(abs(math.hypot((x - x0 - rx) / rx, (y - y0 - ry) / ry) - 1) for x, y in path) / len(path)
    if off_ellipse < 0.08:
        return "ellipse", _box(path)

    corners = _corners(path, size)
    if len(corners) not in (3, 4):
        return None
    edges = list(zip(corners, corners[1:] + corners[:1]))
    if sum(min(_segment_distance(p, a, b) for a, b in edges) for p in path) / len(path) > 0.03 * size:
        return None
    if len(corners) == 4 and all(_level_or_upright(a, b) for a, b in edges):
        return "rect", _box(corners)
    if len(corners) == 3:
        apex, left, right = sorted(corners, key=lambda p: p[1])
        left, right = sorted((left, right))
        width = right[0] - left[0]
        level = abs(right[1] - left[1]) <= math.tan(AXIS_ALIGNED) * width
        if level and width > 0 and abs(apex[0] - (left[0] + right[0]) / 2) <= 0.15 * width:
            return "triangle", _box(corners, square_within=0.0)
    return "polygon", corners
