# Slate

An infinite-canvas whiteboard, built with Python 3, GTK4 and libadwaita.
It is made for notes, drawing, and teaching with a drawing tablet.

## Run

From the source tree, no install needed:

```sh
./run.py                     # opens Home
./run.py lesson.slate        # open a page file
./run.py --debug-input       # log pen/mouse events to the terminal
```

Or install the `slate` command. PyGObject comes from your distro, so the
environment must see system packages:

```sh
pipx install --system-site-packages .    # or: pip install --user .
slate
```

Run the tests with `python3 -m unittest discover -s tests -t .`

## Tablet troubleshooting

Start with `./run.py --debug-input` and draw a short line.
Each press prints which path handled it and what the event carried.

- **`stylus down` lines with pressure.** The pen works through the stylus gesture.
- **Only `drag begin` lines, with `tool=pen` and a pressure value.** The pen works through the fallback path and still has pressure.
- **Only `stylus hover` lines, then `pressure-tip down`.** The compositor never sends a tip press, so Slate starts and ends strokes from pen pressure alone. This happens with the official XP-Pen driver when the tip is mapped to a mouse click.
- **Buttons and tabs don't react to pen taps.** Slate works around this itself. When pen pressure rises over a widget and no real click arrives, it activates the widget. Popovers opened this way close with Escape or another tap on their button.
- **`tool=None` and no pressure.** The tablet driver is sending plain mouse events. With the official XP-Pen driver, switch the work area out of mouse mode in its settings.

Slate needs GTK 4.12 or newer and libadwaita 1.5 or newer.
That means Ubuntu 24.04+, Debian 13+, Fedora 39+, or current Arch.

## System packages

| Distro | Command |
| --- | --- |
| Ubuntu / Debian | `sudo apt install python3-gi python3-gi-cairo gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-poppler-0.18` |
| Fedora | `sudo dnf install python3-gobject python3-cairo gtk4 libadwaita poppler-glib` |
| Arch Linux | `sudo pacman -S python-gobject python-cairo gtk4 libadwaita poppler-glib` |

Poppler is only needed to import PDFs.

## Home and saving

Each page is one `.slate` file, saved wherever you choose. Pictures and PDF pages are inside it.

Press **Ctrl+S** on a new page to pick its file. Slate then keeps that file up to date by itself.
A dot on a tab means it has changes that aren't in a file; Slate asks before closing it.
If something else changes or moves the file, Slate won't overwrite it; use **Save As** (Ctrl+Shift+S).

Home shows recently used files. A card's menu can open, rename, remove from Home, or delete it.
**Remove from Home** leaves the file alone. **Delete File** moves it to the trash.
Renaming a page renames its file.

**Save All Tabs as One File** bundles several pages to share. Opening such a file gives copies,
so save each page again to keep changes.

If you used an earlier version, Home offers to put those pages in a folder of your choice.
The originals are kept in `~/.local/share/slate/library/moved`.

## Images and PDFs

Add pictures and PDFs to the current page by dragging them in, pasting them (Ctrl+V), or **Open** (Ctrl+O).
They go on the selected layer. Erasers don't touch them; remove one by selecting it and pressing Delete.

Each PDF page is a separate item. With the Select tool, tap a page to select it, then drag to move it.
Dragging across a page that isn't selected draws a selection loop, so you can circle writing on it.
Moving a page leaves the writing behind unless you select both.
Exporting as PDF gives one page per PDF page, unless you wrote outside them.

## Layers

The **Layers** button (Ctrl+L) opens a panel. Layers are listed top first.
Tap a name to select it and the eye to hide or show it.
The buttons below add, move up or down, rename and delete the selected layer.
Drawing, erasing, text editing and Clear only affect the selected layer.
Undo brings back a deleted layer.

## Controls

