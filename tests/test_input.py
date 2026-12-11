import unittest
from types import SimpleNamespace

from slate.pen import stylus  # first: importing slate selects the GTK version
from gi.repository import Gdk
from slate.constants import DEFAULT_PRESSURE


class InputTests(unittest.TestCase):
    def test_pressure_curve_is_monotonic(self):
        values = [stylus.pressure_to_width_factor(p / 10) for p in range(11)]
        self.assertEqual(values, sorted(values))
        self.assertGreater(values[0], 0)

    def test_tilt_deadzone(self):
        self.assertEqual(stylus.tilt_amount(0.2, 0.1), 0.0)
        self.assertAlmostEqual(stylus.tilt_amount(1.0, 1.0), 1.0)

    def test_samples_from_timecoords(self):
        # Gdk.TimeCoord fields are read-only from Python, so mimic its shape.
        axes = [0.0] * len(Gdk.TimeCoord().axes)
        axes[int(Gdk.AxisUse.X)] = 10.0
        axes[int(Gdk.AxisUse.Y)] = 20.0
        axes[int(Gdk.AxisUse.PRESSURE)] = 0.5
        coord = SimpleNamespace(axes=axes, flags=Gdk.AxisFlags.X | Gdk.AxisFlags.Y | Gdk.AxisFlags.PRESSURE)
        (x, y, p, t), = stylus.samples_from_coords([coord], dx=1, dy=2)
        self.assertEqual((x, y, p, t), (11.0, 22.0, 0.5, 0.0))

        coord.flags = Gdk.AxisFlags.X | Gdk.AxisFlags.Y
        (_x, _y, p, _t), = stylus.samples_from_coords([coord])
        self.assertEqual(p, DEFAULT_PRESSURE)

    def test_history_without_position_is_skipped(self):
        # Mouse motion history carries no X/Y axes; it must not become (0, 0).
        axes = [0.0] * len(Gdk.TimeCoord().axes)
        coord = SimpleNamespace(axes=axes, flags=Gdk.AxisFlags(0))
        self.assertEqual(stylus.samples_from_coords([coord], dx=5, dy=5), [])


    def test_plausible_samples_drops_stray_points(self):
        samples = [(105, 100, 1, 0), (0, 0, 1, 0), (110, 101, 1, 0), (120, 102, 1, 0)]
        kept = stylus.plausible_samples(samples, 100, 100)
        self.assertEqual([s[:2] for s in kept], [(105, 100), (110, 101), (120, 102)])

    def test_plausible_samples_keeps_fast_strokes(self):
        # A fast 300 px stroke with coalesced samples along the way.
        samples = [(100 + i * 30, 100 + (i % 2) * 20, 1, 0) for i in range(1, 11)]
        self.assertEqual(stylus.plausible_samples(samples, 100, 100), samples)


if __name__ == "__main__":
    unittest.main()
