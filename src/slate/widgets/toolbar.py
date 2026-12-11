"""Floating drawing toolbar shown at the bottom center of the canvas."""

import math

from gi.repository import GLib, Gtk

from slate.constants import BACKGROUND, COLORS, HIGHLIGHT_WIDTH_FACTOR, MAX_WIDTH, MIN_WIDTH
from slate.widgets import keys

TOOLS = (  # (tool, icon, tooltip, extra note)
    ("select", "slate-select-symbolic", "Select and move", None),
    ("pen", "document-edit-symbolic", "Pen", None),
    ("highlighter", "slate-highlighter-symbolic", "Highlighter", None),
    ("laser", "slate-laser-symbolic", "Laser pointer", None),
    ("line", "slate-line-symbolic", "Line", "Shift snaps the angle"),
    ("shape", "slate-shape-symbolic", "Shape", None),
    ("text", "slate-text-symbolic", "Text", None),
    ("eraser", "slate-eraser-stroke-symbolic", "Stroke Eraser: removes whole items", None),
    ("pixel-eraser", "slate-eraser-pixel-symbolic", "Pixel Eraser: erases only where it touches", None),
)
PREVIEW_SIZE = 28


class FloatingToolbar(Gtk.Box):
    """Tools, color dot and thickness slider.

    `on_tool_clicked(name)` runs on every click, including the active tool or
    "color", to open the matching options.
    """

    def __init__(self, tools, on_tool_clicked=None):
        super().__init__(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=6,
            halign=Gtk.Align.CENTER,
            css_classes=["floating-toolbar"],
        )
        self.tools = tools
        self.tool_buttons = []

        group = Gtk.Box(spacing=2)
        for key, icon, tip, note in TOOLS:
            btn = self._toggle("win.tool", key, tip, icon_name=icon)
            keys.hint(btn, tip, f"win.tool::{key}", note)
            if on_tool_clicked is not None:
                btn.connect("clicked", lambda _b, tool=key: on_tool_clicked(tool))
            self.tool_buttons.append(btn)
            group.append(btn)
        self.append(group)
        self.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))

        # A single dot showing the current color; the choices are in the options bar.
        self.color_dot = Gtk.Box(valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER)
        self.color_button = Gtk.Button(child=self.color_dot, focus_on_click=False, css_classes=["flat"])
        if on_tool_clicked is not None:
            self.color_button.connect("clicked", lambda _b: on_tool_clicked("color"))
        self.append(self.color_button)
        self.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))

        # Logarithmic slider: fine control for thin lines, still reaches thick.
        self.scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0.0, 1.0, 0.01)
        self.scale.set_draw_value(False)
        self.scale.set_size_request(150, -1)
        self.scale.set_valign(Gtk.Align.CENTER)
        self.scale.set_value(width_to_slider(tools.base_width))
        self.scale.connect("value-changed", self._on_scale_changed)
        self.append(self.scale)

        self.preview = Gtk.DrawingArea(content_width=PREVIEW_SIZE, content_height=PREVIEW_SIZE, valign=Gtk.Align.CENTER)
        self.preview.set_draw_func(self._draw_preview)
        self.append(self.preview)
        self.update_tooltip()
        self.refresh()

    @staticmethod
    def _toggle(action, target, tooltip, **kwargs):
        btn = Gtk.ToggleButton(tooltip_text=tooltip, focus_on_click=False, css_classes=["flat"], **kwargs)
        btn.set_action_name(action)
        btn.set_action_target_value(GLib.Variant("s", target))
        return btn

    def is_tool_button(self, widget):
        """True if `widget` is (inside) a button that opens an options bar."""
        buttons = (*self.tool_buttons, self.color_button)
        return any(widget is btn or widget.is_ancestor(btn) for btn in buttons)

    def set_width(self, width):
        """Programmatic change (keyboard shortcuts); clamps to the range."""
        self.scale.set_value(width_to_slider(width))

    def refresh(self):
        """Update the color dot and preview after a color change."""
        key = self.tools.color_key
        self.color_dot.set_css_classes(["swatch", f"swatch-{key}"])
        self.color_button.set_tooltip_text(f"Color: {COLORS[key][0]}")
        self.preview.queue_draw()

    def _on_scale_changed(self, scale):
        self.tools.base_width = slider_to_width(scale.get_value())
        self.update_tooltip()
        self.preview.queue_draw()

    def update_tooltip(self):
        bound = [keys.label(k[0]) for k in (self.tools.settings.keys(a) for a in ("win.thinner", "win.thicker")) if k]
        text = f"Thickness: {self.tools.base_width:.1f} px"
        if bound:
            text += f" ({' / '.join(bound)})"
        self.scale.set_tooltip_text(text)
        self.preview.set_tooltip_text(text)

    def _draw_preview(self, _area, cr, width, height):
        size = self.tools.base_width * (HIGHLIGHT_WIDTH_FACTOR if self.tools.tool == "highlighter" else 1.0)
        diameter = min(size, min(width, height) - 2)
        # Paper-colored backing so dark inks stay visible on a dark toolbar.
        cr.set_source_rgb(*BACKGROUND)
        cr.arc(width / 2.0, height / 2.0, min(width, height) / 2.0, 0, 2 * math.pi)
        cr.fill()
        cr.set_source_rgb(*self.tools.rgb)
        cr.arc(width / 2.0, height / 2.0, max(diameter, 1.0) / 2.0, 0, 2 * math.pi)
        cr.fill()


def slider_to_width(value):
    return MIN_WIDTH * (MAX_WIDTH / MIN_WIDTH) ** min(1.0, max(0.0, value))


def width_to_slider(width):
    width = min(MAX_WIDTH, max(MIN_WIDTH, width))
    return math.log(width / MIN_WIDTH) / math.log(MAX_WIDTH / MIN_WIDTH)
