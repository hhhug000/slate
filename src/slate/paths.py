"""Where Slate keeps its own data, and where its bundled files are."""

import os
from importlib import resources

from gi.repository import GLib


def recent_file():
    return os.path.join(GLib.get_user_state_dir(), "slate", "recent.json")


def old_library_dir():
    """Used by earlier versions; only read, to convert those pages."""
    return os.path.join(GLib.get_user_data_dir(), "slate", "library")


def icon_dir():
    return str(resources.files("slate") / "icons")
