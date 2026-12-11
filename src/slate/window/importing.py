"""Opening files, and adding pictures and PDFs to a page.

Open dialog, paste and drag-and-drop all end up in insert().
"""

import cairo
from gi.repository import Adw, Gdk, GLib, Graphene, Gtk

from slate.core.images import ImageSource
from slate.core.model import ImageItem
from slate.drawing.media import MediaError, PdfDocument, prepare_image
from slate.window import dialogs

PDF_PAGE_GAP = 24.0  # PDF points between stacked pages
WORLD_PER_POINT = 4.0 / 3.0  # a PDF point at 96 dpi


class Importer:
    def __init__(self, window):
        self.window = window

    def drop_target(self):
        target = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        target.set_gtypes([Gdk.Texture, Gdk.FileList])
        target.connect("drop", self.on_drop)
        return target

    # ----- opening ----------------------------------------------------------------

    def open_dialog(self):
        filters, default = dialogs.file_filters(
            ("Slate Files, PDFs and Pictures", "slate", "pdf", "png", "jpg", "jpeg", "webp", "gif"),
            ("Slate Files", "slate"))
        dialog = Gtk.FileDialog(title="Open", modal=True, filters=filters, default_filter=default)
        dialogs.start_in(dialog, self.window.recent.folder)

        def done(source, result):
            try:
                gfile = source.open_finish(result)
            except GLib.Error:
                return
            self.load(gfile)

        dialog.open(self.window, None, done)

    def load(self, gfile):
        """Open a .slate file, or add a PDF or picture to the current page."""
        window = self.window
        if gfile.get_basename().lower().endswith(".slate"):
            if gfile.get_path() is None:
                window.toast("Only files on this computer can be opened")
                return False
            return window.documents.open([gfile.get_path()])
        files = self.read_files([gfile])
        if not files:
            return False
        return self.insert(files, window.current_canvas() or window.add_page().get_child())

    def read_files(self, files):
        """[(name, bytes)] for the Gio.Files that can be read."""
        loaded = []
        for gfile in files:
            try:
                _ok, contents, _etag = gfile.load_contents(None)
            except GLib.Error as exc:
                self.window.toast(f"Could not open {gfile.get_basename()}: {exc.message}")
                continue
            loaded.append((gfile.get_basename(), bytes(contents)))
        return loaded

    def on_drop(self, _target, value, x, y):
        window = self.window
        canvas, at = window.current_canvas(), None
        if canvas is not None:
            ok, point = window.stack.compute_point(canvas, Graphene.Point().init(x, y))
            if ok:
                at = canvas.screen_to_world(point.x, point.y)
        notebooks = []
        if isinstance(value, Gdk.Texture):
            media = [("picture", value.save_to_png_bytes().get_data())]
        else:
            dropped = value.get_files()
            notebooks = [f.get_path() for f in dropped
                         if f.get_path() and f.get_basename().lower().endswith(".slate")]
            media = self.read_files([f for f in dropped if f.get_path() not in notebooks])
        if media:
            self.insert(media, canvas or window.add_page().get_child(), at)  # Home: new page
        if notebooks:
            window.documents.open(notebooks)
        return bool(media or notebooks)

    # ----- adding to a page -------------------------------------------------------

    def insert(self, files, canvas, at=None):
        """Add pictures and PDFs side by side, starting at world point `at`.

        Returns True if at least one could be used.
        """
        if canvas is not self.window.current_canvas():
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
            if at is not None or len(files) > 1:  # next one goes to the right
                view_width, view_height = canvas.view_size()
                x, y = at or canvas.screen_to_world(view_width / 2, view_height / 2)
                at = (x + width + PDF_PAGE_GAP / canvas.page.scale, y)
        return used

    def _select_tool(self):
        self.window.activate_action("win.tool", GLib.Variant("s", "select"))

    def _insert_picture(self, name, data, canvas, at):
        """Returns the width used in world units, or None."""
        try:
            data, width, height = prepare_image(data)
        except MediaError as exc:
            self.window.toast(f"Could not add {name}: {exc}")
            return None
        self._select_tool()
        canvas.selector.paste_picture(ImageSource.from_bytes(data), width, height, at)
        return canvas.selection[0].width if canvas.selection else 0.0

    def _insert_pdf(self, name, data, canvas, at):
        """Stack the PDF's pages on the current layer, one item each.

        Pages are rendered one per idle step so the window stays responsive.
        Returns the width used in world units, or None.
        """
        window = self.window
        try:
            document = PdfDocument(data)
        except MediaError as exc:
            window.toast(f"Could not add {name}: {exc}")
            return None
        if not canvas.page.layer.visible:
            window.layer_blocked()
            return None
        layer, scale = canvas.page.layer, canvas.page.scale
        view_width, _view_height = canvas.view_size()
        # Natural size on screen whatever the zoom, shrunk to fit the view.
        first_width = document.page_size(0)[0]
        fit = min(1.0, 0.8 * view_width / (first_width * WORLD_PER_POINT))
        unit = WORLD_PER_POINT * fit / scale  # world units per PDF point
        if at is None:
            centre_x, top = canvas.screen_to_world(view_width / 2, 24)
        else:
            centre_x, top = at[0], at[1] - 40 / scale
        progress = Adw.Toast(title=f"Adding {name}…", use_markup=False, timeout=0)
        window.toasts.add_toast(progress)
        self._select_tool()
        pages = []

        def render_next():
            if canvas not in window.canvases():
                progress.dismiss()  # its tab was closed
                return GLib.SOURCE_REMOVE
            index = len(pages)
            try:
                png, pixel_width, pixel_height, width_pt, height_pt = document.render(index)
            except (MemoryError, OSError, cairo.Error, GLib.Error) as exc:
                progress.dismiss()
                window.toast(f"Could not add page {index + 1} of {name}: {exc}")
                return GLib.SOURCE_REMOVE
            width, height = width_pt * unit, height_pt * unit
            y = pages[-1].max_y + PDF_PAGE_GAP * unit if pages else top
            pages.append(ImageItem(ImageSource.from_bytes(png), centre_x - width / 2, y, width, height,
                                   pixel_width, pixel_height, paper=True))
            progress.set_title(f"Adding {name}: {index + 1} of {document.page_count}")
            if len(pages) < document.page_count:
                return GLib.SOURCE_CONTINUE
            progress.dismiss()
            canvas.selector.add_pdf_pages(layer, pages)
            return GLib.SOURCE_REMOVE

        GLib.idle_add(render_next)
        return first_width * unit
