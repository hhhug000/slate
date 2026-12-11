import math
import random
import unittest

from slate.core.snapping import recognize


def rough(vertices, jitter=3.0, step=6.0, seed=1):
    """A hand-drawn version of the path through `vertices`."""
    rng = random.Random(seed)
    points = []
    for (ax, ay), (bx, by) in zip(vertices, vertices[1:]):
        n = max(2, int(math.hypot(bx - ax, by - ay) / step))
        for i in range(n):
            points.append((ax + (bx - ax) * i / n + rng.uniform(-jitter, jitter),
                           ay + (by - ay) * i / n + rng.uniform(-jitter, jitter)))
    points.append(vertices[-1])
    return points


def oval(rx, ry, turns=1.0):
    return [(300 + rx * math.cos(a), 300 + ry * math.sin(a))
            for a in (2 * math.pi * turns * i / 60 for i in range(61))]


class SnapTests(unittest.TestCase):
    def check(self, vertices, expected, **kwargs):
        for seed in range(8):
            found = recognize(rough(vertices, seed=seed, **kwargs))
            self.assertEqual(found and found[0], expected, f"seed {seed}: {found}")
        return found[1] if found else None

    def test_lines_level_out(self):
        start, end = self.check([(100, 100), (400, 112)], "line")
        self.assertAlmostEqual(start[1], end[1], delta=1e-6)
        start, end = self.check([(100, 100), (400, 300)], "line")
        self.assertGreater(end[1] - start[1], 150)

    def test_circle_and_ellipse(self):
        x0, y0, x1, y1 = self.check(oval(100, 94), "ellipse")
        self.assertAlmostEqual(x1 - x0, y1 - y0, delta=1e-6)
        x0, y0, x1, y1 = self.check(oval(160, 70), "ellipse")
        self.assertGreater((x1 - x0) / (y1 - y0), 1.8)

    def test_rectangle_and_square(self):
        x0, y0, x1, y1 = self.check([(100, 100), (400, 104), (396, 260), (102, 255), (101, 108)], "rect")
        self.assertAlmostEqual(x1 - x0, 297, delta=12)
        x0, y0, x1, y1 = self.check([(100, 100), (250, 100), (250, 245), (100, 245), (100, 100)], "rect")
        self.assertAlmostEqual(x1 - x0, y1 - y0, delta=1e-6)

    def test_triangles(self):
        self.check([(250, 100), (360, 290), (140, 290), (250, 100)], "triangle")
        corners = self.check([(100, 100), (100, 300), (400, 300), (100, 100)], "polygon")
        self.assertEqual(len(corners), 3)

    def test_tilted_square_is_a_polygon(self):
        self.assertEqual(len(self.check([(250, 100), (400, 250), (250, 400), (100, 250), (250, 100)], "polygon")), 4)

    def test_leaves_other_drawings_alone(self):
        wave = [(100 + i * 5, 200 + 50 * math.sin(i / 6)) for i in range(80)]
        self.assertIsNone(recognize(wave))
        self.assertIsNone(recognize(oval(100, 100, turns=0.5)))
        self.assertIsNone(recognize(rough([(0, 0), (20, 0)])))  # too small
        self.assertIsNone(recognize(rough([(100, 100), (300, 100), (110, 106)])))  # scribbled back
        star = [(300, 150), (335, 260), (450, 260), (360, 325), (395, 440), (300, 370),
                (205, 440), (240, 325), (150, 260), (265, 260), (300, 150)]
        self.assertIsNone(recognize(rough(star)))


if __name__ == "__main__":
    unittest.main()
