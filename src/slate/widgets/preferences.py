"""The Preferences window. Controls write straight to Settings.

Only switches, buttons and sliders are used, because a pen on the pressure
fallback can't operate drop-down lists.
"""

from gi.repository import Adw, Gdk, Gtk

from slate.core.shortcuts import COMMANDS, GROUPS
from slate.widgets import keys

FIXED_KEYS = (("Pan", "Space + drag"), ("Straight angles, squares and circles", "Shift + drag"),
              ("Finish text or clear a selection", "Escape"))


class PreferencesDialog(Adw.PreferencesDialog):
    def __init__(self, settings, on_capturing):
        """on_capturing(bool) lets the window ignore shortcuts while one is typed."""
        super().__init__(content_width=640, content_height=640, search_enabled=False)
        self.settings = settings
        self.on_capturing = on_capturing
        self._refreshing = False  # True while we set the controls ourselves
        self.switches, self.choices, self.scales = {}, {}, {}
        self.key_rows = {}  # action -> (row, keys label, reset button)
        self.add(self._general_page())
        self.add(self._pen_page())
        self.add(self._shortcuts_page())
        self.refresh()
        settings.connect(self.refresh)
        self.connect("closed", lambda *_: settings.disconnect(self.refresh))

    # ----- pages ---------------------------------------------------------------

    def _general_page(self):
        page = Adw.PreferencesPage(title="General", icon_name="preferences-system-symbolic", name="general")
        group = Adw.PreferencesGroup(title="Appearance")
        group.add(self._choice("color_scheme", "Style", (("system", "System"), ("light", "Light"), ("dark", "Dark"))))
        group.add(self._switch("show_grid", "Dot grid"))
        group.add(self._switch("show_minimap", "Minimap"))
        page.add(group)
        group = Adw.PreferencesGroup(title="Mouse")
        group.add(self._choice("wheel", "Mouse wheel", (("zoom", "Zoom"), ("scroll", "Scroll")),
                               "Ctrl + wheel always zooms"))
        page.add(group)
        return page

    def _pen_page(self):
        page = Adw.PreferencesPage(title="Pen", icon_name="input-tablet-symbolic", name="pen")
        group = Adw.PreferencesGroup(title="Strokes")
        group.add(self._switch("pressure", "Pressure changes width"))
        group.add(self._switch("tilt", "Tilt shading", "A leaning pen draws wider and softer"))
        page.add(group)
        group = Adw.PreferencesGroup(title="Shape Snapping")
        group.add(self._switch("snap", "Snap shapes", "Hold still at the end of a drawing"))
        group.add(self._scale("snap_hold", "Hold time", 0.1, lambda v: f"{v:.1f} s"))
        page.add(group)
        group = Adw.PreferencesGroup(title="Tablet")
        group.add(self._scale("tip_pressure", "Tap firmness", 0.01, lambda v: f"{v:.0%}",
                              "Raise this if a hovering pen leaves marks"))
        page.add(group)
        return page

    def _shortcuts_page(self):
        page = Adw.PreferencesPage(title="Shortcuts", icon_name="input-keyboard-symbolic", name="shortcuts")
        self.reset_all = Gtk.Button(label="Reset All", css_classes=["flat"], valign=Gtk.Align.CENTER)
        self.reset_all.connect("clicked", lambda _b: self.settings.reset_keys())
        for index, (title, commands) in enumerate(GROUPS):
            group = Adw.PreferencesGroup(title=title)
            if index == 0:
                group.set_header_suffix(self.reset_all)
            for command in commands:
                group.add(self._key_row(command))
            page.add(group)
        group = Adw.PreferencesGroup(title="Fixed Keys")
        for title, text in FIXED_KEYS:
            row = Adw.ActionRow(title=title)
            row.add_suffix(Gtk.Label(label=text, css_classes=["dim-label"]))
            group.add(row)
        page.add(group)
        return page

    # ----- rows ------------------------------------------------------------------

    def _switch(self, name, title, subtitle=""):
        row = Adw.SwitchRow(title=title, subtitle=subtitle)
        row.connect("notify::active", lambda r, _p: self._store(name, r.get_active()))
        self.switches[name] = row
        return row

    def _choice(self, name, title, options, subtitle=""):
        row = Adw.ActionRow(title=title, subtitle=subtitle)
        box = Gtk.Box(css_classes=["linked"], valign=Gtk.Align.CENTER)
        buttons = {}
        for value, text in options:
            button = Gtk.ToggleButton(label=text)
            if buttons:
                button.set_group(next(iter(buttons.values())))
            button.connect("toggled", lambda b, v=value: b.get_active() and self._store(name, v))
            buttons[value] = button
            box.append(button)
        row.add_suffix(box)
        self.choices[name] = buttons
        return row

    def _scale(self, name, title, step, describe, subtitle=""):
        row = Adw.ActionRow(title=title, subtitle=subtitle)
        low, high = self.settings.allowed(name)
        scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, low, high, step)
        scale.set_size_request(180, -1)
        scale.set_draw_value(False)
        value = Gtk.Label(width_chars=5, xalign=1, css_classes=["numeric", "dim-label"])

        def changed(widget):
            number = min(high, max(low, round(widget.get_value() / step) * step))
            value.set_label(describe(number))
            self._store(name, round(number, 3))

        scale.connect("value-changed", changed)
        row.add_suffix(scale)
        row.add_suffix(value)
        self.scales[name] = (scale, value, describe)
        return row

    def _key_row(self, command):
        row = Adw.ActionRow(title=command.label, activatable=True)
        text = Gtk.Label(css_classes=["dim-label"])
        reset = Gtk.Button(icon_name="edit-undo-symbolic", tooltip_text="Restore default",
                           css_classes=["flat"], valign=Gtk.Align.CENTER)
        reset.connect("clicked", lambda _b: self.settings.reset_keys(command.action))
        row.add_suffix(text)
        row.add_suffix(reset)
        row.connect("activated", lambda _r: self.capture(command.action))
        self.key_rows[command.action] = (row, text, reset)
        return row

    def _store(self, name, value):
        if not self._refreshing:
            self.settings[name] = value

    def refresh(self, _name=None):
        """Show the current settings (they can change from outside, too)."""
        self._refreshing = True
        for name, row in self.switches.items():
            row.set_active(self.settings[name])
        for name, buttons in self.choices.items():
            buttons[self.settings[name]].set_active(True)
        for name, (scale, value, describe) in self.scales.items():
            scale.set_value(self.settings[name])
            value.set_label(describe(self.settings[name]))
        for action, (_row, text, reset) in self.key_rows.items():
            accels = self.settings.keys(action)
            text.set_label(", ".join(dict.fromkeys(keys.label(a) for a in accels)) or "None")
            reset.set_visible(self.settings.is_customized(action))
        self.reset_all.set_sensitive(bool(self.settings.custom_keys))
        self._refreshing = False

    # ----- choosing a shortcut -----------------------------------------------------

    def capture(self, action):
        """Ask for the new keys for `action`."""
        dialog = Adw.AlertDialog(heading=f"Shortcut for {COMMANDS[action].label}",
                                 body="Press the new keys. Backspace removes the shortcut; Escape cancels.")
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("remove", "Remove Shortcut")
        dialog.set_close_response("cancel")
        dialog.connect("response", lambda _d, response: response == "remove" and self.settings.set_keys(action, []))
        dialog.connect("closed", lambda *_: self.on_capturing(False))
        controller = Gtk.EventControllerKey()
        controller.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        controller.connect("key-pressed",
                           lambda _c, keyval, _code, state: self.on_capture_key(dialog, action, keyval, state))
        dialog.add_controller(controller)
        self.on_capturing(True)
        dialog.present(self)
        return dialog

    def on_capture_key(self, dialog, action, keyval, state):
        plain = not state & keys.MODIFIERS
        if plain and keyval == Gdk.KEY_Escape:
            dialog.close()
        elif plain and keyval == Gdk.KEY_BackSpace:
            self.settings.set_keys(action, [])
            dialog.close()
        else:
            accel = keys.from_event(keyval, state)
            if accel is None:
                return True  # a modifier on its own, or a reserved key: keep waiting
            dialog.close()
            self.assign(action, accel)
        return True

    def owner_of(self, accel, besides):
        """The other command using `accel`, or None."""
        wanted = keys.parse(accel)
        return next((other for other in COMMANDS if other != besides
                     and any(keys.parse(a) == wanted for a in self.settings.keys(other))), None)

    def assign(self, action, accel):
        """Give `action` this shortcut, asking first if another command has it."""
        other = self.owner_of(accel, besides=action)
        if other is None:
            self.settings.set_keys(action, [accel])
            return

        def respond(_dialog, response):
            if response == "move":
                taken = keys.parse(accel)
                self.settings.set_keys(other, [a for a in self.settings.keys(other) if keys.parse(a) != taken])
                self.settings.set_keys(action, [accel])

        dialog = Adw.AlertDialog(heading=f"{keys.label(accel)} is already used",
                                 body=f"Move it from “{COMMANDS[other].label}” to “{COMMANDS[action].label}”?")
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("move", "Move")
        dialog.set_response_appearance("move", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_close_response("cancel")
        dialog.connect("response", respond)
        dialog.present(self)
