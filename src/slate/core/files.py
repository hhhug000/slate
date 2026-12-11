"""Canvas files chosen by the user, the recent-files list, and migration of
canvases from the old automatic library. No GTK imports.

Each canvas is one self-contained .slate file (pictures and PDF pages are
embedded) wherever the user put it. Slate only remembers recently used paths,
in $XDG_STATE_HOME/slate/recent.json.
"""

import json
import os
import stat
import tempfile

from slate.core.images import Assets
from slate.core.storage import deserialize_notebook, serialize_notebook

MAX_RECENT = 60


def _xdg(variable, *fallback):
    return os.environ.get(variable) or os.path.join(os.path.expanduser("~"), *fallback)


def title_for(path):
    return os.path.splitext(os.path.basename(path))[0]


def stamp(path):
    """Identifies a file's current contents; None if it does not exist."""
    try:
        info = os.stat(path)
    except FileNotFoundError:
        return None
    return (info.st_mtime_ns, info.st_size)


def write_atomic(path, data):
    """Replace `path` so a crash never leaves it half written. Raises OSError.

    Symlinks are followed and existing permissions kept.
    """
    path = os.path.realpath(path)
    try:
        mode = stat.S_IMODE(os.stat(path).st_mode)
    except FileNotFoundError:
        umask = os.umask(0)
        os.umask(umask)
        mode = 0o666 & ~umask
    handle, temporary = tempfile.mkstemp(prefix=".slate-", suffix=".tmp", dir=os.path.dirname(path))
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    except BaseException:
        if os.path.exists(temporary):
            os.remove(temporary)
        raise


def read_notebook(path):
    """(pages, selected). Raises OSError or ValueError."""
    with open(path, "rb") as handle:
        return deserialize_notebook(handle.read())


class ChangedOnDisk(OSError):
    """The file was changed, moved or deleted by something else."""

    def __init__(self):
        super().__init__("the file was changed or moved outside Slate")


class Document:
    """Where one open canvas is saved, and whether it needs saving.

    Without a path nothing is written until the user picks one. With a path,
    save() keeps the file up to date.
    """

    def __init__(self, page, path=None):
        self.page = page
        self.path = os.path.realpath(path) if path else None
        self.renamed = False
        self._stamp = stamp(self.path) if self.path else None
        self._mark_saved()

    def _content(self):
        return (self.page.version, self.page.title)

    def _view(self):
        return (self.page.offset_x, self.page.offset_y, self.page.scale, self.page.active)

    def _mark_saved(self):
        self._saved_content = self._content()
        self._saved_view = self._view()

    @property
    def unsaved(self):
        """Would closing now lose something?"""
        if self.path is not None:
            return self._saved_content != self._content()
        worth_keeping = self.page.has_items() or self.renamed or len(self.page.layers) > 1
        return worth_keeping and self._saved_content != self._content()

    def save(self, overrides=None):
        """Write changes to the chosen file, if there is one. Raises OSError."""
        if self.path is None:
            return False
        if self._saved_content == self._content() and self._saved_view == self._view():
            return False
        if stamp(self.path) != self._stamp:
            raise ChangedOnDisk()
        self._write(self.path, overrides)
        return True

    def save_as(self, path, overrides=None):
        """Choose (or change) the file. The title becomes the file name."""
        previous = self.page.title
        self.page.title = title_for(path)
        try:
            self._write(os.path.realpath(path), overrides)
        except OSError:
            self.page.title = previous
            raise

    def _write(self, path, overrides):
        write_atomic(path, serialize_notebook([self.page], overrides=overrides))
        self.path = path
        self._stamp = stamp(path)
        self._mark_saved()

    def moved_to(self, path):
        """The file was renamed by us; keep tracking it."""
        self.path = os.path.realpath(path)
        self._stamp = stamp(self.path)


class Entry:
    __slots__ = ("path", "page", "page_count", "modified")

    def __init__(self, path, page, page_count, modified):
        self.path = path
        self.page = page  # first page, for the thumbnail
        self.page_count = page_count
        self.modified = modified


