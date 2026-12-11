"""Behaviour tests against a real window. Run with: tools/ui-tests.sh

Skipped by a plain `unittest discover`, so windows never pop up by surprise.
"""

import math
import os
import random
import shutil
import sys
import tempfile
import unittest
from unittest import mock

RUN = os.environ.get("SLATE_UI_TESTS") == "1"

if RUN:
    import cairo

    from slate.app import SlateApp  # first: it selects the GTK version
    from slate import paths
    from gi.repository import Adw, Gdk, Gio, GLib, Gtk
    from slate.core.files import read_notebook, write_atomic
    from slate.core.geometry import bounds
    from slate.window import SlateWindow
    from tests.ui_driver import Driver, FakeDrag, descendants, pump

APP = None


def setUpModule():
    global APP
    if not RUN:
        return
    # A safety net: each test also redirects slate.paths. GLib reads these once.
    scratch = tempfile.mkdtemp(prefix="slate-ui-xdg-")
    unittest.addModuleCleanup(shutil.rmtree, scratch, True)
    for name in ("XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CONFIG_HOME"):
        os.environ[name] = os.path.join(scratch, name)
    APP = SlateApp()
    APP.set_flags(Gio.ApplicationFlags.NON_UNIQUE)
    APP.register(None)


def wave(x, y, n=40, step=8):
    return [(x + i * step, y + 20 * math.sin(i / 5)) for i in range(n)]


def rough(vertices, seed=3):
    rng, points = random.Random(seed), []
    for (ax, ay), (bx, by) in zip(vertices, vertices[1:]):
        n = max(2, int(math.hypot(bx - ax, by - ay) / 7))
        points += [(ax + (bx - ax) * i / n + rng.uniform(-3, 3), ay + (by - ay) * i / n + rng.uniform(-3, 3))
                   for i in range(n)]
    return points + [vertices[-1]]


@unittest.skipUnless(RUN, "window tests: run tools/ui-tests.sh")
class UiCase(unittest.TestCase):
    def setUp(self):
        self.folder = os.path.realpath(tempfile.mkdtemp(prefix="slate-ui-"))
        self.addCleanup(shutil.rmtree, self.folder, True)
        # Never touch the real user's files.
        for name, target in (("recent_file", self.path("state/recent.json")),
                             ("settings_file", self.path("config/settings.json")),
                             ("old_library_dir", self.path("library"))):
            patcher = mock.patch.object(paths, name, lambda target=target: target)
            patcher.start()
            self.addCleanup(patcher.stop)
        # GTK only prints errors raised inside callbacks; make them fail the test.
        errors = []
        self.addCleanup(setattr, sys, "excepthook", sys.excepthook)
        sys.excepthook = lambda *error: (errors.append(error[1]), sys.__excepthook__(*error))
        self.addCleanup(lambda: self.assertEqual(errors, [], "errors inside GTK callbacks"))
        self._open_window()
        self.addCleanup(self._destroy)

    def _open_window(self):
        self.window = SlateWindow(APP)
        self.window.present()
        pump(0.4)
        self.ui = Driver(self.window)

    def restart(self):
        self.window.preferences.save_if_pending()
        self._destroy()
        self._open_window()

    def _destroy(self):
        self.window.destroy()
        pump(0.1)

    def path(self, name):
        return os.path.join(self.folder, name)

    def kinds(self):
        return [type(item).__name__ for item in self.ui.page.items]

    def picture(self, name="picture.png"):
        surface = cairo.ImageSurface(cairo.Format.RGB24, 300, 200)
        cr = cairo.Context(surface)
        cr.set_source_rgb(0.2, 0.5, 0.9)
        cr.paint()
        surface.write_to_png(self.path(name))
        return self.path(name)

    def pdf(self, pages=3):
        surface = cairo.PDFSurface(self.path("doc.pdf"), 595, 842)
        cr = cairo.Context(surface)
        for number in range(pages):
            cr.move_to(60, 90)
            cr.show_text(f"page {number}")
            cr.show_page()
        surface.finish()
        return self.path("doc.pdf")


