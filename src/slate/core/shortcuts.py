"""Every command that can have a keyboard shortcut, with its default keys."""

from typing import NamedTuple


class Command(NamedTuple):
    action: str  # detailed action name, e.g. "win.tool::pen"
    label: str
    keys: tuple = ()  # GTK accelerator strings
    # Handled by the window only when you aren't typing, so that it never
    # takes keys such as Ctrl+C away from a text field.
    contextual: bool = False


GROUPS = (
    ("Tools", (
        Command("win.tool::select", "Select and move", ("<Control>7",)),
        Command("win.tool::pen", "Pen", ("<Control>1",)),
        Command("win.tool::highlighter", "Highlighter", ("<Control>8",)),
        Command("win.tool::laser", "Laser pointer", ("<Control>9",)),
        Command("win.tool::line", "Line", ("<Control>4",)),
        Command("win.tool::shape", "Shape", ("<Control>5",)),
        Command("win.tool::text", "Text", ("<Control>6",)),
        Command("win.tool::eraser", "Stroke eraser", ("<Control>2",)),
        Command("win.tool::pixel-eraser", "Pixel eraser", ("<Control>3",)),
        Command("win.thinner", "Thinner stroke", ("<Control>bracketleft",)),
        Command("win.thicker", "Thicker stroke", ("<Control>bracketright",)),
    )),
    ("Editing", (
        Command("win.undo", "Undo", ("<Control>z",)),
        Command("win.redo", "Redo", ("<Control><Shift>z", "<Control>y")),
        Command("win.copy", "Copy", ("<Control>c",), contextual=True),
        Command("win.paste", "Paste", ("<Control>v",), contextual=True),
        Command("win.duplicate", "Duplicate selection", ("<Control>d",), contextual=True),
        Command("win.delete-selection", "Delete selection", ("Delete", "KP_Delete", "BackSpace"), contextual=True),
        Command("win.select-all", "Select all", ("<Control>a",), contextual=True),
        Command("win.clear-page", "Clear layer"),
    )),
    ("View", (
        Command("win.zoom-in", "Zoom in", ("<Control>plus", "<Control>equal", "<Control>KP_Add")),
        Command("win.zoom-out", "Zoom out", ("<Control>minus", "<Control>KP_Subtract")),
        Command("win.reset-view", "Reset view", ("<Control>0",)),
        Command("win.layers", "Layers panel", ("<Control>l",)),
        Command("win.fullscreen", "Fullscreen", ("F11",)),
        Command("win.home", "Home", ("<Control>h", "<Alt>Home")),
    )),
    ("Pages and files", (
        Command("win.new-page", "New page", ("<Control>t",)),
        Command("win.close-page", "Close page", ("<Control>w",)),
        Command("win.rename-page", "Rename page", ("F2",)),
        Command("win.open", "Open", ("<Control>o",)),
        Command("win.save", "Save", ("<Control>s",)),
        Command("win.save-as", "Save as", ("<Control><Shift>s",)),
        Command("win.export-tabs", "Save all tabs as one file"),
        Command("win.export-png", "Export page as PNG", ("<Control><Shift>e",)),
        Command("win.export-pdf", "Export page as PDF", ("<Control>e",)),
        Command("win.export-tabs-pdf", "Export all tabs as PDF"),
        Command("win.preferences", "Preferences", ("<Control>comma",)),
        Command("window.close", "Quit", ("<Control>q",)),
    )),
)

COMMANDS = {command.action: command for _group, commands in GROUPS for command in commands}
