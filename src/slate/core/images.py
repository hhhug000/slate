"""Image bytes. No GTK imports.

Images are embedded in .slate files. `Assets` only reads the separate image
folder that earlier versions used, so those canvases can be converted.
"""

import base64
import hashlib
import os
import re


class ImageSource:
    """The encoded bytes of one image, in memory or in an asset file."""

    def __init__(self, digest, data=None, path=None):
        self.digest = digest
        self.path = path
        self._data = data
        self._encoded = None

    @classmethod
    def from_bytes(cls, data):
        return cls(hashlib.sha256(data).hexdigest(), bytes(data))

    def encoded(self):
        """Base64 text of the image, kept because autosave needs it repeatedly."""
        if self._encoded is None:
            self._encoded = base64.b64encode(self.data()).decode("ascii")
        return self._encoded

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
