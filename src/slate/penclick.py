"""Pen-tap activation for UI widgets when the pen tip never sends a click.

Some driver/compositor setups (notably the official XP-Pen driver on KDE
Wayland, which reports the pen tip as a mouse-button press on a tablet
tool) never deliver a tip press to GTK. The pen moves and reports pressure,
but buttons, tabs and menus cannot be clicked.

PenClickBridge watches pen pressure on the window and its popovers. When
pressure rises past TIP_ON_PRESSURE it waits briefly; if GTK delivers a real
press in that time nothing else happens, otherwise the widget under the pen
is activated (buttons, toggles, menu items, tabs, entries).
Canvases are skipped: they run their own pressure-tip fallback.
"""

from gi.repository import Adw, Gdk, GLib, Graphene, Gtk

from slate import stylus
from slate.canvas import InfiniteCanvas
from slate.constants import TIP_OFF_PRESSURE, TIP_ON_PRESSURE

REAL_CLICK_GRACE_MS = 80


def _descendants(widget):
    child = widget.get_first_child()
    while child is not None:
        yield child
        yield from _descendants(child)
        child = child.get_next_sibling()


class PenClickBridge:
    def __init__(self, window, tab_view=None):
        self.window = window
        self.tab_view = tab_view
        self._armed = True
        self._pending = None  # GLib source id of a scheduled activation
        self._attached = set()
        self.attach(window)
        window.connect("map", lambda *_: self.scan())

    # ----- wiring ---------------------------------------------------------

    def attach(self, root):
        if id(root) in self._attached:
            return
        self._attached.add(id(root))
        gesture = Gtk.GestureStylus()
        # Bubble phase (the default), never capture: GestureStylus marks
        # every pen event as handled, so a capture-phase gesture here would
        # swallow all pen input before the canvas sees it. In bubble phase
        # the canvas's own stylus gesture handles (and stops) its events,
        # and only pen events over ordinary widgets reach this gesture.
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

    def _on_proximity(self, gesture, x, y, root):
        ok, pressure = gesture.get_axis(Gdk.AxisUse.PRESSURE)
        if not ok or pressure <= TIP_OFF_PRESSURE:
            self._armed = True
            return
        if self._armed and pressure >= TIP_ON_PRESSURE:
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
            if isinstance(widget, InfiniteCanvas):
                return False
            if isinstance(widget, Gtk.Editable):
                widget.grab_focus()
                return True
            if isinstance(widget, Gtk.Button):
                # activate() delays "clicked" ~250 ms (keyboard feedback);
                # a tap should respond immediately.
                widget.emit("clicked")
                return True
            if widget.get_css_name() == "tab" and self._select_tab(widget):
                return True
        # Pass 2: anything activatable (popover menu items).
        return any(widget.activate() for widget in chain)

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

