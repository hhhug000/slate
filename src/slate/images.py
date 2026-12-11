"""Image bytes and their on-disk asset store. No GTK imports.

Images are kept out of canvas files in the library (so autosave stays fast):
each lives once in <library>/assets/<sha256>, shared by every copy. Exported
.slate files embed them instead, so they stay self-contained.
"""

import hashlib
import os
import re


class ImageSource:
    """The encoded bytes of one image, in memory or in an asset file."""

    def __init__(self, digest, data=None, path=None):
        self.digest = digest
        self.path = path
        self._data = data

    @classmethod
    def from_bytes(cls, data):
        return cls(hashlib.sha256(data).hexdigest(), bytes(data))

    def data(self):
        """The image bytes. Raises OSError if the asset file is missing."""
        if self._data is not None:
            return self._data
        if self.path is None:
            raise FileNotFoundError(f"image {self.digest[:8]} is not available")
        with open(self.path, "rb") as handle:
            return handle.read()


class Assets:
    def __init__(self, directory):
        self.directory = directory
        self._sources = {}

    def get(self, digest):
        """Source for a stored image. Raises ValueError for a malformed name."""
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError("bad asset name")
        source = self._sources.get(digest)
        if source is None:
            source = ImageSource(digest, path=os.path.join(self.directory, digest))
            self._sources[digest] = source
        return source

    def put(self, source):
        """Make sure the image is on disk. Raises OSError."""
        target = os.path.join(self.directory, source.digest)
        if not os.path.exists(target):
            data = source.data()
            os.makedirs(self.directory, exist_ok=True)
            with open(target + ".tmp", "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(target + ".tmp", target)
