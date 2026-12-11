"""Bottom-right navigator: a minimap above a small zoom toolbar."""

import cairo
from gi.repository import GLib, Gtk

from slate.constants import BACKGROUND
from slate.drawing.render import draw_item
from slate.widgets import keys

MAP_WIDTH, MAP_HEIGHT = 200, 130
MAP_PADDING = 8.0
REFRESH_MS = 80  # coalesce redraws while panning or erasing


def union(a, b):
    if a is None:
        return b
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def content_bounds(items):
    if not items:
        return None
    return (min(i.min_x for i in items), min(i.min_y for i in items),
            max(i.max_x for i in items), max(i.max_y for i in items))


def fit(bounds, width=MAP_WIDTH, height=MAP_HEIGHT, padding=MAP_PADDING):
    """(scale, dx, dy) mapping world -> map so `bounds` is centered and fits."""
    x0, y0, x1, y1 = bounds
    scale = min((width - 2 * padding) / max(x1 - x0, 1e-6), (height - 2 * padding) / max(y1 - y0, 1e-6))
    return scale, width / 2.0 - scale * (x0 + x1) / 2.0, height / 2.0 - scale * (y0 + y1) / 2.0


class Minimap(Gtk.DrawingArea):
    """Overview of everything visible, with a box showing the current view.

    The world-to-map transform is frozen while dragging; otherwise moving the
    view would rescale the map under the pointer and run away.
    """

    def __init__(self, get_canvas):
        super().__init__(content_width=MAP_WIDTH, content_height=MAP_HEIGHT,
                         overflow=Gtk.Overflow.HIDDEN, css_classes=["minimap"],
                         tooltip_text="Click or drag to move around")
        self.get_canvas = get_canvas
        self._frozen = None  # transform in use during a drag
        self._content = None  # (key, surface, transform) of the rendered items
        self.set_draw_func(self._draw)
        self.set_cursor_from_name("pointer")

        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", lambda _g, x, y: self.pen_drag(x, y))
        drag.connect("drag-update", self._on_drag_update)
        drag.connect("drag-end", lambda *_: self.pen_release())
        self.add_controller(drag)

    def _on_drag_update(self, gesture, dx, dy):
        _ok, x, y = gesture.get_start_point()
        self.pen_drag(x + dx, y + dy)

    def transform(self, canvas):
        view = canvas.visible_world_rect()
        return fit(union(content_bounds(canvas.page.visible_items()), view))

    def pen_drag(self, x, y):
        """Center the view on map position (x, y). Used by mouse and pen."""
        canvas = self.get_canvas()
        if canvas is None:
            return
        if self._frozen is None:
            self._frozen = self.transform(canvas)
        scale, dx, dy = self._frozen
        canvas.center_on((x - dx) / scale, (y - dy) / scale)
        self.queue_draw()

    def pen_release(self):
        self._frozen = None
        self.queue_draw()

    def _content_surface(self, page):
        """Items rendered once per page change, then reused while panning."""
        key = (id(page), page.version)
        if self._content is None or self._content[0] != key:
            items = page.visible_items()
            surface = transform = None
            if items:
                transform = fit(content_bounds(items))
                scale, dx, dy = transform
                surface = cairo.ImageSurface(cairo.Format.ARGB32, MAP_WIDTH * 2, MAP_HEIGHT * 2)
                cr = cairo.Context(surface)
                cr.scale(2, 2)  # supersample so rescaling stays crisp
                cr.translate(dx, dy)
                cr.scale(scale, scale)
                cr.set_line_cap(cairo.LineCap.ROUND)
                cr.set_line_join(cairo.LineJoin.ROUND)
                for item in items:
                    draw_item(cr, item, scale)
            self._content = (key, surface, transform)
        return self._content[1], self._content[2]

    def _draw(self, _area, cr, width, height):
        cr.set_source_rgb(*BACKGROUND)
        cr.paint()
        canvas = self.get_canvas()
        if canvas is None:
            return
        scale, dx, dy = self._frozen or self.transform(canvas)
        surface, drawn = self._content_surface(canvas.page)
        if surface is not None:
            drawn_scale, drawn_dx, drawn_dy = drawn
            ratio = scale / drawn_scale
            cr.save()
            cr.translate(dx - drawn_dx * ratio, dy - drawn_dy * ratio)
            cr.scale(ratio / 2, ratio / 2)
            cr.set_source_surface(surface, 0, 0)
            cr.paint()
            cr.restore()
        x0, y0, x1, y1 = canvas.visible_world_rect()
        cr.rectangle(x0 * scale + dx, y0 * scale + dy, (x1 - x0) * scale, (y1 - y0) * scale)
        cr.set_source_rgba(0.21, 0.52, 0.89, 0.12)
        cr.fill_preserve()
        cr.set_source_rgba(0.21, 0.52, 0.89, 0.95)
        cr.set_line_width(1.5)
        cr.stroke()


class Navigator(Gtk.Box):
    def __init__(self, get_canvas, settings):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8, halign=Gtk.Align.END,
                         valign=Gtk.Align.END, margin_end=16, margin_bottom=16)
        self.settings = settings
        self.get_canvas = get_canvas
        self._source = None

        self.minimap = Minimap(get_canvas)
        self.map_frame = Gtk.Box(css_classes=["floating-toolbar"], halign=Gtk.Align.END)
        self.map_frame.append(self.minimap)
        self.append(self.map_frame)

        bar = Gtk.Box(spacing=2, css_classes=["floating-toolbar"], halign=Gtk.Align.END)

        def button(tip, action, **kwargs):
            btn = Gtk.Button(action_name=action, focus_on_click=False, css_classes=["flat"], **kwargs)
            keys.hint(btn, tip, action)
            bar.append(btn)
            return btn

        button("Zoom out", "win.zoom-out", icon_name="zoom-out-symbolic")
        self.level = button("Reset to 100%", "win.zoom-100", label="100%", width_request=64)
        self.zoom_in = button("Zoom in", "win.zoom-in", icon_name="zoom-in-symbolic")
        bar.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))
        self.map_toggle = Gtk.ToggleButton(icon_name="view-grid-symbolic", tooltip_text="Show or hide the minimap",
                                           focus_on_click=False, css_classes=["flat"])
        self.map_toggle.connect("toggled", self._on_map_toggled)
        bar.append(self.map_toggle)
        self.append(bar)
        self.show_minimap(settings["show_minimap"])

    def show_minimap(self, shown):
        self.map_toggle.set_active(shown)
        self.map_frame.set_visible(shown)

    def _on_map_toggled(self, button):
        self.settings["show_minimap"] = button.get_active()
        self.map_frame.set_visible(button.get_active())

    def refresh(self):
        """Update soon; many calls in a row become one redraw."""
        if self._source is None:
            self._source = GLib.timeout_add(REFRESH_MS, self._refresh_now)

    def _refresh_now(self):
        self._source = None
        canvas = self.get_canvas()
        if canvas is not None:
            self.level.set_label(f"{round(canvas.page.scale * 100)}%")
        self.minimap.queue_draw()
        return GLib.SOURCE_REMOVE
