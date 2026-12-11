"""Typing text on the canvas.

While an existing TextItem is edited it is lifted off the page and drawn by
the editor; commit() puts the result back as one undo step.
"""

from gi.repository import Gdk, GLib, Pango

from slate.core.model import TextItem
from slate.drawing.render import draw_item, measure_text, text_layout

CLICK_PADDING_PX = 4.0


class _Edit:
    def __init__(self, x, y, size, color, text="", original=None, index=None, before=None):
        self.x, self.y = x, y  # world, top-left
        self.size, self.color, self.text = size, color, text
        self.original = original  # TextItem being edited, or None for new text
        self.index = index  # where it was in page.items
        self.before = before  # page.items before editing, for undo


class TextEditor:
    def __init__(self, canvas):
        self.canvas = canvas
        self.edit = None

    @property
    def active(self):
        return self.edit is not None

    # ----- starting and finishing ---------------------------------------------

    def press(self, wx, wy):
        """A press with the Text tool: keep editing, edit another, or start new."""
        was_editing = self.active
        if was_editing:
            if self.contains(wx, wy):
                return
            self.commit()
        hit = self._text_at(wx, wy)
        if hit is not None:
            self.edit_item(hit)
        elif not was_editing:  # a press outside only finishes the previous text
            tools = self.canvas.tools
            size = tools.text_px / self.canvas.page.scale
            self.edit = _Edit(wx, wy - size * 0.65, size, tools.rgba)
            self._focus()

    def edit_item(self, item):
        page = self.canvas.page
        before = list(page.items)
        index = page.remove_item(item)
        self.edit = _Edit(item.x, item.y, item.size, item.color, item.text, item, index, before)
        self._focus()

    def commit(self):
        """Add, update or (if emptied) remove the text being edited."""
        edit = self.edit
        if edit is None:
            return
        self.edit = None
        page, original = self.canvas.page, edit.original
        new = None
        if edit.text.strip():
            width, height = measure_text(edit.text, edit.size)
            new = TextItem(edit.color, edit.x, edit.y, edit.text, edit.size, width, height)
        if original is None:
            if new is not None:
                page.add_item(new)
                self.canvas.host.canvas_changed()
        elif new and (new.text, new.size, new.color) == (original.text, original.size, original.color):
            page.insert_item(edit.index, original)  # unchanged: no undo step
        else:
            if new is not None:
                page.insert_item(edit.index, new)
            page.record_replacement(edit.before)
            self.canvas.host.canvas_changed()
        self.canvas.queue_draw()

    def contains(self, wx, wy):
        width, height = measure_text(self.edit.text, self.edit.size)
        pad = CLICK_PADDING_PX / self.canvas.page.scale
        return (self.edit.x - pad <= wx <= self.edit.x + width + pad
                and self.edit.y - pad <= wy <= self.edit.y + height + pad)

    def overrides_for_save(self):
        """{layer: items} so a file saved mid-edit still contains the old text."""
        if self.edit is None or self.edit.original is None:
            return {}
        items = list(self.canvas.page.items)
        items.insert(self.edit.index, self.edit.original)
        return {self.canvas.page.layer: items}

    def apply_option(self, option):
        """A tool option changed while typing."""
        if self.edit is None:
            return
        if option == "color_key":
            self.edit.color = self.canvas.tools.rgba
        elif option == "text_size":
            self.edit.size = self.canvas.tools.text_px / self.canvas.page.scale
        self.canvas.queue_draw()

    # ----- keyboard ---------------------------------------------------------------

    def insert(self, string):
        if self.edit is not None:
            self.edit.text += string
            self.canvas.queue_draw()

    def handle_key(self, keyval, state):
        """Editing keys; ordinary characters arrive through insert()."""
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        if ctrl and keyval in (Gdk.KEY_v, Gdk.KEY_V):
            self.canvas.get_clipboard().read_text_async(None, self._on_clipboard_text)
        elif keyval == Gdk.KEY_Escape or (ctrl and keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter)):
            self.commit()
        elif keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self.insert("\n")
        elif keyval == Gdk.KEY_BackSpace:
            self.edit.text = self.edit.text[:-1]
            self.canvas.queue_draw()
        else:
            return False
        return True

    def _on_clipboard_text(self, clipboard, result):
        try:
            text = clipboard.read_text_finish(result)
        except GLib.Error:
            return  # the clipboard holds no text
        if text:
            self.insert(text.replace("\r\n", "\n"))

    # ----- drawing ------------------------------------------------------------------

    def draw(self, cr):
        """The text, its dashed box and the cursor, in world coordinates."""
        edit, scale = self.edit, self.canvas.page.scale
        preview = TextItem(edit.color, edit.x, edit.y, edit.text, edit.size)
        layout = text_layout(cr, preview)
        if edit.text:
            draw_item(cr, preview)
        pad = CLICK_PADDING_PX / scale
        cr.rectangle(edit.x - pad, edit.y - pad, preview.width + 2 * pad, preview.height + 2 * pad)
        cr.set_source_rgba(0.21, 0.52, 0.89, 0.9)
        cr.set_line_width(1.2 / scale)
        cr.set_dash([4.0 / scale, 3.0 / scale])
        cr.stroke()
        cr.set_dash([])
        cursor, _weak = layout.get_cursor_pos(len(edit.text.encode("utf-8")))
        x = edit.x + cursor.x / Pango.SCALE
        y = edit.y + cursor.y / Pango.SCALE
        cr.move_to(x, y)
        cr.line_to(x, y + cursor.height / Pango.SCALE)
        cr.set_source_rgb(*edit.color[:3])
        cr.set_line_width(max(1.5 / scale, edit.size * 0.06))
        cr.stroke()

    # ----- helpers --------------------------------------------------------------------

    def _text_at(self, wx, wy):
        pad = CLICK_PADDING_PX / self.canvas.page.scale
        return next(
            (item for item in reversed(self.canvas.page.items)
             if isinstance(item, TextItem)
             and item.min_x - pad <= wx <= item.max_x + pad and item.min_y - pad <= wy <= item.max_y + pad),
            None,
        )

    def _focus(self):
        self.canvas.grab_focus()
        self.canvas.queue_draw()
