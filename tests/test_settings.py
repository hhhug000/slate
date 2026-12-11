import json
import os
import tempfile
import unittest

from slate.core.settings import OPTIONS, Settings
from slate.core.shortcuts import COMMANDS, GROUPS


class SettingsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = os.path.join(temp.name, "config", "settings.json")

    def test_defaults_then_roundtrip(self):
        settings = Settings(self.path)
        self.assertEqual((settings["wheel"], settings.keys("win.undo")), ("zoom", ["<Control>z"]))
        settings["wheel"] = "scroll"
        settings["snap_hold"] = 1.0
        settings.set_keys("win.tool::pen", ["p"])
        settings.set_keys("win.undo", [])
        settings.save()
        again = Settings(self.path)
        self.assertEqual((again["wheel"], again["snap_hold"]), ("scroll", 1.0))
        self.assertEqual((again.keys("win.tool::pen"), again.keys("win.undo")), (["p"], []))
        with open(self.path) as handle:
            self.assertNotIn("show_grid", json.load(handle)["options"])  # only changes are stored

    def test_bad_values_fall_back_to_defaults(self):
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, "w") as handle:
            json.dump({"options": {"wheel": "spin", "snap_hold": 99, "show_grid": "yes", "extra": 1},
                       "shortcuts": {"win.nope": ["a"], "win.undo": "z", "win.redo": [1]}}, handle)
        settings = Settings(self.path)
        self.assertEqual(settings.values, {name: default for name, (default, _a) in OPTIONS.items()})
        self.assertEqual(settings.custom_keys, {})
        for broken in ("not json", "[1]", '{"options": 3}'):
            with open(self.path, "w") as handle:
                handle.write(broken)
            self.assertEqual(Settings(self.path)["wheel"], "zoom")

    def test_listeners_and_validation(self):
        settings, seen = Settings(self.path), []
        settings.connect(seen.append)
        settings["show_grid"] = True  # unchanged
        settings["show_grid"] = False
        settings.set_keys("win.undo", ["u"])
        settings.reset_keys()
        self.assertEqual(seen, ["show_grid", "shortcuts", "shortcuts"])
        with self.assertRaises(ValueError):
            settings["tip_pressure"] = 2.0

    def test_restoring_the_default_keys_is_not_a_customization(self):
        settings = Settings(self.path)
        settings.set_keys("win.undo", ["u"])
        settings.set_keys("win.undo", ["<Control>z"])
        self.assertFalse(settings.is_customized("win.undo"))


class CatalogTests(unittest.TestCase):
    def test_defaults_are_unique(self):
        self.assertEqual(len(COMMANDS), sum(len(commands) for _g, commands in GROUPS))
        keys = [key for command in COMMANDS.values() for key in command.keys]
        self.assertEqual(len(keys), len(set(keys)))


if __name__ == "__main__":
    unittest.main()