class DrawingTests(UiCase):
    def test_mouse_pen_and_pressure_only_pen_draw(self):
        ui = self.ui
        ui.drag(*wave(100, 100))
        ui.pen_stroke(wave(100, 200))
        ui.pen_pressure_only(wave(100, 300))
        self.assertEqual(self.kinds(), ["Stroke"] * 3)
        self.assertTrue(all(len(item.points) > 30 for item in ui.page.items))
        self.assertGreater(min(item.min_x for item in ui.page.items), 90)

    def test_undo_redo_and_clear(self):
        ui = self.ui
        self.assertFalse(ui.enabled("undo"))
        ui.drag(*wave(100, 100))
        ui.drag(*wave(100, 200))
        ui.action("undo")
        self.assertEqual(len(ui.page.items), 1)
        ui.action("redo")
        ui.action("clear-page")
        self.assertEqual(ui.page.items, [])
        ui.action("undo")
        self.assertEqual(len(ui.page.items), 2)

    def test_erasers(self):
        ui = self.ui
        ui.drag((100, 200), (600, 200))
        ui.drag((100, 300), (600, 300))
        ui.tool("pixel-eraser")
        ui.drag((350, 180), (350, 220))
        self.assertEqual(len(ui.page.items), 3)
        ui.tool("eraser")
        ui.drag((200, 280), (200, 320))
        self.assertEqual(len(ui.page.items), 2)
        ui.action("undo")
        ui.action("undo")
        self.assertEqual(len(ui.page.items), 2)

    def test_pen_eraser_end_uses_last_eraser_even_with_pen_tool(self):
        ui = self.ui
        ui.drag((100, 200), (600, 200))
        ui.tool("pixel-eraser")
        ui.tool("pen")
        ui.pen_stroke([(300, 180), (300, 220)], eraser=True)
        self.assertEqual(len(ui.page.items), 2)

    def test_lines_and_shapes(self):
        ui = self.ui
        ui.tool("line")
        ui.window.activate_action("win.dashed", None)
        ui.shift(True)
        ui.drag((100, 100), (400, 112))
        ui.shift(False)
        line = ui.page.items[0]
        self.assertTrue(line.dashed)
        self.assertAlmostEqual(line.y0, line.y1)
        ui.tool("shape")
        ui.action("shape", "ellipse")
        ui.drag((100, 200), (300, 300))
        ui.drag((500, 200), (501, 201))  # an accidental tap
        self.assertEqual(self.kinds(), ["Line", "Shape"])
        self.assertEqual(ui.page.items[1].kind, "ellipse")

    def test_text_create_edit_and_undo(self):
        ui = self.ui
        ui.tool("text")
        ui.click(200, 200)
        self.assertTrue(ui.canvas.is_editing_text())
        ui.type("Hi\nthere")
        ui.key(Gdk.KEY_Escape)
        text = ui.page.items[0]
        self.assertEqual(text.text, "Hi\nthere")
        ui.click(*ui.canvas.world_to_screen(text.x + 5, text.y + 5))
        ui.type("!")
        ui.tool("pen")
        self.assertEqual(ui.page.items[0].text, "Hi\nthere!")
        ui.action("undo")
        self.assertEqual(ui.page.items[0].text, "Hi\nthere")

    def test_highlighter_keeps_its_own_color(self):
        ui = self.ui
        ui.tool("highlighter")
        self.assertEqual(ui.tools.color_key, "yellow")
        ui.drag(*wave(100, 100))
        self.assertEqual(ui.page.items[0].color[3], 0.4)
        ui.tool("pen")
        self.assertEqual(ui.tools.color_key, "charcoal")

    def test_laser_leaves_nothing_and_fades(self):
        ui = self.ui
        ui.tool("laser")
        version = ui.page.version
        ui.drag(*wave(100, 100))
        self.assertEqual((ui.page.items, ui.page.version), ([], version))
        pump(1.6)

    def test_hold_to_snap(self):
        ui = self.ui
        circle = [(300 + 90 * math.cos(i / 8), 300 + 90 * math.sin(i / 8)) for i in range(51)]
        ui.drag(*rough(circle), release=False)
        pump(0.9)
        ui.release()
        self.assertEqual(self.kinds(), ["Shape"])
        ui.action("undo")
        self.assertEqual(self.kinds(), ["Stroke"])
        ui.drag(*rough(circle))  # lifted at once: stays freehand
        self.assertEqual(self.kinds(), ["Stroke", "Stroke"])


