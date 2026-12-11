"""Lets a pen press buttons when its tip sends no click (see canvas/input.py).

When pressure rises and no real press follows, the widget under the pen is
activated. Sliders and widgets with pen_drag(x, y) can be dragged.
"""

from gi.repository import Adw, Gdk, GLib, Graphene, Gtk

from slate.pen import stylus
from slate.constants import TIP_OFF_RATIO

REAL_CLICK_GRACE_MS = 80


def _descendants(widget):
    child = widget.get_first_child()
    while child is not None:
        yield child
        yield from _descendants(child)
        child = child.get_next_sibling()


class PenClickBridge:
    def __init__(self, window, settings, tab_view=None, on_tap=None):
        self.window = window
        self.settings = settings
        self.tab_view = tab_view
        self.on_tap = on_tap  # called with the tapped widget before activation
        self._armed = True
        self._pending = None  # GLib source id of a scheduled activation
        self._slider = None  # (root, widget) being dragged by pressure
        self.attach(window)
        window.connect("map", lambda *_: self.scan())

    # ----- wiring ---------------------------------------------------------

    def attach(self, root):
        if getattr(root, "_pen_clicks_attached", False):
            return
        root._pen_clicks_attached = True
        gesture = Gtk.GestureStylus()
        # Never capture phase: GestureStylus marks every pen event handled,
        # which would starve the canvas of pen input.
        gesture.set_propagation_phase(Gtk.PropagationPhase.BUBBLE)
        gesture.connect("proximity", self._on_proximity, root)
        gesture.connect("down", self._on_real_down)
        root.add_controller(gesture)

    def scan(self):
        """Attach to every popover in the window (menus, dropdown lists)."""
        for widget in _descendants(self.window):
            if isinstance(widget, Gtk.Popover):
                self.attach(widget)
        return GLib.SOURCE_REMOVE

    # ----- pressure edge detection -----------------------------------------

    def _on_real_down(self, *_):
        # GTK got a genuine tip press: it will click the widget itself.
        self._cancel_pending()
        self._armed = False
        self._end_drag()

    def _on_proximity(self, gesture, x, y, root):
        ok, pressure = gesture.get_axis(Gdk.AxisUse.PRESSURE)
        start_at = self.settings["tip_pressure"]
        if not ok or pressure <= start_at * TIP_OFF_RATIO:
            self._armed = True
            self._end_drag()
            return
        if self._slider is not None and self._slider[0] is root:
            self._drag(root, self._slider[1], x, y)
            return
        if self._armed and pressure >= start_at:
            self._armed = False
            self._cancel_pending()
            self._pending = GLib.timeout_add(REAL_CLICK_GRACE_MS, self._fire, root, x, y)

    def _cancel_pending(self):
        if self._pending is not None:
            GLib.source_remove(self._pending)
            self._pending = None

    def _fire(self, root, x, y):
        self._pending = None
        self.activate_at(root, x, y)
        GLib.idle_add(self.scan)  # pick up popovers created on demand
        return GLib.SOURCE_REMOVE

    # ----- activation ---------------------------------------------------------

    def activate_at(self, root, x, y):
        """Activate the widget under (x, y) in `root` coordinates."""
        target = root.pick(x, y, Gtk.PickFlags.DEFAULT)
        stylus.debug(f"pen tap ({x:.0f},{y:.0f}) on {type(target).__name__ if target else None}")
        if self.on_tap is not None:
            self.on_tap(target)
        chain = []
        widget = target
        while widget is not None:
            chain.append(widget)
            if widget is root:
                break
            widget = widget.get_parent()

        # Pass 1: well-known targets, nearest first. A Gtk.Button wins over
        # activatable children inside it (e.g. the row shown in a DropDown).
        for widget in chain:
            if getattr(widget, "handles_pen", False):  # the canvas has its own fallback
                return False
            if isinstance(widget, Gtk.Editable):
                widget.grab_focus()
                return True
            if isinstance(widget, Gtk.Scale) or hasattr(widget, "pen_drag"):
                self._slider = (root, widget)
                self._drag(root, widget, x, y)
                return True
            if isinstance(widget, Gtk.Button):
                # activate() delays "clicked" ~250 ms (keyboard feedback);
                # a tap should respond immediately.
                widget.emit("clicked")
                return True
            if widget.get_css_name() == "tab" and self._select_tab(widget):
                return True
            if isinstance(widget, Adw.PreferencesRow) and widget.get_activatable():
                widget.activate()  # returns nothing, so pass 2 would not stop here
                return True
        # Pass 2: anything activatable (popover menu items).
        return any(widget.activate() for widget in chain)

    def _drag(self, root, widget, x, y):
        if isinstance(widget, Gtk.Scale):
            self._set_slider(root, widget, x)
            return
        ok, point = root.compute_point(widget, Graphene.Point().init(x, y))
        if ok:
            widget.pen_drag(point.x, point.y)

    def _end_drag(self):
        if self._slider is not None and hasattr(self._slider[1], "pen_release"):
            self._slider[1].pen_release()
        self._slider = None

    @staticmethod
    def _set_slider(root, slider, x):
        """Move a horizontal Gtk.Range so its thumb sits under root-x `x`."""
        ok, origin = slider.compute_point(root, Graphene.Point())
        if not ok:
            return
        rect = slider.get_range_rect()
        if rect.width <= 0:
            return
        fraction = (x - origin.x - rect.x) / rect.width
        adj = slider.get_adjustment()
        span = adj.get_upper() - adj.get_page_size() - adj.get_lower()
        slider.set_value(adj.get_lower() + min(1.0, max(0.0, fraction)) * span)

    def _select_tab(self, tab_widget):
        """Adw.TabBar tabs are private widgets: map one to its page by position."""
        if self.tab_view is None:
            return False
        bar = tab_widget.get_ancestor(Adw.TabBar)
        if bar is None:
            return False
        tabs = [w for w in _descendants(bar) if w.get_css_name() == "tab" and w.get_mapped()]

        def x_of(w):
            ok, point = w.compute_point(bar, Graphene.Point())
            return point.x if ok else 0.0

        tabs.sort(key=x_of)
        if tab_widget not in tabs or len(tabs) != self.tab_view.get_n_pages():
            return False
        self.tab_view.set_selected_page(self.tab_view.get_nth_page(tabs.index(tab_widget)))
        return True

