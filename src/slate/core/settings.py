"""The user's preferences, kept as JSON.

Only values that differ from the defaults matter; anything missing, unknown or
out of range in the file falls back to the default.
"""

import json
import os

from slate.core.files import write_atomic
from slate.core.shortcuts import COMMANDS

# name: (default, allowed) where allowed is a tuple of choices, a (low, high)
# range for floats, or None for on/off.
OPTIONS = {
    "color_scheme": ("system", ("system", "light", "dark")),
    "show_grid": (True, None),
    "show_minimap": (True, None),
    "wheel": ("zoom", ("zoom", "scroll")),  # what the mouse wheel does
    "pressure": (True, None),  # line width follows pen pressure
    "tilt": (True, None),  # tilting widens and softens the stroke
    "snap": (True, None),  # hold at the end of a drawing to tidy it
    "snap_hold": (0.6, (0.3, 1.5)),  # seconds
    "tip_pressure": (0.04, (0.01, 0.30)),  # pressure that starts a stroke or tap
}


def _valid(name, value):
    default, allowed = OPTIONS[name]
    if allowed is None:
        return isinstance(value, bool)
    if isinstance(default, float):
        return isinstance(value, (int, float)) and not isinstance(value, bool) and allowed[0] <= value <= allowed[1]
    return value in allowed


class Settings:
    def __init__(self, path):
        self.path = path
        self.values = {name: default for name, (default, _allowed) in OPTIONS.items()}
        self.custom_keys = {}  # action -> [accelerators]; [] means none
        self._listeners = []
        self._load()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as handle:
                data = json.load(handle)
            stored, keys = dict(data.get("options", {})), dict(data.get("shortcuts", {}))
        except (OSError, ValueError, TypeError, AttributeError):
            return  # first run, or an unreadable file: use the defaults
        self.values.update({n: v for n, v in stored.items() if n in OPTIONS and _valid(n, v)})
        self.custom_keys = {action: list(accels) for action, accels in keys.items()
                            if action in COMMANDS and isinstance(accels, list)
                            and all(isinstance(a, str) for a in accels)}

    def save(self):
        """Raises OSError."""
        changed = {n: v for n, v in self.values.items() if v != OPTIONS[n][0]}
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        write_atomic(self.path, json.dumps({"options": changed, "shortcuts": self.custom_keys}, indent=2).encode())

    def connect(self, listener):
        """listener(name) runs after a change; name is an option or "shortcuts"."""
        self._listeners.append(listener)

    def disconnect(self, listener):
        if listener in self._listeners:
            self._listeners.remove(listener)

    def _notify(self, name):
        for listener in list(self._listeners):
            listener(name)

    @staticmethod
    def allowed(name):
        return OPTIONS[name][1]

    def __getitem__(self, name):
        return self.values[name]

    def __setitem__(self, name, value):
        if not _valid(name, value):
            raise ValueError(f"invalid value for {name}: {value!r}")
        if self.values[name] != value:
            self.values[name] = value
            self._notify(name)

    # ----- shortcuts ----------------------------------------------------------

    def keys(self, action):
        return list(self.custom_keys.get(action, COMMANDS[action].keys))

    def is_customized(self, action):
        return action in self.custom_keys

    def set_keys(self, action, accels):
        if list(accels) == list(COMMANDS[action].keys):
            self.custom_keys.pop(action, None)
        else:
            self.custom_keys[action] = list(accels)
        self._notify("shortcuts")

    def reset_keys(self, action=None):
        """Restore one command's default keys, or all of them."""
        if action is None:
            self.custom_keys.clear()
        else:
            self.custom_keys.pop(action, None)
        self._notify("shortcuts")