class NavigationTests(UiCase):
    def test_panning(self):
        ui = self.ui
        ui.middle_drag((100, 100), (160, 130))
        self.assertEqual((ui.page.offset_x, ui.page.offset_y), (60, 30))
        ui.space(True)
        ui.drag((100, 100), (110, 100))
        ui.space(False)
        self.assertEqual((ui.page.offset_x, ui.page.items), (70, []))

    def test_zoom_bar_and_minimap(self):
        ui = self.ui
        ui.drag(*wave(100, 100))
        navigator = ui.window.navigator
        ui.tap_widget(navigator.zoom_in)
        pump(0.3)
        self.assertEqual(navigator.level.get_label(), "125%")
        ui.tap_widget(navigator.level)
        self.assertAlmostEqual(ui.page.scale, 1.0)
        before = (ui.page.offset_x, ui.page.offset_y)
        navigator.minimap.pen_drag(150, 90)
        navigator.minimap.pen_release()
        self.assertNotEqual((ui.page.offset_x, ui.page.offset_y), before)


class SelectionTests(UiCase):
    def draw_two(self):
        self.ui.drag((100, 200), (200, 220))
        self.ui.drag((100, 400), (200, 420))
        self.ui.tool("select")

    def test_lasso_move_resize_duplicate_delete(self):
        ui = self.ui
        self.draw_two()
        ui.drag((50, 150), (260, 150), (260, 260), (50, 260), (50, 152))
        self.assertEqual(ui.canvas.selection, ui.page.items[:1])
        left = ui.page.items[0].min_x
        ui.drag((150, 210), (250, 210))
        self.assertAlmostEqual(ui.page.items[0].min_x, left + 100)
        width = ui.page.items[0].max_x - ui.page.items[0].min_x
        _x0, _y0, x1, y1 = bounds(ui.canvas.selection)
        hx, hy = ui.canvas.world_to_screen(x1, y1)
        ui.drag((hx, hy), (hx + width, hy + 20))
        self.assertGreater(ui.page.items[0].max_x - ui.page.items[0].min_x, width * 1.5)
        ui.action("duplicate")
        self.assertEqual(len(ui.page.items), 3)
        ui.key(Gdk.KEY_Delete)
        self.assertEqual(len(ui.page.items), 2)
        ui.key(Gdk.KEY_a, ctrl=True)
        self.assertEqual(len(ui.canvas.selection), 2)
        ui.tool("pen")
        self.assertEqual(ui.canvas.selection, [])

    def test_copy_paste_between_pages(self):
        ui = self.ui
        self.draw_two()
        ui.key(Gdk.KEY_a, ctrl=True)
        self.assertTrue(ui.window_key(Gdk.KEY_c, ctrl=True))
        ui.action("new-page")
        ui.leave()
        self.assertTrue(ui.window_key(Gdk.KEY_v, ctrl=True))
        pump(0.1)
        self.assertEqual((len(ui.page.items), len(ui.canvas.selection)), (2, 2))

    def test_double_click_edits_text(self):
        ui = self.ui
        ui.tool("text")
        ui.click(300, 300)
        ui.type("old")
        ui.tool("select")
        text = ui.page.items[0]
        point = ui.canvas.world_to_screen(text.x + 5, text.y + 5)
        pump(0.5)
        ui.click(*point)
        self.assertFalse(ui.canvas.is_editing_text())
        ui.click(*point)
        self.assertTrue(ui.canvas.is_editing_text())
        ui.type("er")
        ui.click(900, 600)
        self.assertEqual(ui.page.items[0].text, "older")


