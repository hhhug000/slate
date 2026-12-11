"""SlateWindow: tabs, views and keyboard. It is also each canvas's host."""

import os

from gi.repository import Adw, Gdk, GLib, Gtk

from slate import __version__, paths
from slate.canvas import InfiniteCanvas
from slate.core.files import Document, OldLibrary, Recent, title_for
from slate.core.page import Page
from slate.core.settings import Settings
from slate.pen.clicks import PenClickBridge
from slate.tools import SELECT, ToolState
from slate.widgets import keys
from slate.window import actions, layout
from slate.window.clipboard import Clipboard
from slate.window.documents import Documents
from slate.window.exporting import Exporter
from slate.window.home import HomeActions
from slate.window.importing import Importer
from slate.window.layers import LayerActions
from slate.window.preferences import PreferencesController
from slate.window.tool_state import ToolController


class SlateWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Slate")
        self.set_default_size(1280, 820)
        self.settings = Settings(paths.settings_file())
        self.tools = ToolState(self.settings)
        self.recent = Recent(paths.recent_file())
        self.old_library = OldLibrary(paths.old_library_dir())
        self.menu_tab = None  # the tab last right-clicked
        self._hidden_layer_toast = None

        self.documents = Documents(self)
        self.importer = Importer(self)
        self.exporter = Exporter(self)
        self.clips = Clipboard(self)
        self.home_actions = HomeActions(self)
        self.layer_actions = LayerActions(self)
        self.tool_ui = ToolController(self)
        self.preferences = PreferencesController(self)

        actions.install(self)
        layout.build(self)
        self.pen_clicks = PenClickBridge(self, self.settings, self.tab_view, on_tap=self.tool_ui.on_press_elsewhere)
        self._connect_signals()
        self.preferences.apply_all()

        if self.recent.entries() or self.old_library.files():
            self.show_home()
        else:
            self.add_page()

    def _connect_signals(self):
        self.tab_view.connect("notify::selected-page", self._on_tab_selected)
        self.tab_view.connect("close-page", self.documents.on_close_page)
        self.tab_view.connect("setup-menu", self._on_tab_menu)
        self.connect("close-request", self._on_close_request)
        self.connect("notify::fullscreened", self._on_fullscreen_changed)
        self.connect("notify::is-active", self._on_active_changed)

        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self.on_key_pressed)
        keys.connect("key-released", self.on_key_released)
        self.add_controller(keys)

        # Any press anywhere may close the tool options. (Pen taps arrive via
        # PenClickBridge, canvas presses via canvas_pressed.)
        clicks = Gtk.GestureClick(button=0)
        clicks.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        clicks.connect("pressed", lambda _g, _n, x, y: self.tool_ui.on_press_elsewhere(
            self.pick(x, y, Gtk.PickFlags.DEFAULT)))
        self.add_controller(clicks)

    def _on_close_request(self, window):
        self.preferences.save_if_pending()
        return self.documents.on_close_window(window)

    # ----- tabs ---------------------------------------------------------------

    def tabs(self):
        return [self.tab_view.get_nth_page(i) for i in range(self.tab_view.get_n_pages())]

    def canvases(self):
        return [tab.get_child() for tab in self.tabs()]

    def current_canvas(self):
        """The canvas being edited; None on the Home view."""
        tab = self.tab_view.get_selected_page() if self.in_editor() else None
        return tab.get_child() if tab else None

    def tab_for(self, path):
        """The tab editing the file at `path`, or None."""
        path = os.path.realpath(path)
        return next((t for t in self.tabs() if t.get_child().document.path == path), None)

    def add_page(self, document=None, select=True):
        """Open a tab for `document`, or for a new blank page."""
        document = document or Document(Page(self._unused_title()))
        tab = self.tab_view.append(InfiniteCanvas(document, self.tools, host=self))
        self.update_titles()
        if select:
            self.show_tab(tab)
        return tab

    def _unused_title(self):
        titles = {canvas.page.title for canvas in self.canvases()}
        titles.update(title_for(path) for path in self.recent.paths)
        n = 1
        while f"Page {n}" in titles:
            n += 1
        return f"Page {n}"

    def show_tab(self, tab):
        self.tab_view.set_selected_page(tab)
        self._set_view("editor")

    def close_tab(self, tab):
        if tab is not None:
            self.tab_view.close_page(tab)

    def _on_tab_selected(self, *_):
        selected = self.tab_view.get_selected_page()
        for tab in self.tabs():
            if tab is not selected:  # leaving a page: keep its text, drop transient things
                canvas = tab.get_child()
                canvas.editor.commit()
                canvas.selector.clear()
                canvas.laser.clear()
        canvas = self.current_canvas()
        if canvas:
            canvas.update_cursor()
        self.update_titles()
        self.update_actions()
        self.navigator.refresh()

    def _on_tab_menu(self, _view, tab):
        if tab is not None:
            self.menu_tab = tab

    # ----- views ------------------------------------------------------------------

    def in_editor(self):
        return self.stack.get_visible_child_name() == "editor"

    def _set_view(self, name):
        editor = name == "editor"
        self.stack.set_visible_child_name(name)
        for widget in (self.tab_bar, self.history_box, self.clear_button, self.layers_button):
            widget.set_visible(editor)
        self.select_button.set_visible(not editor)
        if editor:
            self.select_button.set_active(False)
        self.update_titles()
        self.update_actions()
        self.navigator.refresh()

    def show_home(self):
        self.options.hide_options()
        self.set_space_held(False)
        self.documents.flush(finish_input=True)
        self._set_view("home")
        self.home_actions.refresh()

    def toggle_home(self):
        if self.in_editor():
            self.show_home()
        elif self.tabs():
            self._set_view("editor")

    def go_home_if_no_tabs(self):
        if not self.tabs() and self.in_editor():
            self.show_home()
        return GLib.SOURCE_REMOVE

    def toggle_fullscreen(self):
        if self.is_fullscreen():
            self.unfullscreen()
        else:
            self.fullscreen()

    def _on_fullscreen_changed(self, *_):
        full = self.is_fullscreen()  # the desktop can change this too
        self.fullscreen_button.set_icon_name("view-restore-symbolic" if full else "view-fullscreen-symbolic")
        keys.hint(self.fullscreen_button, "Leave Fullscreen" if full else "Fullscreen", "win.fullscreen")
        keys.refresh_hints(self.fullscreen_button, self.settings)

    # ----- keeping the window up to date -------------------------------------------

    def update_titles(self):
        """Header subtitle and tab names. "•" marks work that is in no file."""
        for tab in self.tabs():
            document = tab.get_child().document
            title = f"• {document.page.title}" if document.unsaved else document.page.title
            if tab.get_title() != title:
                tab.set_title(title)
            tab.set_tooltip(GLib.markup_escape_text(document.path or "Not saved yet. Press Ctrl+S."))
        canvas = self.current_canvas()
        name = canvas.page.title if canvas else "Home"
        unsaved_note = " (not saved to a file)" if canvas and not canvas.document.path else ""
        self.window_title.set_subtitle(name + unsaved_note)
        self.window_title.set_tooltip_text(canvas.document.path if canvas else None)
        self.set_title(f"{name} – Slate")

    def update_actions(self):
        """Enable the actions that make sense right now."""
        canvas = self.current_canvas()
        page = canvas.page if canvas else None

        def enable(name, value):
            self.lookup_action(name).set_enabled(bool(value))

        enable("undo", page and page.can_undo())
        enable("redo", page and page.can_redo())
        enable("clear-page", page and page.items and page.layer.visible)
        for name in ("export-png", "export-pdf", "select-all"):
            enable(name, page)
        enable("export-tabs-pdf", self.tabs())
        self.layer_actions.refresh()
        self.update_selection_bar()

    def update_selection_bar(self):
        canvas = self.current_canvas()
        selected = bool(canvas and canvas.selection)
        can_paste = bool(canvas and self.clips.can_paste())
        # Shown with the Select tool when there is something to paste, so a pen can.
        self.selection_bar.set_reveal_child(selected or (can_paste and self.tools.tool == SELECT))
        for name in ("copy", "duplicate", "delete-selection"):
            self.lookup_action(name).set_enabled(selected)
        self.lookup_action("paste").set_enabled(can_paste)

    def toast(self, message, timeout=5):
        self.toasts.add_toast(Adw.Toast(title=message, use_markup=False, timeout=timeout))

    # ----- the canvas "host" interface ----------------------------------------------

    def canvas_changed(self):
        self.documents.schedule_autosave()
        self.update_titles()
        self.update_actions()

    def canvas_pressed(self):
        self.tool_ui.on_press_elsewhere()

    def selection_changed(self):
        self.update_selection_bar()

    def view_changed(self):
        self.navigator.refresh()

    def layer_blocked(self):
        if self._hidden_layer_toast is None:
            self._hidden_layer_toast = Adw.Toast(title="This layer is hidden. Show it to edit it.", timeout=3)
        self.toasts.add_toast(self._hidden_layer_toast)

    # ----- editing ---------------------------------------------------------------------

    def history(self, direction):
        """`direction` is "undo" or "redo"."""
        canvas = self.current_canvas()
        if canvas is None:
            return
        canvas.cancel_gesture()
        canvas.selector.clear()
        if getattr(canvas.page, direction)():
            canvas.queue_draw()
            self.canvas_changed()

    def clear_layer(self):
        canvas = self.current_canvas()
        if canvas is None:
            return
        canvas.cancel_gesture()
        canvas.selector.clear()
        if canvas.page.clear():
            canvas.queue_draw()
            self.canvas_changed()
            self.toasts.add_toast(Adw.Toast(title="Layer cleared", button_label="Undo",
                                            action_name="win.undo", timeout=4))

    def on_layers_toggled(self, action, value):
        action.set_state(value)
        self.layers_panel.set_visible(value.get_boolean())
        self.layer_actions.refresh()

    # ----- keyboard ---------------------------------------------------------------------
    # Shortcuts that a text field would also want are handled here, not by GTK.

    def _typing(self):
        canvas = self.current_canvas()
        return bool(self.get_visible_dialog() or isinstance(self.get_focus(), Gtk.Editable)
                    or (canvas and canvas.is_editing_text()))

    def set_space_held(self, held):
        """While Space is held, dragging pans."""
        if self.tools.space_held != held:
            self.tools.space_held = held
            canvas = self.current_canvas()
            if canvas:
                canvas.update_cursor()

    def on_key_pressed(self, _controller, keyval, _keycode, state):
        if keyval in (Gdk.KEY_Shift_L, Gdk.KEY_Shift_R):
            self.tools.shift_held = True
        if self._typing():
            return False
        if self.preferences.handle_key(keyval, state):
            return True
        command = state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK)
        if keyval == Gdk.KEY_space and self.in_editor() and not command:
            self.set_space_held(True)
            return True
        return False

    def on_key_released(self, _controller, keyval, _keycode, _state):
        if keyval == Gdk.KEY_space:
            self.set_space_held(False)
        elif keyval in (Gdk.KEY_Shift_L, Gdk.KEY_Shift_R):
            self.tools.shift_held = False

    def _on_active_changed(self, *_):
        if not self.is_active():  # we may never see the keys being released
            self.set_space_held(False)
            self.tools.shift_held = False

    def show_about(self):
        Adw.AboutDialog(
            application_name="Slate",
            application_icon="accessories-text-editor",
            version=__version__,
            comments="An infinite whiteboard for teaching with a drawing tablet.",
            license_type=Gtk.License.APACHE_2_0,
        ).present(self)
