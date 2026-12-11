# How Slate works

Slate is about 6,000 lines of Python on GTK 4, libadwaita, cairo and Pango.
Read this once, then each module's docstring.

## The layers

```
                      app.py            starts GTK
                         │
                      window/           the window: tabs, files, menus, clipboard
              ┌──────────┼───────────┐
          canvas/     widgets/      pen/        on-screen pieces
              └──────────┼───────────┘
                      drawing/          items -> pixels and PDFs
                         │
                       core/            data and files, no GTK at all

    constants.py (tuning values) and tools.py (current tool and options)
    are shared by everything above core/. paths.py (XDG folders, via GLib)
    is used by app.py and window/, which pass the paths into core/.
```

A folder may only import from folders below it. `tests/test_architecture.py`
fails if that rule is broken. Anything that can live in `core/` should,
because it is the easiest code to test.

| Folder | Modules |
| --- | --- |
| `core/` | `settings` and `shortcuts` preferences, `model` items, `page` layers and undo, `erasing` hit tests and cutting, `geometry` lasso and transforms, `snapping` shape recognition, `storage` JSON format, `files` saving and recent files, `images` embedded picture bytes |
| `drawing/` | `render` draws items, `media` decodes pictures and PDFs, `export` PNG and PDF |
| `canvas/` | `widget`, `input`, `gestures`, `selection`, `text`, `laser`, `painting` |
| `widgets/` | `toolbar`, `tool_options`, `layers_panel`, `navigator` (zoom and minimap), `home`, `preferences`, `keys` (shortcut text and matching), `style` |
| `pen/` | `stylus` reads pressure and tilt, `clicks` lets a pen press buttons |
| `window/` | `main`, `layout`, `actions`, `documents`, `home`, `layers`, `tool_state`, `preferences`, `clipboard`, `importing`, `exporting`, `dialogs` |

## The data

```
Page                     one tab, one .slate file
 ├─ title
 ├─ offset_x, offset_y, scale      where you are looking
 ├─ layers[]             bottom first
 │    └─ Layer: name, visible, items[]
 ├─ active               index of the selected layer
 └─ undo_stack, redo_stack
```

An item is one of `Stroke`, `Line`, `Shape`, `TextItem` or `ImageItem`.
Every item has a bounding box (`min_x`, `min_y`, `max_x`, `max_y`), used to
skip off-screen items and to make hit tests cheap.

Two rules explain a lot of the code:

* **`page.items` means the selected layer.** Tools that edit `page.items`
  cannot touch other layers, without having to check.
* **Items are not edited once on a page.** Moving, resizing or editing makes
  new item objects, so undo can keep references to the old ones. (The one
  exception: the renderer re-measures text, since fonts differ by machine.)

### Coordinates

* **World**: positions on the infinite page. Everything stored is world.
* **Screen**: widget pixels. `screen = world * page.scale + page.offset`.

Names starting with `s` (`sx`) are screen, `w` (`wx`) are world. Sizes the
user perceives, such as eraser radius, are in screen pixels and divided by
`page.scale` when used.

### Undo

`Page.undo_stack` holds small change objects (`core/page.py`) with `undo()`
and `redo()`. Make changes in one of two ways:

```python
page.add_item(item)            # one complete, undoable edit
page.set_items(new_list)       # likewise

before = list(page.items)      # many small changes, one undo step:
page.replace_item(i, pieces)   #   these don't record anything
page.record_replacement(before)
```

Changing `page.items` without recording leaves undo wrong.
`page.version` goes up on every change; drawing and saving watch it.

## What happens when you draw a stroke

1. **`canvas/input.py`** receives the GTK event and calls `begin()`.
2. **`canvas/widget.py`** `_new_gesture()` looks at the tool and creates a
   gesture, here `Freehand`. This function is the one place that decides
   what a press does.
3. Each movement goes `InputRouter.move()` → `gesture.move(samples)`, where a
   sample is `(x, y, pressure, tilt)`.
4. `queue_draw()` leads to **`canvas/painting.py`**, which paints cached
   bitmaps and asks the gesture to `draw()` its unfinished stroke.
5. On release, `gesture.finish()` calls `page.add_item()` and then
   `host.canvas_changed()`.
6. **`window/main.py`** `canvas_changed()` schedules autosave and updates the
   tab names and buttons.

The canvas never imports the window. It only calls the five methods of its
`host`: `canvas_changed`, `canvas_pressed`, `selection_changed`,
`layer_blocked` and `view_changed`.

### Gestures

| Class | Started by | On finish |
| --- | --- | --- |
| `Freehand` | pen, highlighter | adds a stroke, or a snapped shape |
| `ShapeDrag` | line and shape tools | adds a `Line` or `Shape` |
| `Erase` | erasers, pen's eraser end | records one undo step |
| `Lasso` | Select, on empty space | sets the selection |
| `Transform` | Select, on a selection | moves or resizes it |
| `Pan` | middle button, Space | nothing |
| `LaserDrag` | laser | nothing |
| `Gesture` | text tool, hidden layer | nothing |

