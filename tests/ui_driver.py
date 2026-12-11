"""Drives a real Slate window the way a user would.

All knowledge of *how* to poke the app lives here, so the tests in
test_ui.py read as behaviour and survive internal restructuring.
"""

import time

from gi.repository import Gdk, Gio, GLib, Graphene, Gtk


def pump(seconds=0.05):
    """Let GTK process events and timers for a while."""
    context = GLib.MainContext.default()
    end = time.monotonic() + seconds
    while True:
        while context.iteration(False):
            pass
        if time.monotonic() >= end:
            return
        time.sleep(0.005)


class FakeDrag:
    def __init__(self, button=Gdk.BUTTON_PRIMARY):
        self.button = button
        self.state = None

    def get_current_event(self):
        return None

    def get_current_button(self):
        return self.button

    def set_state(self, state):
        self.state = state


class _FakeTool:
    def __init__(self, kind):
        self.kind = kind

    def get_tool_type(self):
        return self.kind


class FakePen:
    """Stands in for Gtk.GestureStylus."""

    def __init__(self, pressure=0.5, eraser=False):
        self.pressure = pressure
        self.tool = _FakeTool(Gdk.DeviceToolType.ERASER if eraser else Gdk.DeviceToolType.PEN)

    def get_device_tool(self):
        return self.tool

    def get_axis(self, use):
        return (True, self.pressure if use == Gdk.AxisUse.PRESSURE else 0.0)

    def get_backlog(self):
        return (False, [])

    def set_state(self, state):
        pass


def descendants(widget):
    child = widget.get_first_child()
    while child is not None:
        yield child
        yield from descendants(child)
        child = child.get_next_sibling()


