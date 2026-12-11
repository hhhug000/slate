"""The application stylesheet."""

from slate.constants import COLORS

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