| Action | Input |
| --- | --- |
| Draw | Stylus tip, or left mouse drag |
| Snap to a shape | Draw with the pen, then hold still for a moment before lifting. Lines, circles, rectangles and triangles; the highlighter snaps to straight lines. Undo once for your original. Turn off with "Snap shapes" in the pen options |
| Highlight | Highlighter tool. Its button opens its colors; the thickness slider sets its width |
| Point without drawing | Laser tool: drag for a trail that fades. Nothing is saved |
| Straight line or arrow | Line tool, drag. Hold Shift to snap the angle |
| Rectangle, ellipse, triangle | Shape tool, drag. Hold Shift for a square or circle |
| Type text | Text tool, click and type. Enter adds a line; Esc, Ctrl+Enter or clicking elsewhere finishes. Click existing text to edit it |
| Select | Select tool: draw a loop around items, or tap one. Works on the selected layer |
| Move / resize a selection | Drag inside the box / drag the corner handle |
| Duplicate / delete a selection | Buttons above the toolbar, or Ctrl+D / Delete. Ctrl+A selects all |
| Copy / paste, also between pages | Ctrl+C / Ctrl+V, or the buttons. Pastes under the pointer |
| Edit text with the Select tool | Double-click or double-tap it |
| Export | Main menu: page as PNG (Ctrl+Shift+E), page as PDF (Ctrl+E), or all tabs as PDF |
| Tool options | Click a tool's button; click or tap elsewhere to close |
| Change color | Click the color dot, then pick a color |
| Erase whole items | Stroke Eraser tool |
| Erase only where you rub | Pixel Eraser tool |
| Erase with the pen's eraser end | Uses whichever eraser you picked last |
| Pan | Middle- or right-button drag (incl. pen side buttons), Space + drag, or two-finger touchpad scroll |
| Zoom at cursor | Mouse wheel, Ctrl + touchpad scroll, or pinch |
| Zoom in / out / reset | Ctrl + `+`, Ctrl + `-`, Ctrl + 0 |
| New / close page | Ctrl+T / Ctrl+W |
| Rename page | F2, or right-click the tab |
| Undo / redo | Ctrl+Z / Ctrl+Shift+Z (or Ctrl+Y) |
| Pen / stroke eraser / pixel eraser | Ctrl+1 / Ctrl+2 / Ctrl+3 |
| Line / shape / text | Ctrl+4 / Ctrl+5 / Ctrl+6 |
| Highlighter / laser | Ctrl+8 / Ctrl+9 |
| Thinner / thicker stroke | Ctrl+[ / Ctrl+], or the slider in the floating toolbar |
| Home | Ctrl+H |
| Fullscreen | F11, or the button in the top bar |
| Zoom buttons and minimap | Bottom right. Click the percentage for 100%; click or drag the minimap to move around |
| Open / save / save as | Ctrl+O / Ctrl+S / Ctrl+Shift+S |

## Code layout

| Module | Contents |
| --- | --- |
| `slate/app.py` | `SlateApp`, keyboard shortcuts, `main()` |
| `slate/window.py` | `SlateWindow`: tabs, header bar, dialogs, autosave and export |
| `slate/home.py` | Home grid of canvases |
| `slate/files.py` | Saving, recent files, converting old pages |
| `slate/layers.py` | Layers panel |
| `slate/selection.py` | Lasso, hit and transform geometry |
| `slate/snapping.py` | Shape recognition |
| `slate/export.py` | PNG and PDF export |
| `slate/images.py` | Embedded image data |
| `slate/media.py` | Image decoding and PDF rasterizing |
| `slate/navigator.py` | Zoom toolbar and minimap |
| `slate/canvas.py` | `InfiniteCanvas`: input handling, pan, zoom, culling, render cache |
| `slate/floatbar.py` | Floating toolbar: tools, color dot, thickness slider |
| `slate/toolopts.py` | Per-tool options bar |
| `slate/penclick.py` | Pen taps on buttons, tabs, menus and sliders when the driver sends no clicks |
| `slate/stylus.py` | Pressure, tilt, backlog and event-history helpers |
| `slate/render.py` | Cairo stroke and dot-grid drawing |
| `slate/model.py` | `Stroke`, `Page`, undo and redo history |
| `slate/storage.py` | `.slate` JSON serialization |

## File format

A `.slate` file is JSON (version 4). It stores every page's title, view position, zoom, and layers.
Each layer has a name, visibility and items.
An item has a `type` (`stroke`, `line`, `shape` or `text`), an RGBA color, and its geometry in world units.
Version 1 and 2 files still open, as a single layer.
