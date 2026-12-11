"""Layers panel: floating list of the current canvas's layers.

Everything is a plain button, so it works with pen taps. The panel only
reports intent; SlateWindow applies changes to the page.
"""

from gi.repository import Gtk, Pango


class LayersPanel(Gtk.Box):
    """Rows are listed top layer first.

    `actions` provides select(layer) and toggle(layer), plus add(), move_up(),
    move_down(), rename() and delete() which act on the selected layer.
    """

    def __init__(self, actions):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6, halign=Gtk.Align.END,
                         valign=Gtk.Align.START, margin_top=12, margin_end=12,
                         css_classes=["floating-toolbar", "layers-panel"], visible=False)
        self.actions = actions
        self.rows = []  # (layer, eye button, name button), top layer first

        self.append(Gtk.Label(label="Layers", xalign=0, css_classes=["heading"], margin_start=6))
        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.append(Gtk.ScrolledWindow(child=self.list, hscrollbar_policy=Gtk.PolicyType.NEVER,
                                       propagate_natural_height=True, max_content_height=320))
        self.append(Gtk.Separator())
        bar = Gtk.Box(spacing=2, halign=Gtk.Align.CENTER)
        self.buttons = {}
        for key, icon, tip in (
            ("add", "list-add-symbolic", "New layer"),
            ("up", "go-up-symbolic", "Move layer up"),
            ("down", "go-down-symbolic", "Move layer down"),
            ("rename", "document-edit-symbolic", "Rename layer"),
            ("delete", "user-trash-symbolic", "Delete layer"),
        ):
            button = Gtk.Button(icon_name=icon, tooltip_text=tip, focus_on_click=False, css_classes=["flat"])
            run = {"up": actions.move_up, "down": actions.move_down}.get(key) or getattr(actions, key)
            button.connect("clicked", lambda _b, run=run: run())
            self.buttons[key] = button
            bar.append(button)
        self.append(bar)

    def refresh(self, page):
        while (child := self.list.get_first_child()) is not None:
            self.list.remove(child)
        self.rows = []
        if page is None:
            return
        for layer in reversed(page.layers):
            eye = Gtk.Button(
                icon_name="view-reveal-symbolic" if layer.visible else "view-conceal-symbolic",
                tooltip_text="Hide layer" if layer.visible else "Show layer",
                focus_on_click=False, css_classes=["flat"],
            )
            eye.connect("clicked", lambda _b, target=layer: self.actions.toggle(target))
            label = Gtk.Label(label=layer.name, xalign=0, ellipsize=Pango.EllipsizeMode.END, max_width_chars=18)
            if not layer.visible:
                label.add_css_class("dim-label")
            name = Gtk.Button(child=label, hexpand=True, focus_on_click=False, css_classes=["flat"])
            name.connect("clicked", lambda _b, target=layer: self.actions.select(target))
            row = Gtk.Box(spacing=2, css_classes=["layer-row"])
            if layer is page.layer:
                row.add_css_class("selected-layer")
            row.append(eye)
            row.append(name)
            self.list.append(row)
            self.rows.append((layer, eye, name))
        self.buttons["up"].set_sensitive(page.active < len(page.layers) - 1)
        self.buttons["down"].set_sensitive(page.active > 0)
        self.buttons["delete"].set_sensitive(len(page.layers) > 1)
