"""Laser-pointer trails: drawn on top, fading out, never saved."""

import math
import time

import cairo
from gi.repository import GLib

from slate.constants import LASER_FADE_SECONDS


class LaserTrails:
    def __init__(self, canvas):
        self.canvas = canvas
        self.trails = []  # lists of (world x, world y, time)
        self._timer = None

    def start_trail(self):
        self.trails.append([])

    def add_point(self, sx, sy):
        if not self.trails:
            self.start_trail()
        wx, wy = self.canvas.screen_to_world(sx, sy)
        self.trails[-1].append((wx, wy, time.monotonic()))
        if self._timer is None:
            self._timer = GLib.timeout_add(16, self._fade)
        self.canvas.queue_draw()

    def clear(self):
        self.trails = []
        self.canvas.queue_draw()

    def _fade(self):
        oldest = time.monotonic() - LASER_FADE_SECONDS
        trails = [[p for p in trail if p[2] > oldest] for trail in self.trails]
        # Keep the newest list even when empty: the pointer may still be down.
        self.trails = [t for i, t in enumerate(trails) if t or i == len(trails) - 1]
        self.canvas.queue_draw()
        if any(self.trails):
            return GLib.SOURCE_CONTINUE
        self._timer = None
        return GLib.SOURCE_REMOVE

    def draw(self, cr, dot_at=None):
        """Draw in screen coordinates; `dot_at` is where the pointer dot goes."""
        now = time.monotonic()
        cr.save()
        cr.set_line_cap(cairo.LineCap.ROUND)
        to_screen = self.canvas.world_to_screen
        for trail in self.trails:
            for (ax, ay, _at), (bx, by, bt) in zip(trail, trail[1:]):
                life = max(0.0, 1.0 - (now - bt) / LASER_FADE_SECONDS)
                for width, alpha in ((11.0, 0.22), (4.0, 0.95)):  # glow, then core
                    cr.set_source_rgba(1.0, 0.1, 0.1, alpha * life)
                    cr.set_line_width(width * (0.4 + 0.6 * life))
                    cr.move_to(*to_screen(ax, ay))
                    cr.line_to(*to_screen(bx, by))
                    cr.stroke()
        if dot_at is not None:
            for radius, alpha in ((10.0, 0.25), (4.5, 1.0)):
                cr.arc(*dot_at, radius, 0, 2 * math.pi)
                cr.set_source_rgba(1.0, 0.1, 0.1, alpha)
                cr.fill()
        cr.restore()