class PictureTests(UiCase):
    def test_paste_picture_from_another_app(self):
        ui = self.ui
        with open(self.picture(), "rb") as handle:
            ui.set_clipboard("image/png", handle.read())
        self.assertTrue(ui.enabled("paste"))
        ui.action("paste")
        pump(0.5)
        self.assertEqual(self.kinds(), ["ImageItem"])
        ui.tool("eraser")
        ui.drag((0, 0), (1300, 800))
        self.assertEqual(self.kinds(), ["ImageItem"])  # erasers leave pictures alone

    def test_drop_picture_and_open_pdf_into_current_page(self):
        ui = self.ui
        self.assertTrue(ui.drop_files([self.picture()], 1000, 500))
        item = ui.page.items[0]
        centre = ui.canvas.world_to_screen(item.x + item.width / 2, item.y + item.height / 2)
        self.assertAlmostEqual(centre[0], 1000, delta=1)
        self.assertTrue(ui.load(self.pdf()))
        pump(1.0)
        papers = [i for i in ui.page.items if i.paper]
        self.assertEqual((len(papers), len(self.ui.tab_titles())), (3, 1))

    def test_pdf_page_tap_selects_but_drag_loops(self):
        ui = self.ui
        ui.load(self.pdf(2))
        pump(1.0)
        page = ui.page.items[0]
        x, y = ui.canvas.world_to_screen(page.x + 100, page.y + 200)
        ui.tool("pen")
        ui.drag((x, y), (x + 80, y))
        ink = ui.page.items[-1]
        ui.tool("select")
        ui.drag((x - 40, y - 40), (x + 130, y - 40), (x + 130, y + 40), (x - 40, y + 40), (x - 40, y - 36))
        self.assertEqual(ui.canvas.selection, [ink])
        ui.click(x + 300, y)
        ui.click(*ui.canvas.world_to_screen(page.x + 30, page.y + 60))
        self.assertEqual(ui.canvas.selection, [page])


    def test_wobbly_pen_tap_selects_a_pdf_page(self):
        ui = self.ui
        ui.load(self.pdf(1))
        pump(1.0)
        page = ui.page.items[0]
        ui.tool("select")
        for wobble in (0, 6, 12, 25):
            with self.subTest(wobble=wobble):
                ui.canvas.selector.clear()
                x, y = ui.canvas.world_to_screen(page.x + 100, page.y + 200)
                ui.pen_pressure_only([(x, y), (x + wobble, y + wobble / 2), (x + wobble / 2, y)])
                self.assertEqual(ui.canvas.selection, [page])
                self.assertIs(ui.page.items[0], page)  # and it did not move


class LayerTests(UiCase):
    def test_only_the_selected_visible_layer_changes(self):
        ui = self.ui
        ui.drag((100, 300), (600, 300))
        ui.tap_widget(ui.window.layers_button)
        ui.tap_widget(ui.window.layers_panel.buttons["add"])
        self.assertEqual([layer.name for layer in ui.page.layers], ["Layer 1", "Layer 2"])
        ui.tool("eraser")
        ui.drag((300, 250), (300, 350))
        self.assertEqual(len(ui.page.layers[0].items), 1)
        ui.tap_widget(ui.layer_row("Layer 2")[1])  # hide
        ui.tool("pen")
        ui.drag((100, 500), (300, 500))
        self.assertEqual(ui.page.layers[1].items, [])
        self.assertFalse(ui.enabled("clear-page"))
        ui.tap_widget(ui.window.layers_panel.buttons["delete"])
        self.assertEqual(len(ui.page.layers), 1)
        ui.action("undo")
        self.assertEqual(len(ui.page.layers), 2)


class ToolbarTests(UiCase):
    def test_options_bar_opens_and_closes(self):
        ui = self.ui
        line = next(b for b in ui.window.floatbar.tool_buttons if b.get_tooltip_text().startswith("Line ("))
        ui.tap_widget(line)
        self.assertTrue(ui.window.options.shown)
        ui.drag((100, 100), (300, 100))
        self.assertFalse(ui.window.options.shown)
        ui.tap_widget(ui.window.floatbar.color_button)
        pump(0.4)  # the bar slides open
        red = next(w for w in descendants(ui.window.options)
                   if isinstance(w, Gtk.Button) and w.get_tooltip_text() == "Red" and w.get_mapped())
        ui.tap_widget(red)
        self.assertEqual(ui.tools.color_key, "red")

    def test_pen_tap_buttons_and_fullscreen(self):
        ui = self.ui
        ui.tap_widget(ui.window.fullscreen_button)
        pump(0.4)
        self.assertTrue(ui.window.is_fullscreen())
        ui.tap_widget(ui.window.fullscreen_button)


