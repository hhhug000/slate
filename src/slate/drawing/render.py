"""Cairo rendering of canvas items and the infinite dot grid."""

import math

import cairo
from gi.repository import Pango, PangoCairo

from slate.constants import GRID_DOT, GRID_MIN_PX, GRID_WORLD_SPACING, HIGHLIGHT_MAX_ALPHA, WIDTH_TOLERANCE
from slate.drawing.media import surfaces
from slate.core.model import ImageItem, Line, Shape, Stroke, TextItem

TEXT_FONT = "Sans"
TINT_ALPHA = 0.22  # fill opacity for "tint" shapes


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
        if a <= HIGHLIGHT_MAX_ALPHA:
            cr.set_operator(cairo.Operator.MULTIPLY)  # dark ink and text stay dark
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


def draw_image(cr, item, full_detail=False):
    level = 0
    if not full_detail:
        # Decode no larger than needed for the pixels it covers right now.
        on_screen = math.hypot(*cr.user_to_device_distance(item.width, 0))
        while level < 5 and item.pixel_width >> (level + 1) >= on_screen:
            level += 1
    surface = surfaces.get(item.source, level)
    cr.save()
    cr.rectangle(item.x, item.y, item.width, item.height)
    if surface is None:  # missing or unreadable
        cr.set_source_rgba(0.5, 0.5, 0.5, 0.25)
        cr.fill()
    else:
        cr.clip()
        cr.translate(item.x, item.y)
        cr.scale(item.width / surface.get_width(), item.height / surface.get_height())
        cr.set_source_surface(surface, 0, 0)
        cr.get_source().set_extend(cairo.Extend.PAD)
        cr.paint()
    cr.restore()


def draw_item(cr, item, scale=1.0, full_detail=False):
    """Render any canvas item. Expects round caps/joins on `cr`."""
    if isinstance(item, ImageItem):
        draw_image(cr, item, full_detail)
    elif isinstance(item, Stroke):
        draw_stroke(cr, item, scale)
    elif isinstance(item, Line):
        draw_line(cr, item)
    elif isinstance(item, Shape):
        draw_shape(cr, item)
    elif isinstance(item, TextItem):
        draw_text(cr, item)


def _arrowhead(cr, tip_x, tip_y, from_x, from_y, length):
    angle = math.atan2(tip_y - from_y, tip_x - from_x)
    spread = 0.42  # radians either side of the shaft
    cr.move_to(tip_x, tip_y)
    cr.line_to(tip_x - length * math.cos(angle - spread), tip_y - length * math.sin(angle - spread))
    cr.line_to(tip_x - length * math.cos(angle + spread), tip_y - length * math.sin(angle + spread))
    cr.close_path()
    cr.fill()


def draw_line(cr, line):
    r, g, b, a = line.color
    cr.set_source_rgba(r, g, b, a)
    x0, y0, x1, y1 = line.x0, line.y0, line.x1, line.y1
    length = math.hypot(x1 - x0, y1 - y0)
    # Stop the shaft short of arrow tips so its round cap stays hidden.
    if length > 0:
        ux, uy = (x1 - x0) / length, (y1 - y0) / length
        inset = line.head * 0.7
        if line.arrow_end and length > inset:
            x1, y1 = x1 - ux * inset, y1 - uy * inset
        if line.arrow_start and length > inset:
            x0, y0 = x0 + ux * inset, y0 + uy * inset
    cr.set_line_width(line.width)
    if line.dashed:
        cr.set_dash([line.width * 2.5 + 4.0, line.width * 2.0 + 4.0])
    cr.move_to(x0, y0)
    cr.line_to(x1, y1)
    cr.stroke()
    cr.set_dash([])
    if line.arrow_end:
        _arrowhead(cr, line.x1, line.y1, line.x0, line.y0, line.head)
    if line.arrow_start:
        _arrowhead(cr, line.x0, line.y0, line.x1, line.y1, line.head)


def shape_path(cr, shape):
    pts = shape.outline()
    cr.move_to(*pts[0])
    for x, y in pts[1:]:
        cr.line_to(x, y)
    cr.close_path()


def draw_shape(cr, shape):
    r, g, b, a = shape.color
    if shape.fill != "none":
        shape_path(cr, shape)
        cr.set_source_rgba(r, g, b, a * (TINT_ALPHA if shape.fill == "tint" else 1.0))
        cr.fill()
    shape_path(cr, shape)
    cr.set_source_rgba(r, g, b, a)
    cr.set_line_width(shape.width)
    cr.stroke()


def _font(size):
    desc = Pango.FontDescription.from_string(TEXT_FONT)
    desc.set_absolute_size(size * Pango.SCALE)
    return desc


def _logical_size(layout):
    _ink, logical = layout.get_extents()
    return logical.width / Pango.SCALE, logical.height / Pango.SCALE


def measure_text(text, size):
    """(width, height) of `text` at font `size`, in the same (world) units."""
    context = PangoCairo.FontMap.get_default().create_context()
    layout = Pango.Layout.new(context)
    layout.set_font_description(_font(size))
    layout.set_text(text or " ", -1)
    return _logical_size(layout)


def text_layout(cr, item):
    """Cached Pango layout for a TextItem, updated for this cairo context."""
    layout = item._layout
    if layout is None:
        layout = PangoCairo.create_layout(cr)
        layout.set_font_description(_font(item.size))
        layout.set_text(item.text or " ", -1)
        item._layout = layout
        width, height = _logical_size(layout)
        if (width, height) != (item.width, item.height):
            item.set_extents(width, height)  # fonts differ between machines
    else:
        PangoCairo.update_layout(cr, layout)
    return layout


def draw_text(cr, item):
    r, g, b, a = item.color
    layout = text_layout(cr, item)
    cr.set_source_rgba(r, g, b, a)
    cr.move_to(item.x, item.y)
    PangoCairo.show_layout(cr, layout)
