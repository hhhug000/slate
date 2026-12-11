"""Choosing tools, colours and per-tool options."""

from gi.repository import GLib

from slate.tools import LASER, SELECT, TEXT
from slate.widgets.tool_options import PAGES


class ToolController:
    def __init__(self, window):
        self.window = window
        self.tools = window.tools

    # ----- "change-state" handlers for the stateful actions ------------------

    def on_tool(self, action, value):
        action.set_state(value)
        tools, window = self.tools, self.window
        tools.tool = value.get_string()
        if tools.is_eraser:
            tools.eraser_kind = tools.tool
        canvas = window.current_canvas()
        if canvas:
            if tools.tool != TEXT:
                canvas.editor.commit()
            if tools.tool != SELECT:
                canvas.selector.clear()
            if tools.tool != LASER:
                canvas.laser.clear()
            canvas.update_cursor()
            canvas.queue_draw()  # show or hide the eraser ring
        if window.options.shown and window.options.current not in (tools.tool, "color"):
            window.options.hide_options()
        window.update_selection_bar()
        # Show the new tool's own colour (the highlighter has a separate one).
        window.lookup_action("color").set_state(GLib.Variant("s", tools.color_key))
        window.floatbar.refresh()

    def on_color(self, action, value):
        action.set_state(value)
        self.tools.color_key = value.get_string()
        self.window.floatbar.refresh()
        self._apply_to_text("color_key")
        if self.tools.is_eraser:  # picking a colour means you want to draw again
            self.window.activate_action("win.tool", GLib.Variant("s", "pen"))

    def option(self, attribute):
        """A handler that stores the action's value as `tools.<attribute>`."""
        def handler(action, value):
            action.set_state(value)
            setattr(self.tools, attribute, value.unpack())
            self._apply_to_text(attribute)

        return handler

    def _apply_to_text(self, option):
        canvas = self.window.current_canvas()
        if canvas:
            canvas.editor.apply_option(option)

    # ----- the options bar ------------------------------------------------------------

    def on_tool_button(self, tool):
        """A toolbar button was clicked (even the already-active tool)."""
        options = self.window.options
        if tool not in PAGES or (options.shown and options.current == tool):
            options.hide_options()
        else:
            options.show_for(tool)

    def on_press_elsewhere(self, target=None):
        """Any press or tap: hide the options bar unless it was on it."""
        options = self.window.options
        if not options.shown:
            return
        if target is not None and (target is options or target.is_ancestor(options)
                                   or self.window.floatbar.is_tool_button(target)):
            return
        options.hide_options()
