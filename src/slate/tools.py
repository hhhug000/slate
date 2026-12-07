"""Tool state shared by the window (header bar) and every canvas."""

from slate.constants import COLORS, SIZE_WIDTH


class ToolState:
    def __init__(self):
        self.tool = "pen"  # "pen" or "eraser"
        self.color_key = "charcoal"
        self.size_key = "medium"
        self.space_held = False

    @property
    def rgb(self):
        return COLORS[self.color_key][1]

    @property
    def base_width(self):
        return SIZE_WIDTH[self.size_key]
