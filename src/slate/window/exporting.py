"""Exporting to PNG and PDF, and saving all tabs into one .slate file."""

import os

import cairo
from gi.repository import Gio, GLib

from slate.core.files import write_atomic
from slate.core.storage import serialize_notebook
from slate.drawing.export import NothingToExport, pdf_bytes, png_bytes
from slate.window import dialogs


class Exporter:
    def __init__(self, window):
        self.window = window

    def ask_image(self, kind, all_tabs=False):
        """`kind` is "png" or "pdf"."""
        window = self.window
        canvas = window.current_canvas()
        if not all_tabs and canvas is None:
            return
        window.documents.flush(finish_input=True)
        pages = [c.page for c in window.canvases()] if all_tabs else [canvas.page]
        name = "Notebook" if all_tabs else pages[0].title
        dialogs.choose_save_path(window, f"Export as {kind.upper()}", name, kind,
                                 lambda path: self.image(Gio.File.new_for_path(path), kind, pages))

    def image(self, gfile, kind, pages):
        window = self.window
        try:
            data = png_bytes(pages[0]) if kind == "png" else pdf_bytes(pages)
            gfile.replace_contents(data, None, False, Gio.FileCreateFlags.REPLACE_DESTINATION, None)
        except NothingToExport as exc:
            window.toast(f"Nothing to export: {exc}")
            return False
        except (GLib.Error, MemoryError, OSError, cairo.Error) as exc:
            window.toast(f"Could not export: {getattr(exc, 'message', exc)}")
            return False
        window.toast(f"Exported {gfile.get_basename()}", timeout=3)
        return True

    def ask_all_tabs(self):
        if not self.window.tabs():
            self.window.toast("Open the pages you want to include first")
            return
        dialogs.choose_save_path(self.window, "Save All Tabs as One File", "Notebook", "slate", self.all_tabs)

    def all_tabs(self, path):
        window = self.window
        if window.tab_for(path) is not None:
            window.toast("That file is open in a tab. Choose a different name.")
            return False
        window.documents.flush(finish_input=True)
        selected = window.tab_view.get_selected_page()
        index = window.tab_view.get_page_position(selected) if selected else 0
        try:
            write_atomic(path, serialize_notebook([c.page for c in window.canvases()], index))
        except OSError as exc:
            window.toast(f"Could not save: {exc.strerror or exc}")
            return False
        window.toast(f"Saved {os.path.basename(path)}", timeout=2)
        return True