class Recent:
    """Most recently used files first, plus the folder last saved into."""

    def __init__(self, state_file=None):
        self.state_file = state_file or os.path.join(_xdg("XDG_STATE_HOME", ".local", "state"), "slate", "recent.json")
        self._cache = {}  # path -> (stamp, Entry)
        self.paths, self.folder = [], None
        try:
            with open(self.state_file, encoding="utf-8") as handle:
                state = json.load(handle)
            self.paths = [p for p in state.get("files", []) if isinstance(p, str)]
            self.folder = state.get("folder") if isinstance(state.get("folder"), str) else None
        except (OSError, ValueError, AttributeError):
            pass  # first run, or an unreadable list: start fresh

    def _store(self):
        try:
            os.makedirs(os.path.dirname(self.state_file), exist_ok=True)
            write_atomic(self.state_file, json.dumps({"files": self.paths, "folder": self.folder}).encode())
        except OSError:
            pass  # forgetting the list is harmless; the files themselves are safe

    def add(self, path):
        path = os.path.realpath(path)
        self.paths = [path] + [p for p in self.paths if p != path]
        del self.paths[MAX_RECENT:]
        self.folder = os.path.dirname(path)
        self._store()

    def remove(self, path):
        self.paths = [p for p in self.paths if p != path]
        self._store()

    def rename(self, old, new):
        self.paths = [os.path.realpath(new) if p == old else p for p in self.paths]
        self._store()

    def entries(self):
        """Readable recent files. Missing ones (an unplugged drive, say) are
        skipped but stay on the list."""
        found = []
        for path in self.paths:
            try:
                current = stamp(path)
                if current is None:
                    continue
                cached = self._cache.get(path)
                if cached is None or cached[0] != current:
                    pages, selected = read_notebook(path)
                    entry = Entry(path, pages[selected], len(pages), current[0] / 1e9)
                    cached = self._cache[path] = (current, entry)
            except (OSError, ValueError):
                continue
            found.append(cached[1])
        return found


class OldLibrary:
    """Canvases from earlier versions, which stored pictures separately."""

    def __init__(self, directory=None):
        self.directory = directory or os.path.join(_xdg("XDG_DATA_HOME", ".local", "share"), "slate", "library")

    def files(self):
        try:
            names = sorted(os.listdir(self.directory))
        except OSError:
            return []
        return [os.path.join(self.directory, n) for n in names if n.endswith(".slate")]

    def migrate(self, folder):
        """Write each old canvas as a self-contained file in `folder`.

        Originals are moved to "moved/" inside the old library, never
        deleted. Returns (new paths, number that failed).
        """
        assets = Assets(os.path.join(self.directory, "assets"))
        done, failed = [], 0
        for old in self.files():
            try:
                with open(old, "rb") as handle:
                    pages, _selected = deserialize_notebook(handle.read(), assets)
                page = pages[0]
                for item in page.visible_items() + [i for layer in page.layers for i in layer.items]:
                    source = getattr(item, "source", None)
                    if source is not None:
                        source.data()  # a missing picture must not be dropped silently
                target = unused_path(folder, page.title)
                page.title = title_for(target)
                write_atomic(target, serialize_notebook([page]))
                os.makedirs(os.path.join(self.directory, "moved"), exist_ok=True)
                os.replace(old, os.path.join(self.directory, "moved", os.path.basename(old)))
                done.append(target)
            except (OSError, ValueError):
                failed += 1
        return done, failed


def safe_name(title):
    name = title.replace("/", "-").replace("\0", "").strip().lstrip(".")
    return name[:120] or "Untitled"


def unused_path(folder, title):
    """folder/title.slate, numbered if that already exists."""
    name, number = safe_name(title), 2
    path = os.path.join(folder, f"{name}.slate")
    while os.path.exists(path):
        path = os.path.join(folder, f"{name} {number}.slate")
        number += 1
    return path
