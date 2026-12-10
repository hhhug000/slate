"""Presets, tuning values and the app stylesheet."""

APP_ID = "io.github.slate_whiteboard.Slate"
FILE_FORMAT = "slate"
FILE_VERSION = 1

COLORS = {
    "charcoal": ("Charcoal", (0.17, 0.17, 0.19)),
    "blue": ("Blue", (0.11, 0.38, 0.85)),
    "red": ("Red", (0.84, 0.16, 0.16)),
    "green": ("Green", (0.13, 0.58, 0.29)),
}
MIN_WIDTH, MAX_WIDTH = 0.8, 30.0  # thickness slider range, screen px
DEFAULT_WIDTH = 3.2

BACKGROUND = (0.988, 0.988, 0.980)
GRID_DOT = (0.0, 0.0, 0.0, 0.20)
GRID_WORLD_SPACING = 24.0  # base world-unit spacing of grid dots
GRID_MIN_PX = 14.0  # dots never get closer than this on screen

MIN_SCALE, MAX_SCALE = 0.02, 40.0
ERASER_RADIUS_PX = 10.0
MIN_POINT_DIST_PX = 0.6  # skip input points closer than this (screen px)
WIDTH_TOLERANCE = 0.06  # relative width change before a new sub-path

DEFAULT_PRESSURE = 1.0 / 1.12  # used when a device reports no pressure
# Pressure-tip fallback: start/stop strokes from pressure alone when the
# compositor/driver never delivers a "tip down" press (see canvas.py).
TIP_ON_PRESSURE = 0.04
TIP_OFF_PRESSURE = 0.012
TILT_DEADZONE = 0.35  # normalized tilt below this is "pen held normally"
TILT_MAX_WIDEN = 0.45  # +45% width at full tilt
TILT_MIN_ALPHA = 0.72  # alpha at full tilt

CSS = """
.swatch { min-width: 16px; min-height: 16px; border-radius: 999px;
          box-shadow: inset 0 0 0 1px alpha(black, 0.18); }
.swatch-charcoal { background-color: #2b2b30; }
.swatch-blue { background-color: #1c61d9; }
.swatch-red { background-color: #d62929; }
.swatch-green { background-color: #21944a; }
.floating-toolbar { padding: 6px; border-radius: 16px;
                    background-color: @popover_bg_color; color: @popover_fg_color;
                    box-shadow: 0 2px 10px alpha(black, 0.18), 0 0 0 1px alpha(black, 0.08); }
.floating-toolbar separator { margin: 6px 2px; }
/* keep toasts above the floating toolbar */
toast { margin-bottom: 72px; }
"""
