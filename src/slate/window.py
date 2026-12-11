"""SlateWindow: home grid, tabs of infinite pages, saving files and export."""

import os

import cairo
from gi.repository import Adw, Gdk, Gio, GLib, Graphene, Gtk

from slate import __version__
from slate.canvas import InfiniteCanvas
from slate.export import NothingToExport, pdf_bytes, png_bytes
from slate.files import (ChangedOnDisk, Document, OldLibrary, Recent, read_notebook, safe_name, title_for,
                         write_atomic)
from slate.floatbar import FloatingToolbar
from slate.home import HomeView
from slate.images import ImageSource
from slate.layers import LayersPanel
from slate.media import MediaError, PdfDocument, prepare_image
from slate.model import ImageItem, Page
from slate.navigator import Navigator
from slate.toolopts import PAGES, ToolOptions
from slate.penclick import PenClickBridge
from slate.storage import serialize_notebook
from slate.tools import ToolState

AUTOSAVE_DELAY_MS = 1200


class SlateWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Slate")
        self.set_default_size(1280, 820)

        self.tools = ToolState()
        self.recent = Recent()
        self.old_library = OldLibrary()
        self._autosave_source = None
        self._hidden_toast = None
        self.clipboard = []  # copied canvas items, shared by all pages
        self._system_is_newer = False  # another app copied something after us
        self._system_clipboard = self.get_clipboard()
        self._system_clipboard.connect("changed", self._on_system_clipboard)
        self._close_confirmed = False
        self._menu_page = None

        self._install_actions()
        self._build_ui()
        self.pen_clicks = PenClickBridge(self, self.tab_view, on_tap=self._on_any_press)
        if self.recent.entries() or self.old_library.files():
            self.show_home()
        else:
            self.add_page()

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
        home_btn = Gtk.Button(icon_name="go-home-symbolic", tooltip_text="Home (Ctrl+H)", action_name="win.home",
                              focus_on_click=False)
        header.pack_start(home_btn)
        header.pack_start(new_btn)
        history = self.history_box = Gtk.Box(css_classes=["linked"])
        history.append(undo_btn)
        history.append(redo_btn)
        header.pack_start(history)

        # pack_end places widgets right-to-left
        menu = Gio.Menu()
        section = Gio.Menu()
        section.append("New Page", "win.new-page")
        section.append("Rename Page…", "win.rename-page")
        section.append("Clear Layer", "win.clear-page")
        section.append("Reset View", "win.reset-view")
        menu.append_section(None, section)
        section = Gio.Menu()
        section.append("Open…", "win.open")
        section.append("Save", "win.save")
        section.append("Save As…", "win.save-as")
        section.append("Save All Tabs as One File…", "win.export-tabs")
        menu.append_section(None, section)
        section = Gio.Menu()
        section.append("Export Page as PNG…", "win.export-png")
        section.append("Export Page as PDF…", "win.export-pdf")
        section.append("Export All Tabs as PDF…", "win.export-tabs-pdf")
        menu.append_section(None, section)
        section = Gio.Menu()
        section.append("About Slate", "win.about")
        menu.append_section(None, section)
        header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu, tooltip_text="Main Menu", primary=True))

        self.clear_button = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text="Clear Layer",
                                       action_name="win.clear-page")
        header.pack_end(self.clear_button)
        self.fullscreen_button = Gtk.Button(icon_name="view-fullscreen-symbolic", tooltip_text="Fullscreen (F11)",
                                            action_name="win.fullscreen", focus_on_click=False)
        header.pack_end(self.fullscreen_button)
        self.connect("notify::fullscreened", self._on_fullscreen_changed)
        self.layers_button = Gtk.ToggleButton(label="Layers", tooltip_text="Layers (Ctrl+L)",
                                              action_name="win.layers", focus_on_click=False)
        header.pack_end(self.layers_button)
        self.select_button = Gtk.ToggleButton(label="Select", focus_on_click=False, visible=False)
        self.select_button.connect("toggled", lambda b: self.home.set_selecting(b.get_active()))
        header.pack_end(self.select_button)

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

        tab_bar = self.tab_bar = Adw.TabBar(view=self.tab_view, autohide=False)
        tab_bar.set_end_action_widget(
            Gtk.Button(icon_name="list-add-symbolic", tooltip_text="New Page", action_name="win.new-page", css_classes=["flat"])
        )

        self.floatbar = FloatingToolbar(self.tools, on_tool_clicked=self._on_tool_button_clicked)
        self.options = ToolOptions(self.tools)
        bars = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, halign=Gtk.Align.CENTER,
                       valign=Gtk.Align.END, margin_bottom=16)
        # Actions for the current selection, shown only while there is one.
        actions = Gtk.Box(spacing=2, css_classes=["floating-toolbar"])
        for label, name, tip in (("Copy", "win.copy", "Copy (Ctrl+C)"),
                                 ("Paste", "win.paste", "Paste (Ctrl+V)"),
                                 ("Duplicate", "win.duplicate", "Duplicate (Ctrl+D)"),
                                 ("Delete", "win.delete-selection", "Delete selection (Delete)")):
            actions.append(Gtk.Button(label=label, action_name=name, tooltip_text=tip,
                                      focus_on_click=False, css_classes=["flat"]))
        self.selection_bar = Gtk.Revealer(child=actions, halign=Gtk.Align.CENTER,
                                          transition_type=Gtk.RevealerTransitionType.SLIDE_UP,
                                          transition_duration=160)
        bars.append(self.selection_bar)
        bars.append(self.options)
        bars.append(self.floatbar)
        canvas_area = Gtk.Overlay(child=self.tab_view)
        canvas_area.add_overlay(bars)
        self.layers_panel = LayersPanel({
            "select": self._select_layer,
            "toggle": self._toggle_layer,
            "add": lambda: self._layer_edit(lambda page: page.add_layer()),
            "up": lambda: self._layer_edit(lambda page: page.move_layer(page.layer, 1)),
            "down": lambda: self._layer_edit(lambda page: page.move_layer(page.layer, -1)),
            "rename": self._rename_layer,
            "delete": self._delete_layer,
        })
        canvas_area.add_overlay(self.layers_panel)
        self.navigator = Navigator(self.current_canvas)
        canvas_area.add_overlay(self.navigator)
        self.home = HomeView(self.new_page, self.open_dialog, self.open_paths, self._rename_file,
                             self._delete_files, self.forget_files, self._migrate_dialog)
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=120)
        self.stack.add_named(canvas_area, "editor")
        self.stack.add_named(self.home, "home")
        self.toasts = Adw.ToastOverlay(child=self.stack)
        # Drop pictures, PDFs or notebooks anywhere below the tab bar.
        drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        drop.set_gtypes([Gdk.Texture, Gdk.FileList])
        drop.connect("drop", self._on_drop)
        self.stack.add_controller(drop)

        toolbar_view = Adw.ToolbarView()
        toolbar_view.add_top_bar(header)
        toolbar_view.add_top_bar(tab_bar)
        toolbar_view.set_content(self.toasts)
        self.set_content(toolbar_view)

    def _install_actions(self):
        simple = {
            "fullscreen": lambda *_: self.toggle_fullscreen(),
            "home": lambda *_: self.toggle_home(),
            "new-page": lambda *_: self.new_page(),
            "close-page": lambda *_: self.in_editor() and self._close_tab(self.tab_view.get_selected_page()),
            "undo": lambda *_: self._history("undo"),
            "redo": lambda *_: self._history("redo"),
            "clear-page": lambda *_: self._clear_page(),
            "rename-page": lambda *_: self.in_editor() and self._rename_dialog(self.tab_view.get_selected_page()),
            "rename-menu-page": lambda *_: self._rename_dialog(self._menu_page or self.tab_view.get_selected_page()),
            "close-menu-page": lambda *_: self._close_tab(self._menu_page or self.tab_view.get_selected_page()),
            "save": lambda *_: self.save_current(),
            "save-as": lambda *_: self.save_current(choose=True),
            "export-tabs": lambda *_: self.export_dialog(),
            "open": lambda *_: self.open_dialog(),
            "reset-view": lambda *_: self._canvas_call("reset_view"),
            "zoom-in": lambda *_: self._canvas_call("zoom_center", 1.25),
            "zoom-out": lambda *_: self._canvas_call("zoom_center", 0.8),
            "zoom-100": lambda *_: self._zoom_actual_size(),
            "copy": lambda *_: self.copy(),
            "paste": lambda *_: self.paste(),
            "duplicate": lambda *_: self._canvas_call("duplicate_selection"),
            "delete-selection": lambda *_: self._canvas_call("delete_selection"),
            "select-all": lambda *_: self._canvas_call("select_all"),
            "export-png": lambda *_: self._export_image_dialog("png"),
            "export-pdf": lambda *_: self._export_image_dialog("pdf"),
            "export-tabs-pdf": lambda *_: self._export_image_dialog("pdf", all_tabs=True),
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

        layers = Gio.SimpleAction.new_stateful("layers", None, GLib.Variant("b", False))
        layers.connect("change-state", self._on_layers_state)
        self.add_action(layers)

        # Boolean options: activating the action toggles it.
        for name, attr in (("pressure", "pressure"), ("dashed", "dashed"), ("snap", "snap")):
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
            if self.tools.tool != "select":
                canvas.clear_selection()
            if self.tools.tool != "laser":
                canvas.clear_laser()
            canvas.update_cursor()
            canvas.queue_draw()  # show/hide the eraser outline
        if self.options.shown and self.options.current not in (self.tools.tool, "color"):
            self.options.hide_options()
        self._update_selection_bar()
        # Show the new tool's own color (the highlighter has a separate one).
        self.lookup_action("color").set_state(GLib.Variant("s", self.tools.color_key))
        self.floatbar.refresh()

    def _on_color_state(self, action, value):
        action.set_state(value)
        self.tools.color_key = value.get_string()
        self.floatbar.refresh()
        self._canvas_call("apply_tool_options", "color_key")
        # Picking a color while erasing implies you want to draw again.
        if self.tools.is_eraser:
            self.activate_action("win.tool", GLib.Variant("s", "pen"))

    def _option_setter(self, attr):
        """change-state handler that stores an option on ToolState."""
        def handler(action, value):
            action.set_state(value)
            setattr(self.tools, attr, value.unpack())
            self._canvas_call("apply_tool_options", attr)
        return handler

    def _on_tool_button_clicked(self, tool):
        if tool not in PAGES or (self.options.shown and self.options.current == tool):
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

    def _zoom_actual_size(self):
        canvas = self.current_canvas()
        if canvas:
            canvas.zoom_center(1.0 / canvas.page.scale)

    def _change_width(self, factor):
        self.floatbar.set_width(self.tools.base_width * factor)

    # ----- views --------------------------------------------------------------

    def toggle_fullscreen(self):
        if self.is_fullscreen():
            self.unfullscreen()
        else:
            self.fullscreen()

    def _on_fullscreen_changed(self, *_):
        # Also runs when the desktop changes the state itself.
        full = self.is_fullscreen()
        self.fullscreen_button.set_icon_name("view-restore-symbolic" if full else "view-fullscreen-symbolic")
        self.fullscreen_button.set_tooltip_text("Leave Fullscreen (F11)" if full else "Fullscreen (F11)")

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
        self._update_title()
        self._update_history_actions()
        self.navigator.refresh()

    def show_home(self):
        self.options.hide_options()
        self._set_space(False)
        self.flush(finish_input=True)
        self._set_view("home")
        self._refresh_home()

    def _refresh_home(self):
        count = len(self.old_library.files())
        what = "1 page" if count == 1 else f"{count} pages"
        self.home.banner.set_title(f"Choose a folder for {what} saved by the earlier version")
        self.home.banner.set_revealed(count > 0)
        self.home.refresh(self.recent.entries(), [d.path for d in self._documents() if d.path])

    def toggle_home(self):
        if self.in_editor():
            self.show_home()
        elif self.tab_view.get_n_pages():
            self._set_view("editor")

    def _update_title(self):
        canvas = self.current_canvas()
        if canvas is None:
            name, detail = "Home", "Home"
        else:
            name, path = canvas.page.title, canvas.document.path
            detail = name if path else f"{name} (not saved to a file)"
        self.window_title.set_subtitle(detail)
        self.window_title.set_tooltip_text(canvas.document.path if canvas else None)
        self.set_title(f"{name} – Slate")

    def _update_tabs(self):
        """A dot marks tabs with changes that aren't in any file."""
        for tab in self._tabs():
            document = tab.get_child().document
            title = f"• {document.page.title}" if document.unsaved else document.page.title
            if tab.get_title() != title:
                tab.set_title(title)
            tab.set_tooltip(GLib.markup_escape_text(document.path or "Not saved yet. Press Ctrl+S."))

    # ----- pages --------------------------------------------------------------

    def current_canvas(self):
        """The canvas being edited; None on the home view."""
        if not self.in_editor():
            return None
        page = self.tab_view.get_selected_page()
        return page.get_child() if page else None

    def _canvas_call(self, method, *args):
        canvas = self.current_canvas()
        if canvas:
            getattr(canvas, method)(*args)

    def _tabs(self):
        return [self.tab_view.get_nth_page(i) for i in range(self.tab_view.get_n_pages())]

    def _documents(self):
        return [tab.get_child().document for tab in self._tabs()]

    def _tab_for(self, path):
        path = os.path.realpath(path)
        return next((t for t in self._tabs() if t.get_child().document.path == path), None)

    def _next_page_title(self):
        titles = {d.page.title for d in self._documents()}
        titles.update(title_for(p) for p in self.recent.paths)
        n = 1
        while f"Page {n}" in titles:
            n += 1
        return f"Page {n}"

    def new_page(self):
        self.add_page()

    def add_page(self, page=None, select=True, document=None):
        if document is None:
            document = Document(page or Page(self._next_page_title()))
        page = document.page
        canvas = InfiniteCanvas(page, self.tools, lambda: self._on_canvas_changed(), on_press=self._on_any_press,
                                on_blocked=self._on_blocked, on_view=self.navigator.refresh,
                                on_selection=self._update_selection_bar)
        canvas.document = document
        tab = self.tab_view.append(canvas)
        tab.set_title(page.title)
        self._update_tabs()
        if select:
            self.tab_view.set_selected_page(tab)
            self._set_view("editor")
        return tab

    def open_paths(self, paths):
        """Open .slate files in tabs (or switch to tabs already open)."""
        first = None
        for path in paths:
            tab = self._tab_for(path)
            if tab is None:
                try:
                    pages, selected = read_notebook(path)
                except (OSError, ValueError) as exc:
                    self._toast(f"Could not open {os.path.basename(path)}: {getattr(exc, 'strerror', None) or exc}")
                    continue
                self.recent.add(path)
                if len(pages) == 1:
                    pages[0].title = title_for(path)
                    tab = self.add_page(select=False, document=Document(pages[0], path))
                else:
                    # A file holding several pages opens as copies, so saving one
                    # page can never overwrite the others.
                    tabs = [self.add_page(page, select=False) for page in pages]
                    tab = tabs[selected]
                    self._toast(f"Opened {len(pages)} pages as copies. Save each one to its own file.")
            first = first or tab
        if first is not None:
            self.tab_view.set_selected_page(first)
            self._set_view("editor")
        return first is not None

    def all_pages(self):
        return [t.get_child().page for t in self._tabs()]

    def _on_page_selected(self, *_):
        selected = self.tab_view.get_selected_page()
        for tab in self._tabs():
            if tab is not selected:
                tab.get_child().commit_text()  # text typed on a page you left is kept
                tab.get_child().clear_selection()
                tab.get_child().clear_laser()
        canvas = self.current_canvas()
        if canvas:
            canvas.update_cursor()
        self._update_title()
        self._update_history_actions()
        self.navigator.refresh()

    def _on_setup_menu(self, _view, page):
        if page is not None:
            self._menu_page = page

    def _close_tab(self, tab):
        if tab is not None:
            self.tab_view.close_page(tab)

    def _on_close_page(self, view, tab):
        canvas = tab.get_child()
        canvas.cancel_gesture()

        def go_home_if_empty():
            if self.tab_view.get_n_pages() == 0 and self.in_editor():
                self.show_home()
            return GLib.SOURCE_REMOVE

        def finish(close):
            view.close_page_finish(tab, close)
            if close:
                GLib.idle_add(go_home_if_empty)

        if getattr(canvas, "discard", False):
            finish(True)
            return True
        self._save_canvas(canvas)
        if not canvas.document.unsaved:
            finish(True)
        else:
            self._ask_to_save(canvas, lambda: finish(True), lambda: finish(True), lambda: finish(False))
        return True

    def _ask_to_save(self, canvas, saved, discard, cancel):
        """Save / Discard / Cancel for a canvas with changes not in a file."""
        body = ("Its latest changes couldn't be written to the file. Save a copy somewhere else?"
                if canvas.document.path else "It hasn't been saved to a file. Discarding loses it.")
        dialog = Adw.AlertDialog(heading=f"Save “{canvas.page.title}”?", body=body)
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("discard", "Discard")
        dialog.add_response("save", "Save As…")
        dialog.set_response_appearance("discard", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_response_appearance("save", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("save")
        dialog.set_close_response("cancel")

        def on_response(_dialog, response):
            if response == "save":
                self._save_as_dialog(canvas, saved, cancel)
            elif response == "discard":
                discard()
            else:
                cancel()

        dialog.connect("response", on_response)
        dialog.present(self)

    # ----- saving -------------------------------------------------------------

    def _toast(self, message):
        self.toasts.add_toast(Adw.Toast(title=message, use_markup=False))

    def save_current(self, choose=False):
        """Ctrl+S / Save As."""
        canvas = self.current_canvas()
        if canvas is None:
            return
        canvas.cancel_gesture()
        if not choose and canvas.document.path and self._save_canvas(canvas):
            self.toasts.add_toast(Adw.Toast(title=f"Saved {canvas.page.title}", use_markup=False, timeout=2))
        else:
            self._save_as_dialog(canvas)

    def _slate_filters(self):
        slate_filter = Gtk.FileFilter(name="Slate Files")
        slate_filter.add_suffix("slate")
        store = Gio.ListStore.new(Gtk.FileFilter)
        store.append(slate_filter)
        return store, slate_filter

    def _initial_folder(self, dialog):
        if self.recent.folder and os.path.isdir(self.recent.folder):
            dialog.set_initial_folder(Gio.File.new_for_path(self.recent.folder))

    def _choose_save_path(self, title, name, chosen, cancelled=None):
        store, default = self._slate_filters()
        dialog = Gtk.FileDialog(title=title, modal=True, filters=store, default_filter=default,
                                initial_name=f"{safe_name(name)}.slate")
        self._initial_folder(dialog)

        def done(dlg, result):
            try:
                path = dlg.save_finish(result).get_path()
            except GLib.Error:
                path = None
            if path is None:
                if cancelled:
                    cancelled()
                return
            chosen(path if path.lower().endswith(".slate") else path + ".slate")

        dialog.save(self, None, done)

    def _save_as_dialog(self, canvas, saved=None, cancelled=None):
        def chosen(path):
            if self.save_to(canvas, path):
                if saved:
                    saved()
            elif cancelled:
                cancelled()

        self._choose_save_path("Save Page", canvas.page.title, chosen, cancelled)

    def save_to(self, canvas, path):
        """Save a canvas to `path`, which it uses from now on."""
        other = self._tab_for(path)
        if other is not None and other.get_child() is not canvas:
            self._toast("That file is open in another tab. Choose a different name.")
            return False
        canvas.cancel_gesture()
        try:
            canvas.document.save_as(path, canvas.overrides_for_save())
        except OSError as exc:
            self._toast(f"Could not save: {exc.strerror or exc}")
            return False
        canvas.warning = None
        self.recent.add(canvas.document.path)
        self._update_tabs()
        self._update_title()
        return True

    def _save_canvas(self, canvas):
        """Update the canvas's file, if it has one. False if that failed."""
        try:
            if canvas.document.save(canvas.overrides_for_save()):
                self._update_tabs()
        except ChangedOnDisk:
            self._warn_once(canvas, f"“{canvas.page.title}” was changed or moved outside Slate. "
                                    "Not overwriting it. Use Save As (Ctrl+Shift+S).")
            return False
        except OSError as exc:
            self._warn_once(canvas, f"Could not save “{canvas.page.title}”: {exc.strerror or exc}")
            return False
        canvas.warning = None
        return True

    def _warn_once(self, canvas, message):
        if getattr(canvas, "warning", None) != message:
            canvas.warning = message
            self._toast(message)

    def flush(self, finish_input=False):
        """Update every file now. Returns False if any could not be written."""
        if self._autosave_source is not None:
            GLib.source_remove(self._autosave_source)
            self._autosave_source = None
        ok = True
        for tab in self._tabs():
            canvas = tab.get_child()
            if finish_input:
                canvas.cancel_gesture()
            ok = self._save_canvas(canvas) and ok
        return ok

    def _schedule_autosave(self):
        if self._autosave_source is None:
            self._autosave_source = GLib.timeout_add(AUTOSAVE_DELAY_MS, self._autosave)

    def _autosave(self):
        if any(tab.get_child().is_busy() for tab in self._tabs()):
            return GLib.SOURCE_CONTINUE  # don't stall a stroke; try again shortly
        self._autosave_source = None
        self.flush()
        return GLib.SOURCE_REMOVE

    # ----- rename, remove, delete ----------------------------------------------

    def _ask_name(self, current, apply, heading="Rename Page"):
        entry = Gtk.Entry(text=current, activates_default=True)
        dialog = Adw.AlertDialog(heading=heading, extra_child=entry)
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("rename", "Rename")
        dialog.set_response_appearance("rename", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("rename")
        dialog.set_close_response("cancel")

        def on_response(_dialog, response):
            name = entry.get_text().strip()
            if response == "rename" and name and name != current:
                apply(name)

        dialog.connect("response", on_response)
        dialog.present(self)
        entry.grab_focus()
        entry.select_region(0, -1)

    def rename_file(self, path, name):
        """Rename a file on disk (never over another one). Returns success."""
        target = os.path.join(os.path.dirname(path), f"{safe_name(name)}.slate")
        tab = self._tab_for(path)
        if tab is not None and not self._save_canvas(tab.get_child()):
            return False
        try:
            if os.path.exists(target):
                raise FileExistsError(17, "a file with that name already exists")
            os.rename(path, target)
        except OSError as exc:
            self._toast(f"Could not rename: {exc.strerror or exc}")
            return False
        self.recent.rename(path, target)
        if tab is not None:
            canvas = tab.get_child()
            canvas.document.moved_to(target)
            canvas.page.title = title_for(target)
            self._save_canvas(canvas)
            self._update_tabs()
            self._update_title()
        return True

    def _rename_tab(self, tab, name):
        canvas = tab.get_child()
        if canvas.document.path:
            self.rename_file(canvas.document.path, name)
            return
        canvas.page.title = name  # the suggested file name when it is saved
        canvas.document.renamed = True
        self._update_tabs()
        self._update_title()

    def _rename_dialog(self, tab):
        if tab is not None:
            self._ask_name(tab.get_child().page.title, lambda name: self._rename_tab(tab, name))

    def _rename_file(self, path):
        """Rename from the home view."""
        def apply(name):
            self.rename_file(path, name)
            self._refresh_home()

        self._ask_name(title_for(path), apply)

    def forget_files(self, paths):
        """Take files off Home without touching them."""
        for path in paths:
            self.recent.remove(path)
        self.select_button.set_active(False)
        self._refresh_home()

    def _delete_files(self, paths):
        what = f"“{title_for(paths[0])}”" if len(paths) == 1 else f"{len(paths)} files"
        dialog = Adw.AlertDialog(heading=f"Delete {what}?", body="Deleted files are moved to the trash.")
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("delete", "Delete")
        dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")

        def on_response(_dialog, response):
            if response == "delete":
                self.delete_now(paths)

        dialog.connect("response", on_response)
        dialog.present(self)

    def delete_now(self, paths):
        for path in paths:
            tab = self._tab_for(path)
            try:
                Gio.File.new_for_path(path).trash(None)
            except GLib.Error as exc:
                self._toast(f"Could not move {os.path.basename(path)} to the trash: {exc.message}")
                continue
            self.recent.remove(path)
            if tab is not None:
                tab.get_child().discard = True  # don't write it back
                self.tab_view.close_page(tab)
        self.select_button.set_active(False)
        self.show_home()

    # ----- canvases from the earlier version ------------------------------------

    def _migrate_dialog(self):
        dialog = Gtk.FileDialog(title="Folder for Your Pages", modal=True)
        self._initial_folder(dialog)

        def done(dlg, result):
            try:
                folder = dlg.select_folder_finish(result).get_path()
            except GLib.Error:
                return
            if folder:
                self.migrate_to(folder)

        dialog.select_folder(self, None, done)

    def migrate_to(self, folder):
        done, failed = self.old_library.migrate(folder)
        for path in done:
            self.recent.add(path)
        message = f"Saved {len(done)} to {os.path.basename(folder) or folder}"
        if failed:
            message += f". {failed} could not be converted and were left where they are"
        self._toast(message)
        self._refresh_home()

    # ----- layers -------------------------------------------------------------

    def _on_layers_state(self, action, value):
        action.set_state(value)
        self.layers_panel.set_visible(value.get_boolean())
        self._refresh_layers()

    def _refresh_layers(self):
        if self.layers_panel.get_visible():
            canvas = self.current_canvas()
            self.layers_panel.refresh(canvas.page if canvas else None)

    def _layer_edit(self, change):
        """Apply a change to the current page's layers and update everything."""
        canvas = self.current_canvas()
        if canvas is None:
            return
        canvas.cancel_gesture()  # typed text stays on the layer it was typed on
        canvas.clear_selection()  # a selection belongs to one layer
        change(canvas.page)
        canvas.queue_draw()
        self._on_canvas_changed()

    def _select_layer(self, layer):
        self._layer_edit(lambda page: page.set_active(layer))

    def _toggle_layer(self, layer):
        self._layer_edit(lambda page: page.set_layer_visible(layer, not layer.visible))

    def _rename_layer(self):
        canvas = self.current_canvas()
        if canvas is None:
            return
        layer = canvas.page.layer
        self._ask_name(layer.name, lambda name: self._layer_edit(lambda page: page.rename_layer(layer, name)),
                       heading="Rename Layer")

    def _delete_layer(self):
        canvas = self.current_canvas()
        if canvas is None or len(canvas.page.layers) < 2:
            return
        layer = canvas.page.layer
        self._layer_edit(lambda page: page.delete_layer(layer))
        self.toasts.add_toast(Adw.Toast(title=f"Deleted “{layer.name}”", use_markup=False,
                                        button_label="Undo", action_name="win.undo", timeout=5))

    def _on_blocked(self):
        if self._hidden_toast is None:
            self._hidden_toast = Adw.Toast(title="This layer is hidden. Show it to edit it.", timeout=3)
        self.toasts.add_toast(self._hidden_toast)

    # ----- history & editing --------------------------------------------------

    def _history(self, which):
        canvas = self.current_canvas()
        if canvas is None:
            return
        canvas.cancel_gesture()
        canvas.clear_selection()
        page = canvas.page
        if getattr(page, which)():
            canvas.queue_draw()
            self._on_canvas_changed()

    def _clear_page(self):
        canvas = self.current_canvas()
        if canvas is None:
            return
        canvas.cancel_gesture()
        canvas.clear_selection()
        if canvas.page.clear():
            canvas.queue_draw()
            self._on_canvas_changed()
            toast = Adw.Toast(title="Layer cleared", button_label="Undo", action_name="win.undo", timeout=4)
            self.toasts.add_toast(toast)

    def _on_canvas_changed(self):
        self._schedule_autosave()
        self._update_tabs()
        self._update_history_actions()

    def _update_history_actions(self):
        canvas = self.current_canvas()
        page = canvas.page if canvas else None
        self.lookup_action("undo").set_enabled(bool(page and page.can_undo()))
        self.lookup_action("redo").set_enabled(bool(page and page.can_redo()))
        self.lookup_action("clear-page").set_enabled(bool(page and page.items and page.layer.visible))
        self._refresh_layers()
        for name in ("export-png", "export-pdf", "select-all"):
            self.lookup_action(name).set_enabled(page is not None)
        self.lookup_action("export-tabs-pdf").set_enabled(self.tab_view.get_n_pages() > 0)
        self._update_selection_bar()

    def _update_selection_bar(self):
        canvas = self.current_canvas()
        selected = bool(canvas and canvas.selection)
        can_paste = bool(canvas and (self.clipboard or self._system_has_media()))
        # Also offered with the Select tool and something copied, so the pen can paste.
        self.selection_bar.set_reveal_child(selected or (can_paste and self.tools.tool == "select"))
        for name in ("copy", "duplicate", "delete-selection"):
            self.lookup_action(name).set_enabled(selected)
        self.lookup_action("paste").set_enabled(can_paste)

    # ----- copy & paste -------------------------------------------------------

    def copy(self):
        canvas = self.current_canvas()
        items = canvas.copy_selection() if canvas else []
        if not items:
            return
        self.clipboard = items
        # Take over the system clipboard so an older picture there isn't pasted instead.
        marker = Gdk.ContentProvider.new_for_bytes("application/x-slate-items", GLib.Bytes.new(b"1"))
        self._system_clipboard.set_content(marker)
        self._system_is_newer = False
        self._update_selection_bar()
        what = "1 item" if len(items) == 1 else f"{len(items)} items"
        self.toasts.add_toast(Adw.Toast(title=f"Copied {what}", timeout=2))

    def paste(self):
        """Paste Slate items, or pictures and PDFs copied from another app."""
        canvas = self.current_canvas()
        if canvas is None:
            return
        clipboard = self._system_clipboard
        formats = clipboard.get_formats()
        ours = formats.contain_mime_type("application/x-slate-items")
        if not ours and self._system_has_media() and (self._system_is_newer or not self.clipboard):
            at = canvas.hover_point()  # where the pointer is now, not when the data arrives
            if self._system_has_files():
                clipboard.read_value_async(Gdk.FileList, GLib.PRIORITY_DEFAULT, None,
                                           self._on_files_pasted, (canvas, at))
            elif formats.contain_mime_type("application/pdf"):
                clipboard.read_async(["application/pdf"], GLib.PRIORITY_DEFAULT, None,
                                     self._on_pdf_pasted, (canvas, at))
            else:
                clipboard.read_texture_async(None, self._on_texture_pasted, (canvas, at))
        elif self.clipboard:
            # Switch to Select so the pasted items can be moved straight away.
            self.activate_action("win.tool", GLib.Variant("s", "select"))
            canvas.paste_items(self.clipboard)

    def _on_system_clipboard(self, clipboard):
        if not clipboard.is_local():
            self._system_is_newer = True
        self._update_selection_bar()

    def _system_has_files(self):
        # Other apps advertise mime types only; add what GTK can decode them to.
        formats = self._system_clipboard.get_formats().union_deserialize_gtypes()
        return formats.contain_gtype(Gdk.FileList)

    def _system_has_media(self):
        mime_types = self._system_clipboard.get_formats().get_mime_types() or []
        if any(m.startswith("image/") or m == "application/pdf" for m in mime_types):
            return True
        formats = self._system_clipboard.get_formats().union_deserialize_gtypes()
        gtypes = formats.get_gtypes()
        if isinstance(gtypes, tuple):
            gtypes = gtypes[0]
        # is_a: a texture set within this process is a subclass of Gdk.Texture
        return (formats.contain_gtype(Gdk.FileList)
                or any(t.is_a(Gdk.Texture.__gtype__) for t in gtypes or []))

    def _on_texture_pasted(self, clipboard, result, target):
        try:
            texture = clipboard.read_texture_finish(result)
        except GLib.Error as exc:
            self._toast(f"Could not paste: {exc.message}")
            return
        if texture is not None:
            self.insert_media([("picture", texture.save_to_png_bytes().get_data())], *target)

    def _on_files_pasted(self, clipboard, result, target):
        try:
            files = clipboard.read_value_finish(result).get_files()
        except GLib.Error as exc:
            self._toast(f"Could not paste: {exc.message}")
            return
        self.insert_media(self._read_files(files), *target)

    def _on_pdf_pasted(self, clipboard, result, target):
        try:
            stream, _mime = clipboard.read_finish(result)
        except GLib.Error as exc:
            self._toast(f"Could not paste: {exc.message}")
            return
        buffer = Gio.MemoryOutputStream.new_resizable()

        def done(output, splice_result):
            try:
                output.splice_finish(splice_result)
            except GLib.Error as exc:
                self._toast(f"Could not paste: {exc.message}")
                return
            self.insert_media([("PDF", output.steal_as_bytes().get_data())], *target)

        flags = Gio.OutputStreamSpliceFlags.CLOSE_SOURCE | Gio.OutputStreamSpliceFlags.CLOSE_TARGET
        buffer.splice_async(stream, flags, GLib.PRIORITY_DEFAULT, None, done)

    # ----- pictures & PDFs ----------------------------------------------------

    def _read_files(self, files):
        """[(name, bytes)] for the files that can be read."""
        loaded = []
        for gfile in files:
            try:
                _ok, contents, _etag = gfile.load_contents(None)
            except GLib.Error as exc:
                self._toast(f"Could not open {gfile.get_basename()}: {exc.message}")
                continue
            loaded.append((gfile.get_basename(), bytes(contents)))
        return loaded

    def _on_drop(self, _target, value, x, y):
        canvas = self.current_canvas()
        at = None
        if canvas is not None:
            ok, point = self.stack.compute_point(canvas, Graphene.Point().init(x, y))
            if ok:
                at = canvas.screen_to_world(point.x, point.y)
        notebooks = []
        if isinstance(value, Gdk.Texture):
            media = [("picture", value.save_to_png_bytes().get_data())]
        else:
            dropped = value.get_files()
            notebooks = [f.get_path() for f in dropped
                         if f.get_path() and f.get_basename().lower().endswith(".slate")]
            media = self._read_files([f for f in dropped if f.get_path() not in notebooks])
        if media:
            if canvas is None:  # dropped on Home
                self.new_page()
                canvas = self.current_canvas()
            self.insert_media(media, canvas, at)
        if notebooks:
            self.open_paths(notebooks)
        return bool(media or notebooks)

    def insert_media(self, files, canvas, at=None):
        """Add pictures and PDFs to a canvas, side by side starting at `at`.

        Returns True if at least one could be used.
        """
        if canvas is not self.current_canvas():
            return False  # the user moved on while the data was being read
        used = False
        for name, data in files:
            if data[:5] == b"%PDF-":
                width = self._insert_pdf(name, data, canvas, at)
            else:
                width = self._insert_picture(name, data, canvas, at)
            if width is None:
                continue
            used = True
            if at is not None or len(files) > 1:
                view_width, view_height = canvas.view_size()
                base = at or canvas.screen_to_world(view_width / 2, view_height / 2)
                at = (base[0] + width + 24 / canvas.page.scale, base[1])
        return used

    def _insert_picture(self, name, data, canvas, at):
        try:
            data, width, height = prepare_image(data)
        except MediaError as exc:
            self._toast(f"Could not add {name}: {exc}")
            return None
        self.activate_action("win.tool", GLib.Variant("s", "select"))
        canvas.paste_image(ImageSource.from_bytes(data), width, height, at)
        return canvas.selection[0].width if canvas.selection else 0.0

    def _insert_pdf(self, name, data, canvas, at):
        """Stack the PDF's pages on the current layer, one selectable item each.

        Pages are rendered one per idle step. Returns the width used, or None.
        """
        try:
            document = PdfDocument(data)
        except MediaError as exc:
            self._toast(f"Could not add {name}: {exc}")
            return None
        if not canvas.page.layer.visible:
            self._on_blocked()
            return None
        layer, scale = canvas.page.layer, canvas.page.scale
        view_width, view_height = canvas.view_size()
        # Like pictures: natural size on screen (96 dpi), shrunk to fit the view,
        # whatever the current zoom. `unit` is world units per PDF point.
        on_screen = document.page_size(0)[0] * 4 / 3
        unit = 4 / 3 * min(1.0, 0.8 * view_width / on_screen) / scale
        if at is None:
            centre_x, top = canvas.screen_to_world(view_width / 2, 24)
        else:
            centre_x, top = at[0], at[1] - 40 / scale
        progress = Adw.Toast(title=f"Adding {name}…", use_markup=False, timeout=0)
        self.toasts.add_toast(progress)
        self.activate_action("win.tool", GLib.Variant("s", "select"))
        pages = []

        def step():
            if all(tab.get_child() is not canvas for tab in self._tabs()):
                progress.dismiss()  # its tab was closed
                return GLib.SOURCE_REMOVE
            index = len(pages)
            try:
                png, pixel_width, pixel_height, width_pt, height_pt = document.render(index)
            except (MemoryError, OSError, cairo.Error, GLib.Error) as exc:
                progress.dismiss()
                self._toast(f"Could not add page {index + 1} of {name}: {exc}")
                return GLib.SOURCE_REMOVE
            width, height = width_pt * unit, height_pt * unit
            y = pages[-1].max_y + 24 * unit if pages else top
            pages.append(ImageItem(ImageSource.from_bytes(png), centre_x - width / 2, y, width, height,
                                   pixel_width, pixel_height, paper=True))
            progress.set_title(f"Adding {name}: {index + 1} of {document.page_count}")
            if len(pages) < document.page_count:
                return GLib.SOURCE_CONTINUE
            progress.dismiss()
            canvas.add_pages(layer, pages)
            return GLib.SOURCE_REMOVE

        GLib.idle_add(step)
        return document.page_size(0)[0] * unit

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
        # Not application accelerators: those would steal Ctrl+C/V from text fields.
        modifiers = state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK
                             | Gdk.ModifierType.ALT_MASK)
        if modifiers == Gdk.ModifierType.CONTROL_MASK and self.in_editor() and not self._typing():
            if keyval in (Gdk.KEY_c, Gdk.KEY_C):
                self.copy()
                return True
            if keyval in (Gdk.KEY_v, Gdk.KEY_V):
                self.paste()
                return True
        if keyval == Gdk.KEY_space and self.in_editor() and not self._typing():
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

    def export_dialog(self):
        """Save every open tab together in one file, to share."""
        if not self.tab_view.get_n_pages():
            self._toast("Open the pages you want to include first")
            return
        self._choose_save_path("Save All Tabs as One File", "Notebook", self.export)

    def export(self, path):
        if self._tab_for(path) is not None:
            self._toast("That file is open in a tab. Choose a different name.")
            return False
        self.flush(finish_input=True)
        selected = self.tab_view.get_selected_page()
        index = self.tab_view.get_page_position(selected) if selected else 0
        try:
            write_atomic(path, serialize_notebook(self.all_pages(), index))
        except OSError as exc:
            self._toast(f"Could not save: {exc.strerror or exc}")
            return False
        self.toasts.add_toast(Adw.Toast(title=f"Saved {os.path.basename(path)}", use_markup=False, timeout=2))
        return True

    def _export_image_dialog(self, kind, all_tabs=False):
        canvas = self.current_canvas()
        if not all_tabs and canvas is None:
            return
        self.flush(finish_input=True)
        pages = self.all_pages() if all_tabs else [canvas.page]
        name = "Notebook" if all_tabs else pages[0].title.replace("/", "-")
        file_filter = Gtk.FileFilter(name=f"{kind.upper()} files")
        file_filter.add_suffix(kind)
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(file_filter)
        dialog = Gtk.FileDialog(title=f"Export as {kind.upper()}", modal=True, filters=filters,
                                default_filter=file_filter, initial_name=f"{name}.{kind}")

        def done(dlg, result):
            try:
                gfile = dlg.save_finish(result)
            except GLib.Error:
                return  # cancelled
            path = gfile.get_path()
            if path and not path.lower().endswith(f".{kind}"):
                gfile = Gio.File.new_for_path(f"{path}.{kind}")
            self.export_image(gfile, kind, pages)

        dialog.save(self, None, done)

    def export_image(self, gfile, kind, pages):
        try:
            data = png_bytes(pages[0]) if kind == "png" else pdf_bytes(pages)
            gfile.replace_contents(data, None, False, Gio.FileCreateFlags.REPLACE_DESTINATION, None)
        except NothingToExport as exc:
            self._toast(f"Nothing to export: {exc}")
            return False
        except (GLib.Error, MemoryError, OSError, cairo.Error) as exc:
            self._toast(f"Could not export: {getattr(exc, 'message', exc)}")
            return False
        self.toasts.add_toast(Adw.Toast(title=f"Exported {gfile.get_basename()}", use_markup=False, timeout=3))
        return True

    def open_dialog(self):
        store, default = self._slate_filters()
        both = Gtk.FileFilter(name="Slate Files, PDFs and Pictures")
        for suffix in ("slate", "pdf", "png", "jpg", "jpeg", "webp", "gif"):
            both.add_suffix(suffix)
        store.insert(0, both)
        dialog = Gtk.FileDialog(title="Open", modal=True, filters=store, default_filter=both)
        self._initial_folder(dialog)

        def done(dlg, result):
            try:
                gfile = dlg.open_finish(result)
            except GLib.Error:
                return
            self.load(gfile)

        dialog.open(self, None, done)

    def load(self, gfile):
        """Open a .slate file, or add a PDF or picture to the current page."""
        if gfile.get_basename().lower().endswith(".slate"):
            if gfile.get_path() is None:
                self._toast("Only files on this computer can be opened")
                return False
            return self.open_paths([gfile.get_path()])
        files = self._read_files([gfile])
        if not files:
            return False
        if self.current_canvas() is None:
            self.new_page()
        return self.insert_media(files, self.current_canvas())

    def _on_close_request(self, _window):
        if self._close_confirmed:
            return False
        self.flush(finish_input=True)
        pending = [t for t in self._tabs() if t.get_child().document.unsaved]
        if not pending:
            return False
        tab = pending[0]  # ask about one at a time; Cancel stops quitting
        self.tab_view.set_selected_page(tab)
        self._set_view("editor")
        canvas = tab.get_child()

        def discard():
            canvas.discard = True
            self.tab_view.close_page(tab)
            self.close()

        self._ask_to_save(canvas, saved=self.close, discard=discard, cancel=lambda: None)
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
