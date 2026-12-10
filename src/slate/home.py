"""Home view: a grid of every canvas in the library."""

import time

from gi.repository import Gtk, Pango

from slate.constants import BACKGROUND
from slate.render import draw_item

THUMB_WIDTH, THUMB_HEIGHT = 240, 150


def draw_thumbnail(cr, width, height, page):
    """Fit all of a page's items into the card."""
    cr.set_source_rgb(*BACKGROUND)
    cr.paint()
    items = page.visible_items()
    if not items:
        return
    x0 = min(i.min_x for i in items)
    y0 = min(i.min_y for i in items)
    x1 = max(i.max_x for i in items)
    y1 = max(i.max_y for i in items)
    pad = 10.0
    scale = min((width - 2 * pad) / max(x1 - x0, 1.0), (height - 2 * pad) / max(y1 - y0, 1.0), 1.0)
    cr.translate(width / 2.0 - scale * (x0 + x1) / 2.0, height / 2.0 - scale * (y0 + y1) / 2.0)
    cr.scale(scale, scale)
    cr.set_line_cap(1)  # round
    cr.set_line_join(1)
    for item in items:
        draw_item(cr, item, scale)


def describe_time(timestamp, now=None):
    now = time.time() if now is None else now
    then, today = time.localtime(timestamp), time.localtime(now)
    if (then.tm_year, then.tm_yday) == (today.tm_year, today.tm_yday):
        return time.strftime("Today %H:%M", then)
    return time.strftime("%-d %b %Y", then)


class HomeView(Gtk.Box):
    """Click a card to open it; its menu button offers open, rename, delete.
    In selection mode, clicks tick cards instead and the bottom bar acts on
    the ticked canvases.
    """

    def __init__(self, on_new, on_open, on_rename, on_delete):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.on_new, self.on_open = on_new, on_open
        self.on_rename, self.on_delete = on_rename, on_delete
        self.selecting = False
        self.selected = []  # canvas ids in the order they were ticked
        self.cards = {}  # id -> (button, check icon)
        self.menus = {}  # id -> menu button
        self._entries = []
        self._open_ids = set()

        self.grid = Gtk.FlowBox(
            selection_mode=Gtk.SelectionMode.NONE, homogeneous=True, valign=Gtk.Align.START,
            column_spacing=12, row_spacing=12, max_children_per_line=8,
            margin_top=18, margin_bottom=18, margin_start=18, margin_end=18,
        )
        scroller = Gtk.ScrolledWindow(child=self.grid, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.append(scroller)

        self.bar = Gtk.ActionBar(revealed=False)
        self.count = Gtk.Label()
        self.bar.pack_start(self.count)
        self.open_button = Gtk.Button(label="Open", css_classes=["suggested-action"])
        self.open_button.connect("clicked", lambda _b: self.on_open(list(self.selected)))
        self.rename_button = Gtk.Button(label="Rename…")
        self.rename_button.connect("clicked", lambda _b: self.on_rename(self.selected[0]))
        self.delete_button = Gtk.Button(label="Delete…", css_classes=["destructive-action"])
        self.delete_button.connect("clicked", lambda _b: self.on_delete(list(self.selected)))
        for button in (self.open_button, self.rename_button, self.delete_button):
            self.bar.pack_end(button)
        self.append(self.bar)

    def refresh(self, entries, open_ids=()):
        self._entries, self._open_ids = list(entries), set(open_ids)
        known = {e.id for e in self._entries}
        self.selected = [i for i in self.selected if i in known]
        self.grid.remove_all()
        self.cards, self.menus = {}, {}
        self.grid.append(self._new_card())
        for entry in self._entries:
            self.grid.append(self._card(entry))
        self._update_selection()

    def set_selecting(self, selecting):
        self.selecting = selecting
        if not selecting:
            self.selected = []
        self._update_selection()

    def _frame(self, preview, title, subtitle):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.append(preview)
        box.append(Gtk.Label(label=title, ellipsize=Pango.EllipsizeMode.END, max_width_chars=24,
                             css_classes=["heading"]))
        box.append(Gtk.Label(label=subtitle, css_classes=["dim-label", "caption"]))
        return Gtk.Button(child=box, css_classes=["card", "canvas-card"], halign=Gtk.Align.CENTER)

    def _new_card(self):
        plus = Gtk.Image(icon_name="list-add-symbolic", pixel_size=48,
                         width_request=THUMB_WIDTH, height_request=THUMB_HEIGHT)
        card = self._frame(plus, "New Page", "Blank canvas")
        card.connect("clicked", lambda _b: self.on_new())
        self.new_card = card
        return card

    def _card(self, entry):
        thumb = Gtk.DrawingArea(content_width=THUMB_WIDTH, content_height=THUMB_HEIGHT,
                                overflow=Gtk.Overflow.HIDDEN, css_classes=["thumbnail"])
        thumb.set_draw_func(lambda _a, cr, w, h, page=entry.page: draw_thumbnail(cr, w, h, page))
        overlay = Gtk.Overlay(child=thumb)
        check = Gtk.Image(icon_name="object-select-symbolic", pixel_size=20, css_classes=["card-check"],
                          halign=Gtk.Align.END, valign=Gtk.Align.START, visible=False)
        overlay.add_overlay(check)
        subtitle = describe_time(entry.modified)
        if entry.id in self._open_ids:
            subtitle += " · Open"
        card = self._frame(overlay, entry.page.title, subtitle)
        card.connect("clicked", lambda _b, canvas_id=entry.id: self._on_card(canvas_id))
        self.cards[entry.id] = (card, check)
        # The menu sits on top of the card (a button can't nest in a button).
        wrapper = Gtk.Overlay(child=card, halign=Gtk.Align.CENTER)
        wrapper.add_overlay(self._menu_button(entry.id))
        return wrapper

    def _menu_button(self, canvas_id):
        popover = Gtk.Popover(css_classes=["menu"])
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        for label, action in (
            ("Open", lambda: self.on_open([canvas_id])),
            ("Rename…", lambda: self.on_rename(canvas_id)),
            ("Delete…", lambda: self.on_delete([canvas_id])),
        ):
            item = Gtk.Button(child=Gtk.Label(label=label, xalign=0), css_classes=["flat"])

            def clicked(_button, run=action):
                popover.popdown()
                run()

            item.connect("clicked", clicked)
            box.append(item)
        popover.set_child(box)
        button = Gtk.MenuButton(icon_name="open-menu-symbolic", popover=popover, tooltip_text="Canvas menu",
                                halign=Gtk.Align.END, valign=Gtk.Align.START, css_classes=["card-menu"])
        self.menus[canvas_id] = button
        return button

    def _on_card(self, canvas_id):
        if not self.selecting:
            self.on_open([canvas_id])
            return
        if canvas_id in self.selected:
            self.selected.remove(canvas_id)
        else:
            self.selected.append(canvas_id)
        self._update_selection()

    def _update_selection(self):
        for canvas_id, (card, check) in self.cards.items():
            ticked = canvas_id in self.selected
            check.set_visible(ticked)
            if ticked:
                card.add_css_class("ticked")
            else:
                card.remove_css_class("ticked")
        for menu in self.menus.values():
            menu.set_visible(not self.selecting)
        n = len(self.selected)
        self.bar.set_revealed(self.selecting)
        self.count.set_label(f"{n} selected")
        self.open_button.set_sensitive(n > 0)
        self.rename_button.set_sensitive(n == 1)
        self.delete_button.set_sensitive(n > 0)