class WiringTests(UiCase):
    def test_every_shortcut_menu_entry_and_button_has_its_action(self):
        from slate.core.shortcuts import COMMANDS
        from slate.window.layout import MAIN_MENU

        names = [action for action in COMMANDS if action.startswith("win.")]
        names += [action for section in MAIN_MENU for _label, action in section]
        names += [w.get_action_name() for w in descendants(self.window)
                  if isinstance(w, Gtk.Button) and (w.get_action_name() or "").startswith("win.")]
        self.assertGreater(len(names), 40)
        for name in names:
            action = name.split("::")[0].removeprefix("win.")
            self.assertIsNotNone(self.window.lookup_action(action), name)

    def test_every_tool_survives_a_drag_with_each_input(self):
        ui = self.ui
        ui.drag(*wave(100, 200))
        for tool in ("select", "pen", "highlighter", "laser", "line", "shape", "text", "eraser", "pixel-eraser"):
            with self.subTest(tool):
                ui.tool(tool)
                for drag in (ui.drag, lambda *p: ui.pen_stroke(list(p)), lambda *p: ui.pen_pressure_only(list(p))):
                    drag((150, 180), (250, 260), (300, 200))
                    pump(0.05)

    def test_pen_takes_over_from_the_mouse_path_and_lost_releases_recover(self):
        ui = self.ui
        ui.drag((100, 100), (150, 100), release=False)
        ui.mouse_is_down()
        ui.pen_stroke([(150, 100), (300, 120)])  # same press, now reported as a pen
        self.assertEqual(self.kinds(), ["Stroke"])
        ui.canvas.input.on_pan_begin(FakeDrag(Gdk.BUTTON_MIDDLE), 10, 10)
        ui.drag(*wave(100, 300))  # the pan's release never came
        self.assertEqual(self.kinds(), ["Stroke", "Stroke"])

    def test_home_menu_selection_and_layer_buttons(self):
        ui = self.ui
        ui.drag(*wave(100, 100))
        ui.save_to(self.path("a.slate"))
        ui.tap_widget(ui.window.layers_button)
        ui.tap_widget(ui.window.layers_panel.buttons["add"])
        ui.tap_widget(ui.window.layers_panel.buttons["down"])
        self.assertEqual([layer.name for layer in ui.page.layers], ["Layer 2", "Layer 1"])
        ui.tap_widget(ui.window.layers_panel.buttons["up"])
        ui.tap_widget(ui.window.layers_panel.buttons["rename"])
        pump(0.4)
        ui.window.get_visible_dialog().get_extra_child().set_text("Answers")
        ui.answer("Rename")
        self.assertEqual(ui.page.layer.name, "Answers")
        ui.action("home")
        pump(0.4)
        ui.tap_widget(ui.window.select_button)
        ui.tap_widget(ui.window.home.cards[self.path("a.slate")][0])
        self.assertEqual(ui.window.home.selected, [self.path("a.slate")])
        ui.tap_widget(ui.window.home.delete_button)
        pump(0.4)
        ui.answer("Cancel")
        ui.tap_widget(ui.window.home.forget_button)
        self.assertEqual(ui.window.home.cards, {})


