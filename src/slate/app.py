"""SlateApp: application object, accelerators and the entry point."""

import os
import sys

from gi.repository import Adw, Gdk, Gio, Gtk

from slate.pen import stylus
from slate.constants import APP_ID
from slate.widgets.style import CSS
from slate.window import SlateWindow


class SlateApp(Adw.Application):
    ACCELS = {
        "win.home": ["<Control>h", "<Alt>Home"],
        "win.layers": ["<Control>l"],
        "win.fullscreen": ["F11"],
        "win.new-page": ["<Control>t"],
        "win.close-page": ["<Control>w"],
        "win.undo": ["<Control>z"],
        "win.redo": ["<Control><Shift>z", "<Control>y"],
        "win.save": ["<Control>s"],
        "win.save-as": ["<Control><Shift>s"],
        "win.open": ["<Control>o"],
        "win.rename-page": ["F2"],
        "win.reset-view": ["<Control>0"],
        "win.zoom-in": ["<Control>plus", "<Control>equal", "<Control>KP_Add"],
        "win.zoom-out": ["<Control>minus", "<Control>KP_Subtract"],
        "win.tool::pen": ["<Control>1"],
        "win.tool::eraser": ["<Control>2"],
        "win.tool::pixel-eraser": ["<Control>3"],
        "win.tool::line": ["<Control>4"],
        "win.tool::shape": ["<Control>5"],
        "win.tool::text": ["<Control>6"],
        "win.tool::select": ["<Control>7"],
        "win.tool::highlighter": ["<Control>8"],
        "win.tool::laser": ["<Control>9"],
        "win.export-pdf": ["<Control>e"],
        "win.export-png": ["<Control><Shift>e"],
        "win.thinner": ["<Control>bracketleft"],
        "win.thicker": ["<Control>bracketright"],
        "window.close": ["<Control>q"],
    }

    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_OPEN)

    def do_startup(self):
        # Some desktops (KDE, for one) put the old GTK dark-mode switch in
        # settings.ini, which libadwaita warns about. Turn it off for this app
        # and ask for dark the supported way. This must happen before Adwaita
        # starts, and it leaves the user's settings file alone.
        settings = Gtk.Settings.get_default()
        wants_dark = bool(settings and settings.get_property("gtk-application-prefer-dark-theme"))
        if wants_dark:
            settings.set_property("gtk-application-prefer-dark-theme", False)
        Adw.Application.do_startup(self)
        if wants_dark:  # dark unless the system explicitly asks for light
            Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.PREFER_DARK)
        provider = Gtk.CssProvider()
        provider.load_from_string(CSS)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
        # Bundled icons (eraser tools) so they show up in every icon theme.
        icon_theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
        icon_theme.add_search_path(os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons"))
        for action, accels in self.ACCELS.items():
            self.set_accels_for_action(action, accels)

    def do_activate(self):
        window = self.get_active_window() or SlateWindow(self)
        window.present()

    def do_open(self, files, _n_files, _hint):
        # One window only, so two windows never auto-save the same file.
        window = self.get_active_window() or SlateWindow(self)
        for gfile in files:
            window.importer.load(gfile)
        window.present()


def main(argv=None):
    argv = list(sys.argv if argv is None else argv)
    if "--debug-input" in argv:
        argv.remove("--debug-input")
        stylus.DEBUG_INPUT = True
        print("[slate input] logging pen/mouse events to stderr", file=sys.stderr, flush=True)
    return SlateApp().run(argv)
