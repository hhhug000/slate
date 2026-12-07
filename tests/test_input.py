import unittest
from types import SimpleNamespace

from gi.repository import Gdk

from slate import stylus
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


if __name__ == "__main__":
    unittest.main()
