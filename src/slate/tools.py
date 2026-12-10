"""Tool state shared by the window (header bar) and every canvas."""

from slate.constants import COLORS, SIZE_WIDTH

PEN = "pen"
STROKE_ERASER = "eraser"  # removes whole strokes on contact
PIXEL_ERASER = "pixel-eraser"  # cuts away only what the eraser covers
ERASERS = (STROKE_ERASER, PIXEL_ERASER)


class ToolState:
    def __init__(self):
        self.tool = PEN  # PEN, STROKE_ERASER or PIXEL_ERASER
        self.eraser_kind = STROKE_ERASER  # last eraser picked; used by the pen's eraser end
        self.color_key = "charcoal"
        self.size_key = "medium"
        self.space_held = False

    @property
    def is_eraser(self):
        return self.tool in ERASERS

    def eraser_for_input(self):
        """Eraser to use: the selected one, else the last one picked."""
        return self.tool if self.tool in ERASERS else self.eraser_kind

    @property
    def rgb(self):
        return COLORS[self.color_key][1]

    @property
    def base_width(self):
        return SIZE_WIDTH[self.size_key]
