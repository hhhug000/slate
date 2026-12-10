"""SlateWindow: tabs of infinite pages, header bar tools and file I/O."""

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from slate import __version__
from slate.canvas import InfiniteCanvas
from slate.floatbar import FloatingToolbar
from slate.toolopts import ToolOptions
from slate.model import Page
from slate.penclick import PenClickBridge
from slate.storage import deserialize_notebook, serialize_notebook
from slate.tools import ToolState


class SlateWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Slate")
        self.set_default_size(1280, 820)

        self.tools = ToolState()
        self.file = None  # Gio.File of the current notebook
        self.dirty = False
        self._close_confirmed = False
        self._bypass_close_confirm = False
        self._menu_page = None

        self._install_actions()
        self._build_ui()
        self.pen_clicks = PenClickBridge(self, self.tab_view, on_tap=self._on_any_press)
        self.add_page()
        self._dirty_changed(False)

        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._on_key_pressed)
        keys.connect("key-released", self._on_key_released)
        self.add_controller(keys)
        self.connect("notify::is-active", self._on_active_changed)
        self.connect("close-request", self._on_close_request)

        # Any mouse/touch press anywhere: hide the tool options unless the
        # press is on them (pen taps arrive via the PenClickBridge hook and
        # canvas presses via the canvas's on_press callback).
        clicks = Gtk.GestureClick(button=0)
        clicks.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        clicks.connect("pressed", lambda _g, _n, x, y: self._on_any_press(self.pick(x, y, Gtk.PickFlags.DEFAULT)))
        self.add_controller(clicks)

    # ----- UI construction --------------------------------------------------

    def _build_ui(self):
        header = Adw.HeaderBar()
        self.window_title = Adw.WindowTitle(title="Slate")
        header.set_title_widget(self.window_title)

        new_btn = Gtk.Button(icon_name="tab-new-symbolic", tooltip_text="New Page (Ctrl+T)", action_name="win.new-page")
        undo_btn = Gtk.Button(icon_name="edit-undo-symbolic", tooltip_text="Undo (Ctrl+Z)", action_name="win.undo")
        redo_btn = Gtk.Button(icon_name="edit-redo-symbolic", tooltip_text="Redo (Ctrl+Shift+Z)", action_name="win.redo")
        header.pack_start(new_btn)
        history = Gtk.Box(css_classes=["linked"])
        history.append(undo_btn)
        history.append(redo_btn)
        header.pack_start(history)

        # pack_end places widgets right-to-left
        menu = Gio.Menu()
        section = Gio.Menu()
        section.append("New Page", "win.new-page")
        section.append("Rename Page…", "win.rename-page")
        section.append("Clear Page", "win.clear-page")
        section.append("Reset View", "win.reset-view")
        menu.append_section(None, section)
        section = Gio.Menu()
        section.append("Open…", "win.open")
        section.append("Save", "win.save")
        section.append("Save As…", "win.save-as")
        menu.append_section(None, section)
        section = Gio.Menu()
        section.append("About Slate", "win.about")
        menu.append_section(None, section)
        header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu, tooltip_text="Main Menu", primary=True))

        header.pack_end(
            Gtk.Button(icon_name="user-trash-symbolic", tooltip_text="Clear Page", action_name="win.clear-page")
        )

        for btn in (new_btn, undo_btn, redo_btn):
            btn.set_focus_on_click(False)

        # Tabs
        self.tab_view = Adw.TabView()
        self.tab_view.connect("notify::selected-page", self._on_page_selected)
        self.tab_view.connect("close-page", self._on_close_page)
        self.tab_view.connect("setup-menu", self._on_setup_menu)
        tab_menu = Gio.Menu()
        tab_menu.append("Rename…", "win.rename-menu-page")
        tab_menu.append("Close", "win.close-menu-page")
        self.tab_view.set_menu_model(tab_menu)

        tab_bar = Adw.TabBar(view=self.tab_view, autohide=False)
        tab_bar.set_end_action_widget(
            Gtk.Button(icon_name="list-add-symbolic", tooltip_text="New Page", action_name="win.new-page", css_classes=["flat"])
        )

        self.floatbar = FloatingToolbar(self.tools, on_tool_clicked=self._on_tool_button_clicked)
        self.options = ToolOptions(self.tools)
        bars = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, halign=Gtk.Align.CENTER,
                       valign=Gtk.Align.END, margin_bottom=16)
        bars.append(self.options)
        bars.append(self.floatbar)
        canvas_area = Gtk.Overlay(child=self.tab_view)
        canvas_area.add_overlay(bars)
        self.toasts = Adw.ToastOverlay(child=canvas_area)

        toolbar_view = Adw.ToolbarView()
        toolbar_view.add_top_bar(header)
        toolbar_view.add_top_bar(tab_bar)
        toolbar_view.set_content(self.toasts)
        self.set_content(toolbar_view)

    def _install_actions(self):
        simple = {
            "new-page": lambda *_: self.add_page(),
            "close-page": lambda *_: self._close_tab(self.tab_view.get_selected_page()),
            "undo": lambda *_: self._history("undo"),
            "redo": lambda *_: self._history("redo"),
            "clear-page": lambda *_: self._clear_page(),
            "rename-page": lambda *_: self._rename_dialog(self.tab_view.get_selected_page()),
            "rename-menu-page": lambda *_: self._rename_dialog(self._menu_page or self.tab_view.get_selected_page()),
            "close-menu-page": lambda *_: self._close_tab(self._menu_page or self.tab_view.get_selected_page()),
            "save": lambda *_: self.save(),
            "save-as": lambda *_: self.save_as(),
            "open": lambda *_: self._confirm_discard(self.open_dialog),
            "reset-view": lambda *_: self._canvas_call("reset_view"),
            "zoom-in": lambda *_: self._canvas_call("zoom_center", 1.25),
            "zoom-out": lambda *_: self._canvas_call("zoom_center", 0.8),
            "about": lambda *_: self._show_about(),
            "thinner": lambda *_: self._change_width(1 / 1.25),
            "thicker": lambda *_: self._change_width(1.25),
        }
        for name, callback in simple.items():
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", callback)
            self.add_action(action)

        for name, initial, handler in (
            ("tool", self.tools.tool, self._on_tool_state),
            ("color", self.tools.color_key, self._on_color_state),
            ("arrow", self.tools.arrow, self._option_setter("arrow")),
            ("shape", self.tools.shape_kind, self._option_setter("shape_kind")),
            ("fill", self.tools.fill, self._option_setter("fill")),
            ("text-size", self.tools.text_size, self._option_setter("text_size")),
        ):
            action = Gio.SimpleAction.new_stateful(name, GLib.VariantType.new("s"), GLib.Variant("s", initial))
            action.connect("change-state", handler)
            self.add_action(action)

        # Boolean options: activating the action toggles it.
        for name, attr in (("pressure", "pressure"), ("dashed", "dashed")):
            action = Gio.SimpleAction.new_stateful(name, None, GLib.Variant("b", getattr(self.tools, attr)))
            action.connect("change-state", self._option_setter(attr))
            self.add_action(action)

    # ----- tool state ---------------------------------------------------------

    def _on_tool_state(self, action, value):
        action.set_state(value)
        self.tools.tool = value.get_string()
        if self.tools.is_eraser:
            self.tools.eraser_kind = self.tools.tool
        canvas = self.current_canvas()
        if canvas:
            if self.tools.tool != "text":
                canvas.commit_text()
            canvas.update_cursor()
            canvas.queue_draw()  # show/hide the eraser outline
        if self.options.shown and self.options.current not in (self.tools.tool, "color"):
            self.options.hide_options()

    def _on_color_state(self, action, value):
        action.set_state(value)
        self.tools.color_key = value.get_string()
        self.floatbar.refresh()
        self._canvas_call("apply_tool_options")
        # Picking a color while erasing implies you want to draw again.
        if self.tools.is_eraser:
            self.activate_action("win.tool", GLib.Variant("s", "pen"))

    def _option_setter(self, attr):
        """change-state handler that stores an option on ToolState."""
        def handler(action, value):
            action.set_state(value)
            setattr(self.tools, attr, value.unpack())
            self._canvas_call("apply_tool_options")
        return handler

    def _on_tool_button_clicked(self, tool):
        if self.options.shown and self.options.current == tool:
            self.options.hide_options()
        else:
            self.options.show_for(tool)

    def _on_any_press(self, target=None):
        """A press/tap somewhere: hide the tool options unless it was on them."""
        if not self.options.shown:
            return
        if target is not None and (target.is_ancestor(self.options) or target is self.options
                                   or self.floatbar.is_tool_button(target)):
            return
        self.options.hide_options()

    def _change_width(self, factor):
        self.floatbar.set_width(self.tools.base_width * factor)

    # ----- pages --------------------------------------------------------------

    def current_canvas(self):
        page = self.tab_view.get_selected_page()
        return page.get_child() if page else None

    def _canvas_call(self, method, *args):
        canvas = self.current_canvas()
        if canvas:
            getattr(canvas, method)(*args)

    def _next_page_title(self):
        titles = {self.tab_view.get_nth_page(i).get_title() for i in range(self.tab_view.get_n_pages())}
        n = 1
        while f"Page {n}" in titles:
            n += 1
        return f"Page {n}"

    def add_page(self, page=None, select=True):
        page = page or Page(self._next_page_title())
        canvas = InfiniteCanvas(page, self.tools, self._on_canvas_changed, on_press=self._on_any_press)
        tab = self.tab_view.append(canvas)
        tab.set_title(page.title)
        if select:
            self.tab_view.set_selected_page(tab)
        if self.tab_view.get_n_pages() > 1 and not self._bypass_close_confirm:
            self._dirty_changed(True)
        return tab

    def all_pages(self):
        return [self.tab_view.get_nth_page(i).get_child().page for i in range(self.tab_view.get_n_pages())]

    def _on_page_selected(self, *_):
        canvas = self.current_canvas()
        for i in range(self.tab_view.get_n_pages()):
            other = self.tab_view.get_nth_page(i).get_child()
            if other is not canvas:
                other.commit_text()  # text typed on a page you left is kept
        if canvas:
            canvas.update_cursor()
        self._update_history_actions()

    def _on_setup_menu(self, _view, page):
        if page is not None:
            self._menu_page = page

    def _close_tab(self, tab):
        if tab is not None:
            self.tab_view.close_page(tab)

    def _on_close_page(self, view, tab):
        canvas = tab.get_child()
        if self._bypass_close_confirm or not canvas.page.items:
            view.close_page_finish(tab, True)
            self._after_tab_closed(had_content=bool(canvas.page.items))
            return True

        dialog = Adw.AlertDialog(
            heading=f"Close “{tab.get_title()}”?",
            body="This page has drawings. You can't undo closing it.",
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("close", "Close Page")
        dialog.set_response_appearance("close", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")

        def on_response(_dialog, response):
            confirmed = response == "close"
            view.close_page_finish(tab, confirmed)
            if confirmed:
                self._after_tab_closed(had_content=True)

        dialog.connect("response", on_response)
        dialog.present(self)
        return True

    def _after_tab_closed(self, had_content):
        if had_content:
            self._dirty_changed(True)

        def ensure_page():
            if self.tab_view.get_n_pages() == 0:
                self.add_page()
            return GLib.SOURCE_REMOVE

        GLib.idle_add(ensure_page)

    def _rename_dialog(self, tab):
        if tab is None:
            return
        entry = Gtk.Entry(text=tab.get_title(), activates_default=True)
        dialog = Adw.AlertDialog(heading="Rename Page", extra_child=entry)
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("rename", "Rename")
        dialog.set_response_appearance("rename", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("rename")
        dialog.set_close_response("cancel")

        def apply(*_):
            name = entry.get_text().strip()
            if name and name != tab.get_title():
                tab.set_title(name)
                tab.get_child().page.title = name
                self._dirty_changed(True)

        def on_response(_dialog, response):
            if response == "rename":
                apply()

        dialog.connect("response", on_response)
        dialog.present(self)
        entry.grab_focus()
        entry.select_region(0, -1)

    # ----- history & editing --------------------------------------------------

    def _history(self, which):
        canvas = self.current_canvas()
        if canvas is None:
            return
        canvas.cancel_gesture()
        page = canvas.page
        if getattr(page, which)():
            canvas.queue_draw()
            self._on_canvas_changed()

    def _clear_page(self):
        canvas = self.current_canvas()
        if canvas is None:
            return
        canvas.cancel_gesture()
        if canvas.page.clear():
            canvas.queue_draw()
            self._on_canvas_changed()
            toast = Adw.Toast(title="Page cleared", button_label="Undo", action_name="win.undo", timeout=4)
            self.toasts.add_toast(toast)

    def _on_canvas_changed(self):
        self._dirty_changed(True)
        self._update_history_actions()

    def _update_history_actions(self):
        canvas = self.current_canvas()
        page = canvas.page if canvas else None
        self.lookup_action("undo").set_enabled(bool(page and page.can_undo()))
        self.lookup_action("redo").set_enabled(bool(page and page.can_redo()))
        self.lookup_action("clear-page").set_enabled(bool(page and page.items))

    def _dirty_changed(self, dirty):
        self.dirty = dirty
        name = self.file.get_basename() if self.file else "Unsaved Notebook"
        self.window_title.set_subtitle(f"• {name}" if dirty else name)
        self.set_title(f"{name} – Slate")

    # ----- keyboard: Space-to-pan ---------------------------------------------

    def _typing(self):
        canvas = self.current_canvas()
        return (self.get_visible_dialog() is not None or isinstance(self.get_focus(), Gtk.Editable)
                or (canvas is not None and canvas.is_editing_text()))

    def _set_space(self, held):
        if self.tools.space_held != held:
            self.tools.space_held = held
            canvas = self.current_canvas()
            if canvas:
                canvas.update_cursor()

    def _on_key_pressed(self, _ctrl, keyval, _keycode, state):
        if keyval in (Gdk.KEY_Shift_L, Gdk.KEY_Shift_R):
            self.tools.shift_held = True
        if keyval == Gdk.KEY_space and not self._typing():
            if not state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK):
                self._set_space(True)
                return True
        return False

    def _on_key_released(self, _ctrl, keyval, _keycode, _state):
        if keyval == Gdk.KEY_space:
            self._set_space(False)
        elif keyval in (Gdk.KEY_Shift_L, Gdk.KEY_Shift_R):
            self.tools.shift_held = False

    def _on_active_changed(self, *_):
        if not self.is_active():
            self._set_space(False)
            self.tools.shift_held = False

    # ----- file I/O -----------------------------------------------------------

    def _file_filters(self):
        slate_filter = Gtk.FileFilter(name="Slate Notebooks")
        slate_filter.add_pattern("*.slate")
        any_filter = Gtk.FileFilter(name="All Files")
        any_filter.add_pattern("*")
        store = Gio.ListStore.new(Gtk.FileFilter)
        store.append(slate_filter)
        store.append(any_filter)
        return store, slate_filter

    def save(self, then=None):
        if self.file is not None:
            self._write(self.file, then)
        else:
            self.save_as(then)

    def save_as(self, then=None):
        store, default = self._file_filters()
        dialog = Gtk.FileDialog(title="Save Notebook", modal=True, filters=store, default_filter=default)
        dialog.set_initial_name(self.file.get_basename() if self.file else "Notebook.slate")

        def done(dlg, result):
            try:
                gfile = dlg.save_finish(result)
            except GLib.Error:
                return  # cancelled
            path = gfile.get_path()
            if path and not path.endswith(".slate"):
                gfile = Gio.File.new_for_path(path + ".slate")
            self._write(gfile, then)

        dialog.save(self, None, done)

    def _write(self, gfile, then=None):
        for i in range(self.tab_view.get_n_pages()):
            self.tab_view.get_nth_page(i).get_child().cancel_gesture()
        selected = self.tab_view.get_selected_page()
        index = self.tab_view.get_page_position(selected) if selected else 0
        data = serialize_notebook(self.all_pages(), index)
        try:
            gfile.replace_contents(data, None, False, Gio.FileCreateFlags.REPLACE_DESTINATION, None)
        except GLib.Error as exc:
            self.toasts.add_toast(Adw.Toast(title=f"Could not save: {exc.message}"))
            return
        self.file = gfile
        self._dirty_changed(False)
        self.toasts.add_toast(Adw.Toast(title=f"Saved {gfile.get_basename()}", timeout=2))
        if then:
            then()

    def open_dialog(self):
        store, default = self._file_filters()
        dialog = Gtk.FileDialog(title="Open Notebook", modal=True, filters=store, default_filter=default)

        def done(dlg, result):
            try:
                gfile = dlg.open_finish(result)
            except GLib.Error:
                return
            self.load(gfile)

        dialog.open(self, None, done)

    def load(self, gfile):
        try:
            _ok, contents, _etag = gfile.load_contents(None)
            pages, selected = deserialize_notebook(bytes(contents))
        except (GLib.Error, ValueError) as exc:
            message = exc.message if isinstance(exc, GLib.Error) else str(exc)
            self.toasts.add_toast(Adw.Toast(title=f"Could not open {gfile.get_basename()}: {message}"))
            return False

        self._bypass_close_confirm = True
        try:
            for i in reversed(range(self.tab_view.get_n_pages())):
                self.tab_view.close_page(self.tab_view.get_nth_page(i))
            tabs = [self.add_page(page, select=False) for page in pages]
        finally:
            self._bypass_close_confirm = False
        self.tab_view.set_selected_page(tabs[selected])
        self.file = gfile
        self._dirty_changed(False)
        self._update_history_actions()
        return True

    def _confirm_discard(self, then):
        """Run `then` once unsaved changes are saved or explicitly discarded."""
        if not self.dirty:
            then()
            return
        dialog = Adw.AlertDialog(
            heading="Save Changes?",
            body="This notebook has unsaved changes. Changes which are not saved will be permanently lost.",
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("discard", "Discard")
        dialog.add_response("save", "Save")
        dialog.set_response_appearance("discard", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_response_appearance("save", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("save")
        dialog.set_close_response("cancel")

        def on_response(_dialog, response):
            if response == "discard":
                then()
            elif response == "save":
                self.save(then)

        dialog.connect("response", on_response)
        dialog.present(self)

    def _on_close_request(self, _window):
        if self._close_confirmed or not self.dirty:
            return False

        def really_close():
            self._close_confirmed = True
            self.close()

        self._confirm_discard(really_close)
        return True

    def _show_about(self):
        about = Adw.AboutDialog(
            application_name="Slate",
            application_icon="accessories-text-editor",
            version=__version__,
            comments="An infinite whiteboard for teaching with a drawing tablet.",
            license_type=Gtk.License.GPL_3_0,
        )
        about.present(self)
