"""Which file each tab is saved in, and keeping those files up to date.

A new page has no file until the user picks one. From then on it is written
automatically shortly after each change. Anything that would be lost by
closing a tab or quitting is asked about first.
"""

import os

from gi.repository import Adw, GLib

from slate.core.files import ChangedOnDisk, Document, read_notebook, safe_name, title_for
from slate.window import dialogs

AUTOSAVE_DELAY_MS = 1200


class Documents:
    def __init__(self, window):
        self.window = window
        self._autosave = None  # GLib timer id
        self._quit_confirmed = False

    # ----- opening --------------------------------------------------------------

    def open(self, paths):
        """Open .slate files in tabs, or switch to tabs already showing them."""
        window, first = self.window, None
        for path in paths:
            tab = window.tab_for(path)
            if tab is None:
                tab = self._open_one(path)
            first = first or tab
        if first is not None:
            window.show_tab(first)
        return first is not None

    def _open_one(self, path):
        window = self.window
        try:
            pages, selected = read_notebook(path)
        except (OSError, ValueError) as exc:
            window.toast(f"Could not open {os.path.basename(path)}: {getattr(exc, 'strerror', None) or exc}")
            return None
        window.recent.add(path)
        if len(pages) == 1:
            pages[0].title = title_for(path)
            return window.add_page(document=Document(pages[0], path), select=False)
        # A file holding several pages opens as copies, so that saving one
        # page can never overwrite the others.
        tabs = [window.add_page(document=Document(page), select=False) for page in pages]
        window.toast(f"Opened {len(pages)} pages as copies. Save each one to its own file.")
        return tabs[selected]

    # ----- saving -----------------------------------------------------------------

    def save_current(self, choose=False):
        """Ctrl+S, or Save As when `choose` is set."""
        canvas = self.window.current_canvas()
        if canvas is None:
            return
        canvas.cancel_gesture()
        if not choose and canvas.document.path and self.update_file(canvas):
            self.window.toast(f"Saved {canvas.page.title}", timeout=2)
        else:
            self.choose_file(canvas)

    def choose_file(self, canvas, saved=None, cancelled=None):
        def chosen(path):
            if self.save_to(canvas, path):
                if saved:
                    saved()
            elif cancelled:
                cancelled()

        dialogs.choose_save_path(self.window, "Save Page", canvas.page.title, "slate", chosen, cancelled)

    def save_to(self, canvas, path):
        """Save a canvas to `path`, which it keeps using from now on."""
        window = self.window
        other = window.tab_for(path)
        if other is not None and other.get_child() is not canvas:
            window.toast("That file is open in another tab. Choose a different name.")
            return False
        canvas.cancel_gesture()
        try:
            canvas.document.save_as(path, canvas.editor.overrides_for_save())
        except OSError as exc:
            window.toast(f"Could not save: {exc.strerror or exc}")
            return False
        canvas.save_warning = None
        window.recent.add(canvas.document.path)
        window.update_titles()
        return True

    def update_file(self, canvas):
        """Write changes to the canvas's file, if it has one. False on failure."""
        try:
            if canvas.document.save(canvas.editor.overrides_for_save()):
                self.window.update_titles()
        except ChangedOnDisk:
            self._warn_once(canvas, f"“{canvas.page.title}” was changed or moved outside Slate. "
                                    "Not overwriting it. Use Save As (Ctrl+Shift+S).")
            return False
        except OSError as exc:
            self._warn_once(canvas, f"Could not save “{canvas.page.title}”: {exc.strerror or exc}")
            return False
        canvas.save_warning = None
        return True

    def _warn_once(self, canvas, message):
        if canvas.save_warning != message:
            canvas.save_warning = message
            self.window.toast(message)

    def flush(self, finish_input=False):
        """Update every file now. False if any could not be written."""
        if self._autosave is not None:
            GLib.source_remove(self._autosave)
            self._autosave = None
        ok = True
        for canvas in self.window.canvases():
            if finish_input:
                canvas.cancel_gesture()
            ok = self.update_file(canvas) and ok
        return ok

    def schedule_autosave(self):
        if self._autosave is None:
            self._autosave = GLib.timeout_add(AUTOSAVE_DELAY_MS, self._on_autosave)

    def _on_autosave(self):
        if any(canvas.is_busy() for canvas in self.window.canvases()):
            return GLib.SOURCE_CONTINUE  # don't stall a stroke; try again shortly
        self._autosave = None
        self.flush()
        return GLib.SOURCE_REMOVE

    # ----- renaming -------------------------------------------------------------------

    def rename_file(self, path, name):
        """Rename a file on disk, never over another one. Returns success."""
        window = self.window
        target = os.path.join(os.path.dirname(path), f"{safe_name(name)}.slate")
        tab = window.tab_for(path)
        if tab is not None and not self.update_file(tab.get_child()):
            return False
        try:
            if os.path.exists(target):
                raise FileExistsError(17, "a file with that name already exists")
            os.rename(path, target)
        except OSError as exc:
            window.toast(f"Could not rename: {exc.strerror or exc}")
            return False
        window.recent.rename(path, target)
        if tab is not None:
            canvas = tab.get_child()
            canvas.document.moved_to(target)
            canvas.page.title = title_for(target)
            self.update_file(canvas)
            window.update_titles()
        return True

    def rename_tab(self, tab, name):
        canvas = tab.get_child()
        if canvas.document.path:
            self.rename_file(canvas.document.path, name)
            return
        canvas.page.title = name  # becomes the suggested file name
        canvas.document.renamed = True
        self.window.update_titles()

    def ask_rename_tab(self, tab):
        if tab is not None:
            dialogs.ask_name(self.window, "Rename Page", tab.get_child().page.title,
                             lambda name: self.rename_tab(tab, name))

    # ----- closing and quitting -----------------------------------------------------

    def on_close_page(self, tab_view, tab):
        """Adw.TabView "close-page": we must answer with close_page_finish()."""
        window, canvas = self.window, tab.get_child()
        canvas.cancel_gesture()

        def finish(close):
            tab_view.close_page_finish(tab, close)
            if close:
                GLib.idle_add(window.go_home_if_no_tabs)

        if not canvas.discard_on_close:
            self.update_file(canvas)
            if canvas.document.unsaved:
                self._ask_to_save(canvas, saved=lambda: finish(True), discard=lambda: finish(True),
                                  cancel=lambda: finish(False))
                return True
        finish(True)
        return True

    def on_close_window(self, _window):
        """Return True to keep the window open while we ask about unsaved pages."""
        if self._quit_confirmed:
            return False
        self.flush(finish_input=True)
        pending = [tab for tab in self.window.tabs() if tab.get_child().document.unsaved]
        if not pending:
            return False
        tab = pending[0]  # one at a time; Cancel stops quitting
        canvas = tab.get_child()
        self.window.show_tab(tab)

        def discard():
            canvas.discard_on_close = True
            self.window.tab_view.close_page(tab)
            self.window.close()

        self._ask_to_save(canvas, saved=self.window.close, discard=discard, cancel=lambda: None)
        return True

    def _ask_to_save(self, canvas, saved, discard, cancel):
        body = ("Its latest changes couldn't be written to the file. Save a copy somewhere else?"
                if canvas.document.path else "It hasn't been saved to a file. Discarding loses it.")

        def respond(response):
            if response == "save":
                self.choose_file(canvas, saved, cancel)
            elif response == "discard":
                discard()
            else:
                cancel()

        dialogs.ask(self.window, f"Save “{canvas.page.title}”?", body,
                    [("cancel", "Cancel", None),
                     ("discard", "Discard", Adw.ResponseAppearance.DESTRUCTIVE),
                     ("save", "Save As…", Adw.ResponseAppearance.SUGGESTED)],
                    respond, default="save")
