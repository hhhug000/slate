"""Cairo rendering of strokes and the infinite dot grid."""

import math

from slate.constants import GRID_DOT, GRID_MIN_PX, GRID_WORLD_SPACING, WIDTH_TOLERANCE


def draw_stroke(cr, stroke, scale=1.0):
    """Render a variable-width stroke as smooth quadratic curves.

    The path runs through the midpoints of consecutive input points with
    each input point as the control point, turning dense stylus samples into
    a smooth curve. A new sub-path starts only when the width drifts by more
    than WIDTH_TOLERANCE, which keeps cairo stroke() calls low. Translucent
    (tilted) strokes are composited as one layer so overlapping round caps
    do not create darker beads. Expects round caps/joins on `cr`.
    """
    pts = stroke.points_for_scale(scale)
    r, g, b, a = stroke.color
    screen_extent = max(stroke.max_x - stroke.min_x, stroke.max_y - stroke.min_y) * scale
    translucent = a < 0.999 and screen_extent > 6.0
    if translucent:
        cr.save()
        cr.rectangle(stroke.min_x, stroke.min_y, stroke.max_x - stroke.min_x, stroke.max_y - stroke.min_y)
        cr.clip()
        cr.push_group()
        cr.set_source_rgb(r, g, b)
    else:
        cr.set_source_rgba(r, g, b, a)

    n = len(pts)
    if n == 1:
        x, y, w = pts[0]
        cr.arc(x, y, w / 2.0, 0, 2 * math.pi)
        cr.fill()
    elif n == 2:
        (x0, y0, w0), (x1, y1, w1) = pts
        cr.set_line_width((w0 + w1) / 2.0)
        cr.move_to(x0, y0)
        cr.line_to(x1, y1)
        cr.stroke()
    else:
        x0, y0, path_w = pts[0]
        x1, y1, _ = pts[1]
        cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
        cr.move_to(x0, y0)
        cr.line_to(cx, cy)
        for i in range(1, n - 1):
            x, y, w = pts[i]
            nx, ny, _ = pts[i + 1]
            if abs(w - path_w) > path_w * WIDTH_TOLERANCE:
                cr.set_line_width(path_w)
                cr.stroke()
                cr.move_to(cx, cy)
                path_w = w
            ex, ey = (x + nx) / 2.0, (y + ny) / 2.0
            # quadratic (cx,cy)->(x,y)->(ex,ey) expressed as a cubic
            cr.curve_to(
                cx + (x - cx) * (2.0 / 3.0),
                cy + (y - cy) * (2.0 / 3.0),
                ex + (x - ex) * (2.0 / 3.0),
                ey + (y - ey) * (2.0 / 3.0),
                ex,
                ey,
            )
            cx, cy = ex, ey
        lx, ly, lw = pts[-1]
        if abs(lw - path_w) > path_w * WIDTH_TOLERANCE:
            cr.set_line_width(path_w)
            cr.stroke()
            cr.move_to(cx, cy)
            path_w = lw
        cr.line_to(lx, ly)
        cr.set_line_width(path_w)
        cr.stroke()

    if translucent:
        cr.pop_group_to_source()
        cr.paint_with_alpha(a)
        cr.restore()


def draw_dot_grid(cr, width, height, offset_x, offset_y, scale):
    """Dot grid in screen space at a world-aligned spacing.

    Spacing doubles/halves by powers of two while zooming so on-screen
    density stays between GRID_MIN_PX and 4 * GRID_MIN_PX.
    """
    spacing_world = GRID_WORLD_SPACING
    spacing = spacing_world * scale
    while spacing < GRID_MIN_PX:
        spacing_world *= 2.0
        spacing = spacing_world * scale
    while spacing >= GRID_MIN_PX * 4.0:
        spacing_world /= 2.0
        spacing = spacing_world * scale
    start_x = offset_x % spacing
    start_y = offset_y % spacing
    dot = 1.6 if spacing > GRID_MIN_PX * 2 else 1.2
    half = dot / 2.0
    cr.set_source_rgba(*GRID_DOT)
    y = start_y
    while y < height:
        x = start_x
        while x < width:
            cr.rectangle(x - half, y - half, dot, dot)
            x += spacing
        y += spacing
    cr.fill()
