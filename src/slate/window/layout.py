"""Builds the window's widgets and stores the ones needed later on it.

    header bar
    tab bar
    stack ── "editor": the tabbed canvases, with floating panels on top
          └─ "home":   the grid of recent files
"""

from gi.repository import Adw, Gio, Gtk

from slate.widgets.home import HomeView
from slate.widgets.layers_panel import LayersPanel
from slate.widgets.navigator import Navigator
from slate.widgets.tool_options import ToolOptions
from slate.widgets.toolbar import FloatingToolbar

MAIN_MENU = (
    (("New Page", "win.new-page"), ("Rename Page…", "win.rename-page"), ("Clear Layer", "win.clear-page"),
     ("Reset View", "win.reset-view")),
    (("Open…", "win.open"), ("Save", "win.save"), ("Save As…", "win.save-as"),
     ("Save All Tabs as One File…", "win.export-tabs")),
    (("Export Page as PNG…", "win.export-png"), ("Export Page as PDF…", "win.export-pdf"),
     ("Export All Tabs as PDF…", "win.export-tabs-pdf")),
    (("About Slate", "win.about"),),
)


def _menu(sections):
    menu = Gio.Menu()
    for entries in sections:
        section = Gio.Menu()
        for label, action in entries:
            section.append(label, action)
        menu.append_section(None, section)
    return menu


def _button(icon, tooltip, action):
    return Gtk.Button(icon_name=icon, tooltip_text=tooltip, action_name=action, focus_on_click=False)


def build(window):
    toolbar_view = Adw.ToolbarView()
    toolbar_view.add_top_bar(_header(window))
    toolbar_view.add_top_bar(_tab_bar(window))

    window.home = HomeView(window.home_actions)
    window.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=120)
    window.stack.add_named(_editor(window), "editor")
    window.stack.add_named(window.home, "home")
    window.stack.add_controller(window.importer.drop_target())
    window.toasts = Adw.ToastOverlay(child=window.stack)
    toolbar_view.set_content(window.toasts)
    window.set_content(toolbar_view)


def _header(window):
    header = Adw.HeaderBar()
    window.window_title = Adw.WindowTitle(title="Slate")
    header.set_title_widget(window.window_title)

    header.pack_start(_button("go-home-symbolic", "Home (Ctrl+H)", "win.home"))
    header.pack_start(_button("tab-new-symbolic", "New Page (Ctrl+T)", "win.new-page"))
    window.history_box = Gtk.Box(css_classes=["linked"])
    window.history_box.append(_button("edit-undo-symbolic", "Undo (Ctrl+Z)", "win.undo"))
    window.history_box.append(_button("edit-redo-symbolic", "Redo (Ctrl+Shift+Z)", "win.redo"))
    header.pack_start(window.history_box)

    # pack_end places widgets from right to left.
    header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=_menu(MAIN_MENU),
                                   tooltip_text="Main Menu", primary=True))
    window.clear_button = _button("user-trash-symbolic", "Clear Layer", "win.clear-page")
    header.pack_end(window.clear_button)
    window.fullscreen_button = _button("view-fullscreen-symbolic", "Fullscreen (F11)", "win.fullscreen")
    header.pack_end(window.fullscreen_button)
    window.layers_button = Gtk.ToggleButton(label="Layers", tooltip_text="Layers (Ctrl+L)",
                                            action_name="win.layers", focus_on_click=False)
    header.pack_end(window.layers_button)
    window.select_button = Gtk.ToggleButton(label="Select", focus_on_click=False, visible=False)
    window.select_button.connect("toggled", lambda b: window.home.set_selecting(b.get_active()))
    header.pack_end(window.select_button)
    return header


def _tab_bar(window):
    window.tab_view = Adw.TabView()
    window.tab_view.set_menu_model(_menu([(("Rename…", "win.rename-menu-page"),
                                           ("Close", "win.close-menu-page"))]))
    window.tab_bar = Adw.TabBar(view=window.tab_view, autohide=False)
    window.tab_bar.set_end_action_widget(
        Gtk.Button(icon_name="list-add-symbolic", tooltip_text="New Page", action_name="win.new-page",
                   css_classes=["flat"]))
    return window.tab_bar


def _selection_bar():
    """Buttons for the current selection; slides in only when useful."""
    actions = Gtk.Box(spacing=2, css_classes=["floating-toolbar"])
    for label, action, tooltip in (("Copy", "win.copy", "Copy (Ctrl+C)"),
                                   ("Paste", "win.paste", "Paste (Ctrl+V)"),
                                   ("Duplicate", "win.duplicate", "Duplicate (Ctrl+D)"),
                                   ("Delete", "win.delete-selection", "Delete selection (Delete)")):
        actions.append(Gtk.Button(label=label, action_name=action, tooltip_text=tooltip,
                                  focus_on_click=False, css_classes=["flat"]))
    return Gtk.Revealer(child=actions, halign=Gtk.Align.CENTER,
                        transition_type=Gtk.RevealerTransitionType.SLIDE_UP, transition_duration=160)


def _editor(window):
    # Bottom centre, stacked: selection buttons, tool options, main toolbar.
    window.floatbar = FloatingToolbar(window.tools, on_tool_clicked=window.tool_ui.on_tool_button)
    window.options = ToolOptions(window.tools)
    window.selection_bar = _selection_bar()
    bars = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, halign=Gtk.Align.CENTER,
                   valign=Gtk.Align.END, margin_bottom=16)
    for widget in (window.selection_bar, window.options, window.floatbar):
        bars.append(widget)

    overlay = Gtk.Overlay(child=window.tab_view)
    overlay.add_overlay(bars)
    window.layers_panel = LayersPanel(window.layer_actions)  # top right
    overlay.add_overlay(window.layers_panel)
    window.navigator = Navigator(window.current_canvas)  # bottom right
    overlay.add_overlay(window.navigator)
    return overlay
