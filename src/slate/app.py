"""SlateApp: the application object and entry point."""

import sys

from gi.repository import Adw, Gdk, Gio, Gtk

from slate.pen import stylus
from slate import paths
from slate.constants import APP_ID
from slate.widgets.style import CSS
from slate.window import SlateWindow


class SlateApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_OPEN)

    def do_startup(self):
        # KDE writes GTK's old dark switch to settings.ini, which libadwaita
        # warns about. Clear it (for this process) before Adwaita starts.
        settings = Gtk.Settings.get_default()
        # The window applies this when the style preference is "System".
        self.wants_dark = bool(settings and settings.get_property("gtk-application-prefer-dark-theme"))
        if self.wants_dark:
            settings.set_property("gtk-application-prefer-dark-theme", False)
        Adw.Application.do_startup(self)
        provider = Gtk.CssProvider()
        provider.load_from_string(CSS)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
        # Bundled icons (eraser tools) so they show up in every icon theme.
        icon_theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
        icon_theme.add_search_path(paths.icon_dir())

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
