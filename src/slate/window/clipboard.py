"""Copy and paste.

Copied canvas items are kept inside Slate (shared by all tabs). Pasting also
accepts pictures, image files and PDFs copied from other apps; whichever was
copied most recently wins.
"""

from gi.repository import Gdk, Gio, GLib

# Placed on the system clipboard when items are copied, so that an older
# picture there isn't pasted instead of them.
MARKER = "application/x-slate-items"


class Clipboard:
    def __init__(self, window):
        self.window = window
        self.items = []  # copied canvas items
        self._system_is_newer = False
        self.system = window.get_clipboard()
        self.system.connect("changed", self._on_system_changed)

    def can_paste(self):
        return bool(self.items) or self._system_has_media()

    def copy(self):
        canvas = self.window.current_canvas()
        items = canvas.selector.copy() if canvas else []
        if not items:
            return
        self.items = items
        self.system.set_content(Gdk.ContentProvider.new_for_bytes(MARKER, GLib.Bytes.new(b"1")))
        self._system_is_newer = False
        self.window.update_selection_bar()
        self.window.toast("Copied 1 item" if len(items) == 1 else f"Copied {len(items)} items", timeout=2)

    def paste(self):
        canvas = self.window.current_canvas()
        if canvas is None:
            return
        ours = self.system.get_formats().contain_mime_type(MARKER)
        if not ours and self._system_has_media() and (self._system_is_newer or not self.items):
            self._paste_from_system(canvas)
        elif self.items:
            # Switch to Select so the pasted items can be moved straight away.
            self.window.activate_action("win.tool", GLib.Variant("s", "select"))
            canvas.selector.paste(self.items)

    # ----- the system clipboard -------------------------------------------------

    def _on_system_changed(self, clipboard):
        if not clipboard.is_local():
            self._system_is_newer = True
        self.window.update_selection_bar()

    def _has_files(self):
        # Other apps advertise mime types only; add what GTK can decode them to.
        return self.system.get_formats().union_deserialize_gtypes().contain_gtype(Gdk.FileList)

    def _system_has_media(self):
        mime_types = self.system.get_formats().get_mime_types() or []
        if any(m.startswith("image/") or m == "application/pdf" for m in mime_types):
            return True
        formats = self.system.get_formats().union_deserialize_gtypes()
        gtypes = formats.get_gtypes()
        if isinstance(gtypes, tuple):
            gtypes = gtypes[0]
        # is_a: a texture set within this process is a subclass of Gdk.Texture
        return (formats.contain_gtype(Gdk.FileList)
                or any(t.is_a(Gdk.Texture.__gtype__) for t in gtypes or []))

    def _paste_from_system(self, canvas):
        """Reading is asynchronous; remember where the pointer is *now*."""
        target = (canvas, canvas.hover_point())
        if self._has_files():
            self.system.read_value_async(Gdk.FileList, GLib.PRIORITY_DEFAULT, None, self._on_files, target)
        elif self.system.get_formats().contain_mime_type("application/pdf"):
            self.system.read_async(["application/pdf"], GLib.PRIORITY_DEFAULT, None, self._on_pdf, target)
        else:
            self.system.read_texture_async(None, self._on_picture, target)

    def _failed(self, error):
        self.window.toast(f"Could not paste: {error.message}")

    def _on_picture(self, clipboard, result, target):
        try:
            texture = clipboard.read_texture_finish(result)
        except GLib.Error as exc:
            self._failed(exc)
            return
        if texture is not None:
            self.window.importer.insert([("picture", texture.save_to_png_bytes().get_data())], *target)

    def _on_files(self, clipboard, result, target):
        try:
            files = clipboard.read_value_finish(result).get_files()
        except GLib.Error as exc:
            self._failed(exc)
            return
        self.window.importer.insert(self.window.importer.read_files(files), *target)

    def _on_pdf(self, clipboard, result, target):
        try:
            stream, _mime = clipboard.read_finish(result)
        except GLib.Error as exc:
            self._failed(exc)
            return
        buffer = Gio.MemoryOutputStream.new_resizable()

        def done(output, splice_result):
            try:
                output.splice_finish(splice_result)
            except GLib.Error as exc:
                self._failed(exc)
                return
            self.window.importer.insert([("PDF", output.steal_as_bytes().get_data())], *target)

        flags = Gio.OutputStreamSpliceFlags.CLOSE_SOURCE | Gio.OutputStreamSpliceFlags.CLOSE_TARGET
        buffer.splice_async(stream, flags, GLib.PRIORITY_DEFAULT, None, done)
