"""Applying settings to the window: appearance, shortcuts and saving them."""

from gi.repository import Adw, Gio, GLib

from slate.core.shortcuts import COMMANDS
from slate.tools import SELECT
from slate.widgets import keys
from slate.widgets.preferences import PreferencesDialog

SAVE_DELAY_MS = 400


class PreferencesController:
    def __init__(self, window):
        self.window = window
        self.settings = window.settings
        self.dialog = None
        self.window_keys = []  # [(accelerator, action)] handled by the window itself
        self._capturing = False
        self._save_source = None
        self.settings.connect(self._on_changed)

    def show(self):
        if self.dialog is None:
            self.dialog = PreferencesDialog(self.settings, self.set_capturing)
            self.dialog.connect("closed", self._on_closed)
            self.dialog.present(self.window)

    def _on_closed(self, _dialog):
        self.dialog = None

    # ----- applying --------------------------------------------------------------

    def apply_all(self):
        self.apply_color_scheme()
        self.apply_shortcuts()

    def apply_color_scheme(self):
        wants_dark = getattr(self.window.get_application(), "wants_dark", False)
        scheme = {"light": Adw.ColorScheme.FORCE_LIGHT, "dark": Adw.ColorScheme.FORCE_DARK}.get(
            self.settings["color_scheme"],
            Adw.ColorScheme.PREFER_DARK if wants_dark else Adw.ColorScheme.DEFAULT)
        Adw.StyleManager.get_default().set_color_scheme(scheme)

    def apply_shortcuts(self):
        """Register shortcuts with the application, or keep them for the window
        when a text field would otherwise lose the key."""
        app = self.window.get_application()
        self.window_keys = []
        for action, command in COMMANDS.items():
            global_keys = []
            for accel in [] if self._capturing else self.settings.keys(action):
                if command.contextual or keys.types_text(accel):
                    self.window_keys.append((accel, action))
                else:
                    global_keys.append(accel)
            app.set_accels_for_action(action, global_keys)
        keys.refresh_hints(self.window, self.settings)
        self.window.floatbar.update_tooltip()

    def set_capturing(self, capturing):
        """Switch every shortcut off while the user is typing a new one."""
        self._capturing = capturing
        self.apply_shortcuts()

    def handle_key(self, keyval, state):
        """Run a window-handled shortcut. Only call when the user isn't typing."""
        return any(keys.matches(accel, keyval, state) and self._run(action)
                   for accel, action in self.window_keys)

    def _run(self, detailed_name):
        window = self.window
        if detailed_name == "window.close":
            window.close()
            return True
        _ok, name, target = Gio.Action.parse_detailed_name(detailed_name)
        action = window.lookup_action(name.removeprefix("win."))
        if not action.get_enabled() or (name == "win.select-all" and window.tools.tool != SELECT):
            return False
        action.activate(target)
        return True

    # ----- reacting to changes -----------------------------------------------------

    def _on_changed(self, name):
        window = self.window
        if name == "color_scheme":
            self.apply_color_scheme()
        elif name == "shortcuts":
            self.apply_shortcuts()
        elif name == "show_minimap":
            window.navigator.show_minimap(self.settings[name])
        elif name in ("pressure", "snap"):  # also shown in the pen's options bar
            window.lookup_action(name).set_state(GLib.Variant("b", self.settings[name]))
        elif name == "show_grid":
            for canvas in window.canvases():
                canvas.queue_draw()
        if self._save_source is None:
            self._save_source = GLib.timeout_add(SAVE_DELAY_MS, self.save)

    def save(self):
        if self._save_source is not None:
            GLib.source_remove(self._save_source)
            self._save_source = None
        try:
            self.settings.save()
        except OSError as exc:
            self.window.toast(f"Could not save preferences: {exc.strerror or exc}")
        return GLib.SOURCE_REMOVE

    def save_if_pending(self):
        if self._save_source is not None:
            self.save()
