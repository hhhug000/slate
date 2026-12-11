"""What the Home view's cards and buttons do."""

import os

from gi.repository import Adw, Gio, GLib, Gtk

from slate.core.files import title_for
from slate.window import dialogs


class HomeActions:
    def __init__(self, window):
        self.window = window

    def refresh(self):
        window = self.window
        old = len(window.old_library.files())
        what = "1 page" if old == 1 else f"{old} pages"
        window.home.banner.set_title(f"Choose a folder for {what} saved by the earlier version")
        window.home.banner.set_revealed(old > 0)
        open_paths = [c.document.path for c in window.canvases() if c.document.path]
        window.home.refresh(window.recent.entries(), open_paths)

    # The methods below are the HomeView's callbacks.

    def new(self):
        self.window.add_page()

    def browse(self):
        self.window.importer.open_dialog()

    def open(self, paths):
        self.window.documents.open(paths)

    def rename(self, path):
        def apply(name):
            self.window.documents.rename_file(path, name)
            self.refresh()

        dialogs.ask_name(self.window, "Rename Page", title_for(path), apply)

    def reveal(self, path):
        """Show the file in the desktop's file manager, selected."""
        def done(launcher, result):
            try:
                launcher.open_containing_folder_finish(result)
            except GLib.Error as exc:
                self.window.toast(f"Could not show {os.path.basename(path)} in the file manager: {exc.message}")

        Gtk.FileLauncher.new(Gio.File.new_for_path(path)).open_containing_folder(self.window, None, done)

    def forget(self, paths):
        """Take files off Home without touching them."""
        for path in paths:
            self.window.recent.remove(path)
        self.window.select_button.set_active(False)
        self.refresh()

    def delete(self, paths):
        what = f"“{title_for(paths[0])}”" if len(paths) == 1 else f"{len(paths)} files"
        dialogs.ask(self.window, f"Delete {what}?", "Deleted files are moved to the trash.",
                    [("cancel", "Cancel", None), ("delete", "Delete", Adw.ResponseAppearance.DESTRUCTIVE)],
                    lambda response: response == "delete" and self.delete_now(paths))

    def delete_now(self, paths):
        window = self.window
        for path in paths:
            tab = window.tab_for(path)
            try:
                Gio.File.new_for_path(path).trash(None)
            except GLib.Error as exc:
                window.toast(f"Could not move {os.path.basename(path)} to the trash: {exc.message}")
                continue
            window.recent.remove(path)
            if tab is not None:
                tab.get_child().discard_on_close = True  # don't write it back
                window.tab_view.close_page(tab)
        window.select_button.set_active(False)
        window.show_home()

    # ----- pages saved by the earlier version ----------------------------------

    def migrate(self):
        dialog = Gtk.FileDialog(title="Folder for Your Pages", modal=True)
        dialogs.start_in(dialog, self.window.recent.folder)

        def done(source, result):
            try:
                folder = source.select_folder_finish(result).get_path()
            except GLib.Error:
                return
            if folder:
                self.migrate_to(folder)

        dialog.select_folder(self.window, None, done)

    def migrate_to(self, folder):
        saved, failed = self.window.old_library.migrate(folder)
        for path in saved:
            self.window.recent.add(path)
        message = f"Saved {len(saved)} to {os.path.basename(folder) or folder}"
        if failed:
            message += f". {failed} could not be converted and were left where they are"
        self.window.toast(message)
        self.refresh()
