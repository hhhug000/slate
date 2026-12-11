"""Presets, tuning values and the app stylesheet."""

APP_ID = "io.github.slate_whiteboard.Slate"
FILE_FORMAT = "slate"
FILE_VERSION = 4

# Palette, shown as a grid: one column per hue, rows light / normal / dark.
_HUES = (
    # key, label, light, normal, dark
    ("charcoal", "Charcoal", "#9a9996", "#2b2b30", "#000000"),
    ("red", "Red", "#f66151", "#d62929", "#8f1414"),
    ("orange", "Orange", "#ffa348", "#e66100", "#9c4100"),
    ("yellow", "Yellow", "#f8e45c", "#f5c211", "#a87b00"),
    ("green", "Green", "#57e389", "#21944a", "#115c2c"),
    ("teal", "Teal", "#5bc8c0", "#12877f", "#0a5450"),
    ("blue", "Blue", "#62a0ea", "#1c61d9", "#123d8a"),
    ("purple", "Purple", "#c061cb", "#813d9c", "#4f2161"),
    ("pink", "Pink", "#f78fc2", "#d6338a", "#8c1d59"),
)
PALETTE_COLUMNS = len(_HUES)


def _rgb(hex_color):
    return tuple(int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5))


# key -> (label, rgb, hex), in grid reading order (row by row)
COLORS = {}
for _row, _prefix, _label in ((2, "light-", "Light "), (3, "", ""), (4, "dark-", "Dark ")):
    for _hue in _HUES:
        _key, _name = _prefix + _hue[0], _label + _hue[1]
        if _key == "light-charcoal":
            _name = "Grey"
        elif _key == "dark-charcoal":
            _name = "Black"
        COLORS[_key] = (_name, _rgb(_hue[_row]), _hue[_row])

MIN_WIDTH, MAX_WIDTH = 0.8, 30.0  # thickness slider range, screen px
DEFAULT_WIDTH = 3.2

BACKGROUND = (0.988, 0.988, 0.980)
GRID_DOT = (0.0, 0.0, 0.0, 0.20)
GRID_WORLD_SPACING = 24.0  # base world-unit spacing of grid dots
GRID_MIN_PX = 14.0  # dots never get closer than this on screen

MIN_SCALE, MAX_SCALE = 0.02, 40.0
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
HIGHLIGHT_ALPHA = 0.4  # strokes at or below HIGHLIGHT_MAX_ALPHA render as highlighter
HIGHLIGHT_MAX_ALPHA = 0.5
HIGHLIGHT_WIDTH_FACTOR = 7.0  # times the thickness slider
LASER_FADE_SECONDS = 1.2
SNAP_HOLD_SECONDS = 0.6  # hold still this long at the end of a drawing to snap it
SNAP_HOLD_SLOP_PX = 5.0

CSS = """
.swatch { min-width: 16px; min-height: 16px; border-radius: 999px;
          box-shadow: inset 0 0 0 1px alpha(black, 0.18); }
.floating-toolbar { padding: 6px; border-radius: 16px;
                    background-color: @popover_bg_color; color: @popover_fg_color;
                    box-shadow: 0 2px 10px alpha(black, 0.18), 0 0 0 1px alpha(black, 0.08); }
.floating-toolbar separator { margin: 6px 2px; }
.minimap { border-radius: 11px; }
.layers-panel { min-width: 220px; }
.layer-row { border-radius: 9px; }
.layer-row.selected-layer { background-color: alpha(@accent_bg_color, 0.35); }
.canvas-card { padding: 8px; }
.canvas-card.ticked { box-shadow: 0 0 0 3px @accent_bg_color; }
.thumbnail { border-radius: 8px; }
.card-menu { margin: 14px; }
.card-menu > button { min-width: 28px; min-height: 28px; padding: 0; border-radius: 999px;
                      background-color: alpha(black, 0.55); color: white; }
.card-menu > button:hover { background-color: alpha(black, 0.75); }
.card-check { margin: 6px; padding: 3px; border-radius: 999px;
              background-color: @accent_bg_color; color: @accent_fg_color; }
/* keep toasts above the floating toolbar */
toast { margin-bottom: 128px; }
"""
CSS += "".join(f".swatch-{key} {{ background-color: {value[2]}; }}\n" for key, value in COLORS.items())
