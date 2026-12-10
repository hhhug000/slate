"""Floating drawing toolbar shown at the bottom center of the canvas."""

import math

from gi.repository import GLib, Gtk

from slate.constants import BACKGROUND, COLORS, MAX_WIDTH, MIN_WIDTH

TOOLS = (
    ("pen", "document-edit-symbolic", "Pen (Ctrl+1)"),
    ("line", "slate-line-symbolic", "Line (Ctrl+4, Shift snaps the angle)"),
    ("shape", "slate-shape-symbolic", "Shape (Ctrl+5)"),
    ("text", "slate-text-symbolic", "Text (Ctrl+6)"),
    ("eraser", "slate-eraser-stroke-symbolic", "Stroke Eraser: removes whole items (Ctrl+2)"),
    ("pixel-eraser", "slate-eraser-pixel-symbolic", "Pixel Eraser: erases only where it touches (Ctrl+3)"),
)
PREVIEW_SIZE = 28


class FloatingToolbar(Gtk.Box):
    """Tools, color presets and a thickness slider with a live preview dot.

    Tool and color buttons are bound to the window's stateful "win.tool" and
    "win.color" actions; the slider writes ToolState.base_width directly.
    `on_tool_clicked(tool)` runs whenever a tool button is clicked, even if
    that tool is already active (it opens the tool's options bar).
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
        for key, icon, tip in TOOLS:
            btn = self._toggle("win.tool", key, tip, icon_name=icon)
            if on_tool_clicked is not None:
                btn.connect("clicked", lambda _b, tool=key: on_tool_clicked(tool))
            self.tool_buttons.append(btn)
            group.append(btn)
        self.append(group)
        self.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))

        group = Gtk.Box(spacing=2)
        for key, (label, _rgb) in COLORS.items():
            swatch = Gtk.Box(css_classes=["swatch", f"swatch-{key}"], valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER)
            group.append(self._toggle("win.color", key, label, child=swatch))
        self.append(group)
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
        self._update_tooltip()

    @staticmethod
    def _toggle(action, target, tooltip, **kwargs):
        btn = Gtk.ToggleButton(tooltip_text=tooltip, focus_on_click=False, css_classes=["flat"], **kwargs)
        btn.set_action_name(action)
        btn.set_action_target_value(GLib.Variant("s", target))
        return btn

    def is_tool_button(self, widget):
        """True if `widget` is (inside) one of the tool buttons."""
        return any(widget is btn or widget.is_ancestor(btn) for btn in self.tool_buttons)

    def set_width(self, width):
        """Programmatic change (keyboard shortcuts); clamps to the range."""
        self.scale.set_value(width_to_slider(width))

    def refresh(self):
        """Redraw the preview after a color change."""
        self.preview.queue_draw()

    def _on_scale_changed(self, scale):
        self.tools.base_width = slider_to_width(scale.get_value())
        self._update_tooltip()
        self.preview.queue_draw()

    def _update_tooltip(self):
        text = f"Thickness: {self.tools.base_width:.1f} px (Ctrl+[ / Ctrl+])"
        self.scale.set_tooltip_text(text)
        self.preview.set_tooltip_text(text)

    def _draw_preview(self, _area, cr, width, height):
        diameter = min(self.tools.base_width, min(width, height) - 2)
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
