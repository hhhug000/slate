"""Tool state shared by the window, the toolbars and every canvas."""

from slate.constants import COLORS, DEFAULT_WIDTH

PEN = "pen"
LINE = "line"
SHAPE = "shape"
TEXT = "text"
SELECT = "select"
HIGHLIGHTER = "highlighter"
LASER = "laser"
STROKE_ERASER = "eraser"  # removes whole items on contact
PIXEL_ERASER = "pixel-eraser"  # cuts away only what the eraser covers
ERASERS = (STROKE_ERASER, PIXEL_ERASER)

TEXT_SIZES = {"small": 16.0, "medium": 26.0, "large": 44.0}  # screen px at creation
ARROWS = {"none": (False, False), "end": (False, True), "both": (True, True)}
DEFAULT_ERASER_RADIUS = 10.0
MIN_ERASER_RADIUS, MAX_ERASER_RADIUS = 4.0, 60.0


class ToolState:
    def __init__(self, settings):
        self.settings = settings  # core.settings.Settings: the remembered preferences
        self.tool = PEN
        self.eraser_kind = STROKE_ERASER  # last eraser picked; used by the pen's eraser end
        self._ink_color = "charcoal"
        self._highlight_color = "yellow"
        self.base_width = DEFAULT_WIDTH  # stroke thickness in screen px at full pressure
        self.space_held = False
        self.shift_held = False  # constrains lines to 15° steps, shapes to square/circle

        # Per-tool options (shown in the tool options bar).
        self.eraser_radius = DEFAULT_ERASER_RADIUS  # screen px, both erasers
        self.arrow = "none"  # line: key of ARROWS
        self.dashed = False  # line
        self.shape_kind = "rect"  # shape: rect | ellipse | triangle
        self.fill = "none"  # shape: none | tint | solid
        self.text_size = "medium"  # text: key of TEXT_SIZES

    @property
    def pressure(self):
        return self.settings["pressure"]

    @pressure.setter
    def pressure(self, value):
        self.settings["pressure"] = value

    @property
    def snap(self):
        return self.settings["snap"]

    @snap.setter
    def snap(self, value):
        self.settings["snap"] = value

    @property
    def color_key(self):
        """Color of the current tool; the highlighter remembers its own."""
        return self._highlight_color if self.tool == HIGHLIGHTER else self._ink_color

    @color_key.setter
    def color_key(self, key):
        if self.tool == HIGHLIGHTER:
            self._highlight_color = key
        else:
            self._ink_color = key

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
    def rgba(self):
        return (*self.rgb, 1.0)

    @property
    def text_px(self):
        return TEXT_SIZES[self.text_size]
