import unittest
from zenmonitor.config import Monitor, Pack
from zenmonitor.model import Battery


def battery(capacity=50, hold=3600, **kwargs):
    b = Battery(Pack("<test>", capacity, capacity), Monitor(max_hold_seconds=hold, **kwargs), None, 0)
    b.receive("soc_bms", 50, 0, 0)
    return b


class Integration(unittest.TestCase):
    def test_opposite_no_ac(self):
        for cap, amps, expected in [(50, 10, 70), (60, -10, 50-100/6)]:
            b = battery(cap)
            b.receive("voltage_V", 48, 0, 0)
            b.receive("current_A", amps, 0, 0)
            b.receive("current_A", 0, 3600, 3600)
            self.assertAlmostEqual(b.s.soc, expected)
            self.assertEqual(b.s.wh_in-b.s.wh_out, amps*48)
            self.assertEqual(b.s.efc, 5/cap)
            self.assertEqual(b.s.charged-b.s.discharged, amps)

    def test_voltage_change_and_efficiency(self):
        b = battery(efficiency=0.9)
        b.receive("voltage_V", 48, 0, 0)
        b.receive("current_A", 10, 0, 0)
        b.receive("voltage_V", 50, 1800, 1800)
        self.assertEqual(b.s.wh_in, 0)
        b.receive("current_A", 10, 3600, 3600)
        self.assertEqual((b.s.wh_in, b.s.charged, b.s.remaining), (490, 10, 34))

    def test_gap(self):
        b = battery(hold=60)
        b.receive("current_A", 2, 0, 0)
        b.receive("voltage_V", 48, 50, 50)
        self.assertNotIn("soc", b.diagnostics(61, 61))
        b.receive("current_A", 2, 80, 80)
        self.assertEqual(b.s.charged, 0)
        self.assertEqual(b.s.quality, "uncertain")
        b.receive("current_A", 2, 130, 130)
        self.assertAlmostEqual(b.s.charged, 100/3600)
        self.assertNotIn("charged_Wh", b.diagnostics(130, 130))

    def test_no_soc_no_count(self):
        b = Battery(Pack("<test>", 50, 50), Monitor(), None, 0)
        for t in (0, 5):
            b.receive("current_A", 2, t, t)
        b.receive("soc_bms", 20, 7, 7)
        b.receive("current_A", 2, 8, 8)
        b.receive("soc_bms", 21, 9, 9)
        self.assertEqual(b.s.soc, 20)
        self.assertEqual(b.s.efc, 0)

    def test_no_false_zero(self):
        b = battery()
        row = b.diagnostics(0, 0)
        for field in ("current_A", "soc", "cycles_efc", "charged_Ah", "power_W", "charged_Wh"):
            self.assertNotIn(field, row)
        self.assertEqual(row["quality"], "uncertain")

    def test_unreadable_current_breaks_continuity(self):
        b = battery()
        for t, value in ((0, 10), (4, None), (6, 10)):
            b.receive("current_A", value, t, t)
        self.assertEqual(b.s.remaining, 25)
        self.assertTrue(b.s.cycle_gap)
