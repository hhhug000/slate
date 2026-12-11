"""Every "win.*" action: what menus, buttons and keyboard shortcuts trigger.

To add a command: add a line here, a shortcut in app.py if wanted, and a
button or menu entry in layout.py that names "win.<action>".
"""

from gi.repository import Gio, GLib


def install(window):
    documents, exporter, tool_ui = window.documents, window.exporter, window.tool_ui

    def on_canvas(method, *args):
        """Call method(canvas) on the current canvas, if one is showing."""
        canvas = window.current_canvas()
        if canvas:
            method(canvas, *args)

    def selected_tab():
        return window.tab_view.get_selected_page() if window.in_editor() else None

    def menu_tab():
        """The tab that was right-clicked, else the selected one."""
        return window.menu_tab or window.tab_view.get_selected_page()

    simple = {
        # window and views
        "fullscreen": window.toggle_fullscreen,
        "home": window.toggle_home,
        "about": window.show_about,
        # tabs
        "new-page": window.add_page,
        "close-page": lambda: window.close_tab(selected_tab()),
        "close-menu-page": lambda: window.close_tab(menu_tab()),
        "rename-page": lambda: documents.ask_rename_tab(selected_tab()),
        "rename-menu-page": lambda: documents.ask_rename_tab(menu_tab()),
        # files
        "open": window.importer.open_dialog,
        "save": documents.save_current,
        "save-as": lambda: documents.save_current(choose=True),
        "export-tabs": exporter.ask_all_tabs,
        "export-png": lambda: exporter.ask_image("png"),
        "export-pdf": lambda: exporter.ask_image("pdf"),
        "export-tabs-pdf": lambda: exporter.ask_image("pdf", all_tabs=True),
        # editing
        "undo": lambda: window.history("undo"),
        "redo": lambda: window.history("redo"),
        "clear-page": window.clear_layer,
        "copy": window.clips.copy,
        "paste": window.clips.paste,
        "duplicate": lambda: on_canvas(lambda c: c.selector.duplicate()),
        "delete-selection": lambda: on_canvas(lambda c: c.selector.delete()),
        "select-all": lambda: on_canvas(lambda c: c.selector.select_all()),
        # view of the canvas
        "zoom-in": lambda: on_canvas(lambda c: c.zoom_center(1.25)),
        "zoom-out": lambda: on_canvas(lambda c: c.zoom_center(0.8)),
        "zoom-100": lambda: on_canvas(lambda c: c.zoom_center(1.0 / c.page.scale)),
        "reset-view": lambda: on_canvas(lambda c: c.reset_view()),
        # pen thickness
        "thinner": lambda: window.floatbar.set_width(window.tools.base_width / 1.25),
        "thicker": lambda: window.floatbar.set_width(window.tools.base_width * 1.25),
    }
    for name, run in simple.items():
        action = Gio.SimpleAction.new(name, None)
        action.connect("activate", lambda _action, _value, run=run: run())
        window.add_action(action)

    # Actions holding a text value, e.g. win.tool::eraser
    tools = window.tools
    for name, initial, handler in (
        ("tool", tools.tool, tool_ui.on_tool),
        ("color", tools.color_key, tool_ui.on_color),
        ("arrow", tools.arrow, tool_ui.option("arrow")),
        ("shape", tools.shape_kind, tool_ui.option("shape_kind")),
        ("fill", tools.fill, tool_ui.option("fill")),
        ("text-size", tools.text_size, tool_ui.option("text_size")),
    ):
        action = Gio.SimpleAction.new_stateful(name, GLib.VariantType.new("s"), GLib.Variant("s", initial))
        action.connect("change-state", handler)
        window.add_action(action)

    # On/off actions: activating one flips it.
    for name, initial, handler in (
        ("pressure", tools.pressure, tool_ui.option("pressure")),
        ("dashed", tools.dashed, tool_ui.option("dashed")),
        ("snap", tools.snap, tool_ui.option("snap")),
        ("layers", False, window.on_layers_toggled),
    ):
        action = Gio.SimpleAction.new_stateful(name, None, GLib.Variant("b", initial))
        action.connect("change-state", handler)
        window.add_action(action)