class Driver:
    def __init__(self, window):
        self.window = window

    # ----- looking at the window -------------------------------------------

    @property
    def canvas(self):
        return self.window.current_canvas()

    @property
    def page(self):
        return self.canvas.page

    @property
    def tools(self):
        return self.window.tools

    def tab_titles(self):
        return [self.window.tab_view.get_nth_page(i).get_title() for i in range(self.window.tab_view.get_n_pages())]

    def action(self, name, value=None):
        self.window.activate_action(f"win.{name}", None if value is None else GLib.Variant("s", value))
        pump()

    def enabled(self, name):
        return self.window.lookup_action(name).get_enabled()

    def tool(self, name):
        self.action("tool", name)

    # ----- mouse -------------------------------------------------------------

    def drag(self, *points, release=True):
        gesture = FakeDrag()
        x0, y0 = points[0]
        self.canvas.input.on_drag_begin(gesture, x0, y0)
        for x, y in points[1:]:
            self.canvas.input.on_drag_update(gesture, x - x0, y - y0)
        if release:
            self.release()

    def mouse_is_down(self):
        """Make the simulated button count as still held, like a real one."""
        class Held:
            def is_active(self):
                return True

        self.canvas.input._gestures["drag"] = Held()

    def release(self):
        self.canvas.input.end("drag")
        pump(0.01)

    def click(self, x, y):
        self.drag((x, y), (x, y))

    def middle_drag(self, start, end):
        gesture = FakeDrag(Gdk.BUTTON_MIDDLE)
        self.canvas.input.on_pan_begin(gesture, *start)
        self.canvas.input.on_pan_update(gesture, end[0] - start[0], end[1] - start[1])
        self.canvas.input.end("middle")

    def hover(self, x, y):
        self.canvas.input.hover(x, y)

    def leave(self):
        self.canvas.input.leave()

    # ----- pen ---------------------------------------------------------------

    def pen_stroke(self, points, eraser=False, pressure=0.6):
        """A pen that GTK reports with proper down/up events."""
        pen = FakePen(pressure, eraser)
        self.canvas.input.on_stylus_down(pen, *points[0])
        for point in points[1:]:
            self.canvas.input.on_stylus_motion(pen, *point)
        self.canvas.input.on_stylus_up(pen, *points[-1])
        pump(0.01)

    def pen_pressure_only(self, points, pressure=0.5, eraser=False):
        """A pen that only ever hovers (the XP-Pen driver on KDE)."""
        pen = FakePen(0.0, eraser)
        self.canvas.input.on_stylus_hover(pen, *points[0])
        pen.pressure = pressure
        for point in points:
            self.canvas.input.on_stylus_hover(pen, *point)
        pen.pressure = 0.0
        self.canvas.input.on_stylus_hover(pen, *points[-1])
        pump(0.01)

    def tap_widget(self, widget, root=None):
        """A pen tap on any button, slider or minimap. Menus are their own
        surface, so pass `root` (the popover) for things inside one."""
        root = root or self.window
        ok, point = widget.compute_point(root, Graphene.Point().init(widget.get_width() / 2,
                                                                    widget.get_height() / 2))
        assert ok and self.window.pen_clicks.activate_at(root, point.x, point.y), widget
        pump(0.1)

    # ----- keyboard ------------------------------------------------------------

    def type(self, text):
        for character in text:
            if character == "\n":
                self.key(Gdk.KEY_Return)
            else:
                self.canvas.editor.insert(character)

    def key(self, keyval, ctrl=False):
        """A key press as GTK delivers it: the window first, then the canvas."""
        state = Gdk.ModifierType.CONTROL_MASK if ctrl else Gdk.ModifierType(0)
        return self.window_key(keyval, ctrl) or self.canvas.input.on_key(None, keyval, 0, state)

    def window_key(self, keyval, ctrl=False):
        """A key press seen by the window first (copy, paste, space)."""
        return self.window.on_key_pressed(None, keyval, 0, Gdk.ModifierType.CONTROL_MASK if ctrl else 0)

    def space(self, held):
        self.window.set_space_held(held)

    def shift(self, held):
        self.tools.shift_held = held

    # ----- dialogs -------------------------------------------------------------

    def dialog_button(self, label):
        dialog = self.window.get_visible_dialog()
        assert dialog is not None, "expected a dialog"
        return next(w for w in descendants(dialog) if isinstance(w, Gtk.Button) and w.get_label() == label)

    def answer(self, label):
        self.dialog_button(label).emit("clicked")
        pump(0.4)

    # ----- files ---------------------------------------------------------------

    def save_to(self, path):
        return self.window.documents.save_to(self.canvas, path)

    def open(self, *paths):
        return self.window.documents.open(list(paths))

    def load(self, path):
        result = self.window.importer.load(Gio.File.new_for_path(path))
        pump(0.3)
        return result

    def flush(self):
        return self.window.documents.flush()

    def rename_file(self, path, name):
        return self.window.documents.rename_file(path, name)

    def forget(self, path):
        self.window.home_actions.forget([path])

    def migrate(self, folder):
        self.window.home_actions.migrate_to(folder)

    def save_all(self, path):
        return self.window.exporter.all_tabs(path)

    def export(self, path, kind):
        return self.window.exporter.image(Gio.File.new_for_path(path), kind, [self.page])

    def drop_files(self, paths, x, y):
        files = Gdk.FileList.new_from_list([Gio.File.new_for_path(p) for p in paths])
        ok, point = self.canvas.compute_point(self.window.stack, Graphene.Point().init(x, y))
        assert ok
        result = self.window.importer.on_drop(None, files, point.x, point.y)
        pump(0.5)
        return result

    def set_clipboard(self, mime, data):
        """Clipboard contents as another application would offer them."""
        self.window.get_clipboard().set_content(Gdk.ContentProvider.new_for_bytes(mime, GLib.Bytes.new(data)))
        pump(0.2)

    @property
    def clipboard(self):
        return self.window.clips.items

    # ----- panels ----------------------------------------------------------------

    def layer_row(self, name):
        """(layer, eye button, name button) in the open layers panel."""
        return next(row for row in self.window.layers_panel.rows if row[0].name == name)
