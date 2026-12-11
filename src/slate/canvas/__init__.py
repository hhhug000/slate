"""The drawing surface.

    widget.py     InfiniteCanvas: the view, and which gesture a press starts
    input.py      InputRouter: pen, mouse, touchpad and keyboard events
    gestures.py   One class per kind of drag: draw, erase, pan, shape, laser
    selection.py  The Select tool, and copy/paste-style edits
    text.py       Typing text on the canvas
    laser.py      The fading laser-pointer trails
    painting.py   Drawing a frame, with the layer cache
"""

from slate.canvas.widget import InfiniteCanvas

__all__ = ["InfiniteCanvas"]