## Drawing speed

Redrawing thousands of strokes for every pen movement would be too slow.
`Painter` keeps two bitmaps: the layers up to the selected one, and the
layers above it. The live item is painted between them. They are rebuilt only
when the page, view or window size changes.

When rebuilding, items outside the view are skipped. Strokes seen zoomed out
use fewer points (`Stroke.points_for_scale`). Pictures are decoded at the
size they appear on screen, with a 256 MB limit.

## Pen input

This is the least obvious code. The reason is that tablet drivers differ.

The official XP-Pen driver on KDE Wayland sends the pen tip as a mouse click
on a tablet device. GTK ignores that, so the pen only ever "hovers". Slate
has two workarounds:

* On the canvas, `InputRouter.on_stylus_hover` starts and ends strokes from
  pressure alone (the "pressure-tip" path).
* Elsewhere, `pen/clicks.py` presses the button under the pen when pressure
  rises and no real click follows.

The docstring at the top of `canvas/input.py` lists every input source and
how a press is handed between them. Run `./run.py --debug-input` to see what
your hardware really sends. **Change this code only with the tablet in hand:**
the automated tests imitate a pen but cannot reproduce a driver.

## Files

* One page is one `.slate` file, wherever the user puts it. It is JSON, with
  pictures embedded as base64.
* `core.files.Document` pairs a `Page` with its path. It writes atomically
  and refuses to overwrite a file changed by something else.
* `window/documents.py` decides *when* to write: 1.2 s after a change, never
  during a stroke, and before closing.
* Slate also stores the recent list (`~/.local/state/slate/recent.json`) and
  preferences (`~/.config/slate/settings.json`).
* `core/storage.py` still reads format versions 1 to 3. `OldLibrary` converts
  pages from the earlier hidden-library design.

If you change the format, raise `FILE_VERSION` in `constants.py` and keep
reading the old one. Bad items are skipped on load rather than failing the
whole file.

## Preferences and shortcuts

`core/settings.py` holds every remembered option, with its default and allowed
values. Code reads `settings["name"]` when it needs it (the canvas through
`tools.settings`), so most options take effect without any wiring. React to
changes in `window/preferences.py` `_on_changed` only if something must redraw.

`core/shortcuts.py` is the list of commands and default keys. Most are given
to GTK as application shortcuts. Those a text field would also want (plain
keys, and commands marked `contextual` such as copy) are matched by the window
instead, and only while you aren't typing.

Tooltips that mention a shortcut are set with `widgets.keys.hint()`, so they
follow the user's choice. Don't write key names into tooltips.

## Common changes

**A new command** (button, menu entry, shortcut)
1. Add the action in `window/actions.py`.
2. To give it a shortcut, add it to `core/shortcuts.py`.
3. Add a button or menu entry in `window/layout.py`.

**A new preference**
1. Add it to `OPTIONS` in `core/settings.py`.
2. Add its control in `widgets/preferences.py` (switch, buttons or slider, so a
   pen can use it).
3. Read `settings["name"]` where it matters.

**A new tool**
1. Name it in `tools.py`, with any options on `ToolState`.
2. Write a `Gesture` subclass and return it from `_new_gesture()`.
3. Add its button in `widgets/toolbar.py` and icon in `icons/`.
4. Optional options bar page in `widgets/tool_options.py`, with an action in
   `window/actions.py`.

**A new kind of item**
1. Class in `core/model.py`.
2. Teach it to: `core/erasing.py` (hit, erase), `core/geometry.py` (lasso,
   transform), `core/storage.py` (save, load), `drawing/render.py` (draw).
3. Raise `FILE_VERSION`.

## Tests

| Command | Covers | Needs |
| --- | --- | --- |
| `python3 -m unittest discover -s tests -t .` | `core`, `drawing`, input maths, layering rules | nothing |
| `tools/ui-tests.sh` | a real window, driven like a user | `mutter` |

Run both after any change. The window tests also fail on errors raised inside
GTK callbacks, which GTK would otherwise only print. `tests/ui_driver.py` is
the single place that knows how to poke the app; if you rename internals,
update it rather than the tests.

Not covered by tests: real pen hardware, real file-chooser dialogs, dragging
from another application, and copying from another application.

## Known rough edges

* The objects in `window/` use the window's widgets directly. It is simple,
  but they cannot be tested without a window.
* `pen/clicks.py` finds tabs by their on-screen order, because libadwaita
  does not expose them.
* `drawing/media.py` uses `Gdk.cairo_set_source_pixbuf`, which is deprecated.
* PDF pages are turned into pictures, so they blur when zoomed far in.
* Autosave runs on the main thread. A very large file (a long PDF) can cause
  a brief pause.
* A new page that has never been saved is lost if Slate crashes.