class PreferencesTests(UiCase):
    def open_preferences(self, page="general"):
        self.ui.action("preferences")
        dialog = self.window.preferences.dialog
        dialog.set_visible_page_name(page)
        pump(0.5)
        return dialog

    def press_in_capture(self, dialog, action, keyval, state=0):
        capture = dialog.capture(action)
        pump(0.3)
        self.assertEqual(APP.get_accels_for_action("win.undo"), [], "shortcuts must be off while typing one")
        dialog.on_capture_key(capture, action, keyval, Gdk.ModifierType(state))
        pump(0.4)
        return capture

    def test_rebinding_updates_keys_tooltips_and_survives_restart(self):
        ui = self.ui
        pen = next(b for b in self.window.floatbar.tool_buttons if b.get_tooltip_text().startswith("Pen ("))
        dialog = self.open_preferences("shortcuts")
        self.press_in_capture(dialog, "win.tool::pen", Gdk.KEY_P)
        self.assertEqual(self.window.settings.keys("win.tool::pen"), ["p"])
        self.assertEqual(pen.get_tooltip_text(), "Pen (P)")
        self.assertEqual(APP.get_accels_for_action("win.undo"), ["<Control>z"])
        dialog.close()
        pump(0.4)
        ui.tool("eraser")
        self.assertTrue(ui.key(Gdk.KEY_p))
        self.assertEqual(ui.tools.tool, "pen")
        self.restart()
        self.assertEqual(self.window.settings.keys("win.tool::pen"), ["p"])

    def test_a_single_key_shortcut_never_steals_typing(self):
        ui = self.ui
        self.window.settings.set_keys("win.tool::eraser", ["e"])
        self.assertEqual(APP.get_accels_for_action("win.tool::eraser"), [])
        ui.tool("text")
        ui.click(300, 300)
        self.assertFalse(ui.window_key(Gdk.KEY_e))  # goes on to the text
        self.assertEqual(ui.tools.tool, "text")

    def test_conflicts_move_only_after_asking(self):
        dialog = self.open_preferences("shortcuts")
        settings = self.window.settings
        self.press_in_capture(dialog, "win.redo", Gdk.KEY_z, Gdk.ModifierType.CONTROL_MASK)
        self.assertEqual(settings.keys("win.undo"), ["<Control>z"])
        visible = self.window.get_visible_dialog()
        next(w for w in descendants(visible) if isinstance(w, Gtk.Button) and w.get_label() == "Move").emit("clicked")
        pump(0.4)
        self.assertEqual((settings.keys("win.undo"), settings.keys("win.redo")), ([], ["<Control>z"]))
        self.ui.tap_widget(dialog.reset_all)
        self.assertEqual(settings.keys("win.undo"), ["<Control>z"])

    def test_remove_and_reserved_keys(self):
        dialog = self.open_preferences("shortcuts")
        settings = self.window.settings
        capture = dialog.capture("win.undo")
        pump(0.3)
        for keyval in (Gdk.KEY_space, Gdk.KEY_Shift_L, Gdk.KEY_Tab):
            dialog.on_capture_key(capture, "win.undo", keyval, Gdk.ModifierType(0))
        self.assertEqual(settings.keys("win.undo"), ["<Control>z"])
        dialog.on_capture_key(capture, "win.undo", Gdk.KEY_BackSpace, Gdk.ModifierType(0))
        pump(0.4)
        self.assertEqual(settings.keys("win.undo"), [])
        self.assertEqual(APP.get_accels_for_action("win.undo"), [])

    def test_pen_can_work_every_kind_of_control(self):
        ui = self.ui
        dialog = self.open_preferences()
        settings = self.window.settings
        ui.tap_widget(dialog.switches["show_grid"])
        pump(0.4)  # the switch animates before it changes
        self.assertFalse(settings["show_grid"])
        ui.tap_widget(dialog.choices["wheel"]["scroll"])
        self.assertEqual(settings["wheel"], "scroll")
        ui.tap_widget(dialog.choices["color_scheme"]["dark"])
        self.assertTrue(Adw.StyleManager.get_default().get_dark())
        ui.tap_widget(dialog.switches["show_minimap"])
        pump(0.4)
        self.assertFalse(self.window.navigator.map_frame.get_visible())
        dialog.set_visible_page_name("pen")
        pump(0.5)
        ui.tap_widget(dialog.scales["snap_hold"][0])  # tap the middle of the slider
        self.assertAlmostEqual(settings["snap_hold"], 0.9, delta=0.11)
        dialog.set_visible_page_name("shortcuts")
        pump(0.5)
        ui.tap_widget(dialog.key_rows["win.tool::pen"][0])  # a row opens the capture prompt
        pump(0.4)
        prompt = self.window.get_visible_dialog()
        self.assertIn("Pen", prompt.get_heading())
        ui.answer("Cancel")
        self.assertEqual(APP.get_accels_for_action("win.undo"), ["<Control>z"])

    def test_pen_options_and_preferences_stay_in_step(self):
        ui = self.ui
        ui.action("preferences")
        dialog = self.window.preferences.dialog
        self.window.activate_action("win.snap", None)
        pump(0.2)
        self.assertFalse(dialog.switches["snap"].get_active())
        dialog.switches["snap"].set_active(True)
        pump(0.2)
        self.assertTrue(self.window.lookup_action("snap").get_state().get_boolean())

    def test_settings_change_how_drawing_behaves(self):
        ui = self.ui
        self.window.settings["tip_pressure"] = 0.2
        ui.pen_pressure_only(wave(100, 100), pressure=0.1)
        self.assertEqual(ui.page.items, [])
        ui.pen_pressure_only(wave(100, 100), pressure=0.5)
        self.assertEqual(len(ui.page.items), 1)


