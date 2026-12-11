"""The canvas library: every canvas, auto-saved to disk. No GTK imports.

Each canvas is one single-page .slate file named <id>.slate inside
$XDG_DATA_HOME/slate/library (usually ~/.local/share/slate/library), with
an extra "modified" timestamp. Writes are atomic (temp file + rename).
"""

import json
import os
import time
import uuid

from slate.constants import FILE_FORMAT, FILE_VERSION
from slate.images import Assets
from slate.storage import deserialize_notebook, page_to_dict


def default_directory():
    base = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, "slate", "library")


class Entry:
    __slots__ = ("id", "page", "modified")

    def __init__(self, canvas_id, page, modified):
        self.id = canvas_id
        self.page = page  # for titles and thumbnails; load() gives a fresh copy to edit
        self.modified = modified


class Library:
    def __init__(self, directory=None):
        self.directory = directory or default_directory()
        self._cache = {}  # id -> (mtime_ns, size, Entry)
        self.assets = Assets(os.path.join(self.directory, "assets"))

    @staticmethod
    def new_id():
        return uuid.uuid4().hex

    def path(self, canvas_id):
        return os.path.join(self.directory, f"{canvas_id}.slate")

    def _read(self, canvas_id):
        with open(self.path(canvas_id), "rb") as handle:
            raw = handle.read()
        pages, _selected = deserialize_notebook(raw, self.assets)
        modified = json.loads(raw).get("modified", 0)
        return Entry(canvas_id, pages[0], float(modified) if isinstance(modified, (int, float)) else 0.0)

    def entries(self):
        """All readable canvases, newest first. Unreadable files are left alone."""
        try:
            names = os.listdir(self.directory)
        except FileNotFoundError:
            return []
        found = []
        for name in names:
            canvas_id, ext = os.path.splitext(name)
            if ext != ".slate":
                continue
            try:
                info = os.stat(self.path(canvas_id))
                cached = self._cache.get(canvas_id)
                if cached is None or cached[:2] != (info.st_mtime_ns, info.st_size):
                    cached = (info.st_mtime_ns, info.st_size, self._read(canvas_id))
                    self._cache[canvas_id] = cached
            except (OSError, ValueError):
                continue
            found.append(cached[2])
        found.sort(key=lambda e: e.modified, reverse=True)
        return found

    def load(self, canvas_id):
        """A fresh Entry for editing. Raises OSError or ValueError."""
        return self._read(canvas_id)

    def save(self, canvas_id, page, overrides=None, modified=None):
        """Write a canvas; returns the "modified" time stored. Raises OSError."""
        modified = time.time() if modified is None else modified
        document = {
            "format": FILE_FORMAT,
            "version": FILE_VERSION,
            "modified": modified,
            "selected": 0,
            "pages": [page_to_dict(page, overrides, self.assets)],
        }
        os.makedirs(self.directory, exist_ok=True)
        target = self.path(canvas_id)
        temporary = target + ".tmp"
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(document, handle, separators=(",", ":"))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
        return modified

    def set_aside(self, canvas_id):
        """Remove from the library by moving into a "deleted" folder."""
        folder = os.path.join(self.directory, "deleted")
        os.makedirs(folder, exist_ok=True)
        os.replace(self.path(canvas_id), os.path.join(folder, f"{canvas_id}.slate"))


class Document:
    """Save bookkeeping for one open canvas.

    A brand-new canvas is only written once it has content, extra layers or a
    name, so opening and closing blank tabs does not litter the library.
    Panning, zooming or selecting a layer is saved without bumping the
    "modified" time.
    """

    def __init__(self, page, canvas_id=None, modified=0.0):
        self.page = page
        self.stored = canvas_id is not None
        self.id = canvas_id or Library.new_id()
        self.modified = modified
        self.renamed = False
        self._mark_saved()

    def _view(self):
        return (self.page.offset_x, self.page.offset_y, self.page.scale, self.page.active)

    def _mark_saved(self):
        self._saved_content = (self.page.version, self.page.title)
        self._saved_view = self._view()

    def save(self, library, overrides=None, force=False):
        """Write if anything changed. Raises OSError, leaving it unsaved."""
        content_changed = self._saved_content != (self.page.version, self.page.title)
        if not self.stored:
            has_content = self.page.has_items() or any((overrides or {}).values())
            if not (force or has_content or self.renamed or len(self.page.layers) > 1):
                return
        elif not (force or content_changed or self._saved_view != self._view()):
            return
        touch = force or content_changed or not self.stored
        self.modified = library.save(self.id, self.page, overrides, None if touch else self.modified)
        self.stored = True
        self._mark_saved()
