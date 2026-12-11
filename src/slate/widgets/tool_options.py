"""Tool options bar: per-tool settings that slide up above the floating toolbar.

It appears when a tool button is clicked and hides again when the user
clicks or taps anywhere else (see SlateWindow._on_any_press).
"""

import math

from gi.repository import GLib, Gtk

from slate.constants import COLORS, PALETTE_COLUMNS
from slate.tools import (HIGHLIGHTER, LINE, MAX_ERASER_RADIUS, MIN_ERASER_RADIUS, PEN, PIXEL_ERASER, SELECT, SHAPE,
                         STROKE_ERASER, TEXT)

# tool (or "color" for the color dot) -> stack page
# The laser has no options. The highlighter's are its colors.
PAGES = {"color": "color", HIGHLIGHTER: "color", SELECT: "select", PEN: "pen", STROKE_ERASER: "eraser", PIXEL_ERASER: "eraser", LINE: "line", SHAPE: "shape", TEXT: "text"}
ERASER_PREVIEW = 44


def _radio(action, target, tooltip, **kwargs):
    btn = Gtk.ToggleButton(tooltip_text=tooltip, focus_on_click=False, css_classes=["flat"], **kwargs)
    btn.set_action_name(action)
    btn.set_action_target_value(GLib.Variant("s", target))
    return btn


def _check(action, tooltip, **kwargs):
    """Toggle bound to a boolean stateful action."""
    return Gtk.ToggleButton(tooltip_text=tooltip, focus_on_click=False, css_classes=["flat"],
                            action_name=action, **kwargs)


def _row(*widgets):
    box = Gtk.Box(spacing=2)
    for widget in widgets:
        box.append(widget)
    return box


def _separator():
    return Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)


class ToolOptions(Gtk.Revealer):
    def __init__(self, tools):
        super().__init__(
            transition_type=Gtk.RevealerTransitionType.SLIDE_UP,
            transition_duration=160,
            reveal_child=False,
            halign=Gtk.Align.CENTER,
        )
        self.tools = tools
        self.current = None  # tool whose options are showing

        self.stack = Gtk.Stack(hhomogeneous=False, vhomogeneous=False, interpolate_size=True,
                               transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.stack.add_named(_row(
            _check("win.pressure", "Line width follows pen pressure", label="Pressure"),
            _check("win.snap", "Hold still at the end of a drawing to tidy it", label="Snap shapes"),
        ), "pen")
        palette = Gtk.Grid(row_spacing=2, column_spacing=2)
        for index, (key, (label, _rgb, _hex)) in enumerate(COLORS.items()):
            swatch = Gtk.Box(css_classes=["swatch", f"swatch-{key}"], valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER)
            palette.attach(_radio("win.color", key, label, child=swatch),
                           index % PALETTE_COLUMNS, index // PALETTE_COLUMNS, 1, 1)
        self.stack.add_named(palette, "color")
        self.stack.add_named(_row(Gtk.Button(label="Select all", action_name="win.select-all",
                                             focus_on_click=False, css_classes=["flat"])), "select")
        self.stack.add_named(self._eraser_page(), "eraser")
        self.stack.add_named(_row(
            _radio("win.arrow", "none", "No arrowhead", icon_name="slate-arrow-none-symbolic"),
            _radio("win.arrow", "end", "Arrow", icon_name="slate-arrow-end-symbolic"),
            _radio("win.arrow", "both", "Double arrow", icon_name="slate-arrow-both-symbolic"),
            _separator(),
            _check("win.dashed", "Dashed line", icon_name="slate-dashed-symbolic"),
        ), "line")
        self.stack.add_named(_row(
            _radio("win.shape", "rect", "Rectangle (Shift: square)", icon_name="slate-rect-symbolic"),
            _radio("win.shape", "ellipse", "Ellipse (Shift: circle)", icon_name="slate-ellipse-symbolic"),
            _radio("win.shape", "triangle", "Triangle", icon_name="slate-triangle-symbolic"),
            _separator(),
            _radio("win.fill", "none", "No fill", icon_name="slate-fill-none-symbolic"),
            _radio("win.fill", "tint", "Light fill", icon_name="slate-fill-tint-symbolic"),
            _radio("win.fill", "solid", "Solid fill", icon_name="slate-fill-solid-symbolic"),
        ), "shape")
        sizes = []
        for key, label, markup in (("small", "Small text", "<span size='small'>A</span>"),
                                   ("medium", "Medium text", "A"),
                                   ("large", "Large text", "<span size='x-large'>A</span>")):
            child = Gtk.Label(use_markup=True, label=markup)
            sizes.append(_radio("win.text-size", key, label, child=child))
        self.stack.add_named(_row(*sizes), "text")

        bar = Gtk.Box(css_classes=["floating-toolbar"])
        bar.append(self.stack)
        self.set_child(bar)

    def _eraser_page(self):
        lower, upper = MIN_ERASER_RADIUS, MAX_ERASER_RADIUS
        self.eraser_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, lower, upper, 1.0)
        self.eraser_scale.set_draw_value(False)
        self.eraser_scale.set_size_request(150, -1)
        self.eraser_scale.set_valign(Gtk.Align.CENTER)
        self.eraser_scale.set_value(self.tools.eraser_radius)
        self.eraser_scale.set_tooltip_text("Eraser size")
        self.eraser_scale.connect("value-changed", self._on_eraser_size)
        self.eraser_preview = Gtk.DrawingArea(content_width=ERASER_PREVIEW, content_height=ERASER_PREVIEW)
        self.eraser_preview.set_draw_func(self._draw_eraser_preview)
        label = Gtk.Label(label="Size", css_classes=["dim-label"], margin_start=6)
        return _row(label, self.eraser_scale, self.eraser_preview)

    def _on_eraser_size(self, scale):
        self.tools.eraser_radius = scale.get_value()
        self.eraser_preview.queue_draw()

    def _draw_eraser_preview(self, _area, cr, width, height):
        radius = min(self.tools.eraser_radius, min(width, height) / 2.0 - 1.0)
        cr.arc(width / 2.0, height / 2.0, radius, 0, 2 * math.pi)
        cr.set_source_rgba(0.5, 0.5, 0.5, 0.9)
        cr.set_line_width(1.2)
        cr.stroke()

    def show_for(self, tool):
        self.stack.set_visible_child_name(PAGES[tool])
        self.current = tool
        self.set_reveal_child(True)

    def hide_options(self):
        self.current = None
        self.set_reveal_child(False)

    @property
    def shown(self):
        return self.get_reveal_child()