class FileTests(UiCase):
    def test_save_autosave_and_reopen(self):
        ui = self.ui
        ui.drag(*wave(100, 100))
        self.assertEqual(ui.tab_titles(), ["• Page 1"])
        self.assertTrue(ui.save_to(self.path("Lesson.slate")))
        ui.drag(*wave(100, 300))
        pump(1.8)
        self.assertEqual(len(read_notebook(self.path("Lesson.slate"))[0][0].items), 2)
        self.assertEqual(ui.tab_titles(), ["Lesson"])
        ui.action("close-page")
        pump(0.4)
        self.assertFalse(ui.window.in_editor())
        self.assertEqual(list(ui.window.home.cards), [self.path("Lesson.slate")])
        ui.open(self.path("Lesson.slate"))
        ui.open(self.path("Lesson.slate"))
        self.assertEqual(ui.tab_titles(), ["Lesson"])

    def test_closing_and_quitting_ask_about_unsaved_pages(self):
        ui = self.ui
        ui.drag(*wave(100, 100))
        ui.action("close-page")
        pump(0.4)
        ui.answer("Cancel")
        self.assertEqual(len(ui.tab_titles()), 1)
        ui.window.close()
        pump(0.4)
        self.assertTrue(ui.window.is_visible())
        ui.answer("Cancel")
        ui.action("close-page")
        pump(0.4)
        ui.answer("Discard")
        self.assertEqual(ui.tab_titles(), [])

    def test_rename_conflict_forget_and_save_all(self):
        ui = self.ui
        ui.drag(*wave(100, 100))
        ui.save_to(self.path("a.slate"))
        self.assertTrue(ui.rename_file(self.path("a.slate"), "b"))
        self.assertEqual(ui.tab_titles(), ["b"])
        with open(self.path("b.slate"), "rb") as handle:
            write_atomic(self.path("b.slate"), handle.read() + b" ")
        ui.drag(*wave(100, 300))
        pump(1.8)
        self.assertEqual(len(read_notebook(self.path("b.slate"))[0][0].items), 1)  # not overwritten
        self.assertEqual(ui.tab_titles(), ["• b"])
        ui.save_to(self.path("c.slate"))
        ui.action("new-page")
        self.assertTrue(ui.save_all(self.path("all.slate")))
        self.assertEqual(len(read_notebook(self.path("all.slate"))[0]), 2)
        ui.action("home")
        ui.forget(self.path("c.slate"))
        self.assertNotIn(self.path("c.slate"), ui.window.home.cards)
        self.assertTrue(os.path.exists(self.path("c.slate")))

    def test_card_menu_shows_the_file_in_the_file_manager(self):
        ui = self.ui
        ui.drag(*wave(100, 100))
        ui.save_to(self.path("Lesson.slate"))
        ui.action("home")
        pump(0.4)
        launched, failure = [], []

        class FakeLauncher:
            def __init__(self, gfile):
                self.gfile = gfile

            @classmethod
            def new(cls, gfile):
                return cls(gfile)

            def open_containing_folder(self, parent, cancellable, callback):
                launched.append((self.gfile.get_path(), parent))
                callback(self, None)

            def open_containing_folder_finish(self, _result):
                if failure:
                    raise GLib.Error("no file manager is available")

        menu = ui.window.home.menus[self.path("Lesson.slate")]
        ui.tap_widget(menu)
        pump(0.3)
        popover = menu.get_popover()
        item = next(w for w in descendants(popover) if isinstance(w, Gtk.Button)
                    and isinstance(w.get_child(), Gtk.Label) and w.get_child().get_label() == "Show in File Manager")
        with mock.patch.object(Gtk, "FileLauncher", FakeLauncher):
            ui.tap_widget(item, root=popover)
            self.assertEqual(launched, [(self.path("Lesson.slate"), ui.window)])
            self.assertFalse(menu.get_popover().get_visible())
            failure.append(True)
            ui.window.home_actions.reveal(self.path("Lesson.slate"))
        pump(0.3)
        self.assertEqual(len(launched), 2)  # and the failure was reported, not raised

    def test_old_pages_move_to_a_chosen_folder(self):
        ui = self.ui
        library = paths.old_library_dir()
        os.makedirs(library)
        write_atomic(os.path.join(library, "x.slate"),
                     b'{"format":"slate","version":4,"pages":[{"title":"Old","layers":[{"items":[]}]}]}')
        os.mkdir(self.path("mine"))
        ui.migrate(self.path("mine"))
        self.assertEqual(os.listdir(self.path("mine")), ["Old.slate"])

    def test_export_png_and_pdf(self):
        ui = self.ui
        ui.drag(*wave(100, 100))
        self.assertTrue(ui.export(self.path("p.png"), "png"))
        self.assertTrue(ui.export(self.path("p.pdf"), "pdf"))


if __name__ == "__main__":
    unittest.main()
