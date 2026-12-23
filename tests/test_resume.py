from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from zenmonitor.config import load
from zenmonitor.monitor import Fleet
from zenmonitor.storage import Storage, locked


class Resume(unittest.TestCase):
    def setUp(self):
        self.cfg = load("config.example.toml")
        self.f = Fleet(self.cfg, None, 0)
        self.values = {p.sn: 50+i for i, p in enumerate(reversed(list(self.cfg.packs.values())))}
        self.f.startup(self.values, 0, 0)
        for name in self.cfg.packs:
            for t in (0, 60):
                self.f.receive(name, "voltage_V", 48, t, t)
                self.f.receive(name, "current_A", 6, t, t)
        self.doc = self.f.snapshot(60, 60, clean=True)

    def test_equal_different_missing_late(self):
        f = Fleet(self.cfg, self.doc, 61)
        f.startup({"<interne>": 52, "<extension_a>": 44}, 0, 61)
        a, b, c = f.batteries.values()
        self.assertAlmostEqual(a.s.soc, 52.2)
        self.assertAlmostEqual(b.s.soc, 44)
        self.assertFalse(c.ready)
        self.assertEqual(c.diagnostics(0, 61)["quality"], "uncertain")
        f.receive("extension_b", "soc_bms", 60, 1, 62)
        f.startup(self.values, 2, 63)
        self.assertEqual(c.s.soc, 60)
        for name, pack in f.batteries.items():
            f.receive(name, "current_A", 6, 20, 81)
            self.assertAlmostEqual(pack.s.charged, 0.1)
            self.assertAlmostEqual(pack.s.wh_in, 4.8)
            self.assertAlmostEqual(pack.s.efc, 0.05/pack.s.capacity)

    def test_crash_and_backup(self):
        with TemporaryDirectory() as d:
            path = Path(d)/"state.json"
            with locked(path):
                with self.assertRaises(BlockingIOError), locked(path):
                    pass
                store = Storage(path)
                store.save(self.f.snapshot(60, 60))
                saved = Storage(path).load()
                for date in (61, 1000):
                    f = Fleet(self.cfg, saved, date)
                    f.startup(self.values, 0, date)
                    self.assertEqual(f.batteries["interne"].s.quality, "uncertain")
                store.save(self.doc)
                self.assertEqual(Storage(path).load(), self.doc)
                path.write_text("{")
                with self.assertLogs(level="WARNING"):
                    self.assertEqual(Storage(path).load(), saved)
                store.backup.write_text("{}")
                with self.assertLogs(level="WARNING"), self.assertRaises(ValueError):
                    Storage(path).load()

    def test_global(self):
        self.f.receive("global", "soc_bms", 50, 60, 60)
        summary = self.f.diagnostics(60, 60)["global"]
        self.assertAlmostEqual(summary["soc"], 100 * (26 + 30.6 + 30 + .3) / 170)
        self.assertAlmostEqual(summary["delta_soc"], summary["soc"] - 50)
        self.assertAlmostEqual(summary["power_W"], 3 * 6 * 48)
        self.assertEqual(summary["present"], 3)
        stale = self.f.diagnostics(121, 121)["global"]
        self.assertNotIn("soc", stale)
        self.assertNotIn("power_W", stale)
        self.assertEqual(stale["quality"], "uncertain")

    def test_no_full_from_global_or_large_current(self):
        self.f.receive("global", "calibration", 1, 61, 61)
        self.f.receive("global", "soc_bms", 100, 62, 62)
        for t in (62, 94):
            self.f.receive("interne", "soc_bms", 100, t, t)
        with self.assertLogs(level="WARNING"):
            self.f.receive("global", "calibration", 0, 95, 95)
        for pack in self.f.batteries.values():
            self.assertLess(pack.s.soc, 100)
            self.assertFalse(pack.s.last_reset)

    def test_manual_full_preserves_efc(self):
        pack = self.f.batteries["interne"]
        pack.reset(65, "manual", comment="test")
        restored = Fleet(self.cfg, self.f.snapshot(65, 65, True), 66)
        restored.startup(self.values, 0, 66)
        s = restored.batteries["interne"].s
        self.assertEqual(s.last_reset["comment"], "test")
        self.assertEqual(s.soc, 100)
        self.assertAlmostEqual(s.efc, 0.001)
        self.assertAlmostEqual(s.wh_in, 4.8)

    def test_capacity_history(self):
        self.cfg.packs["interne"] = replace(self.cfg.packs["interne"],
            initial_cycles_efc=20, initial_charged_Ah=10, effective_capacity_Ah=40)
        doc = self.doc
        for _ in range(2):
            f = Fleet(self.cfg, doc, 61)
            f.startup(self.values, 0, 61)
            doc = f.snapshot(0, 61, True)
            b = f.batteries["interne"]
            self.assertAlmostEqual(b.s.remaining, 26.1)
            self.assertEqual(b.diagnostics(0, 61)["cycles_efc"], 20.001)
            self.assertEqual(b.diagnostics(0, 61)["charged_Ah"], 10.1)
        for t in (1, 61):
            b.receive("current_A", 6, t, 61+t)
        self.assertAlmostEqual(b.s.efc, .001 + .1/80)

    def test_calibration(self):
        self.f.receive("global", "calibration", 1, 61, 61)
        for name in self.cfg.packs:
            self.f.receive(name, "soc_bms", 100, 62, 62)
            self.f.receive(name, "current_A", 0, 70, 70)
        self.f.receive("interne", "soc_bms", 100, 93, 93)
        self.f.receive("extension_a", "soc_bms", 99, 93, 93)
        prior = self.f.batteries["interne"].s.efc
        with self.assertLogs(level="WARNING"):
            self.f.receive("global", "calibration", 0, 94, 94)
        a, b, c = self.f.batteries.values()
        self.assertEqual((a.s.soc, a.s.quality, a.s.efc), (100, "valid", prior))
        self.assertEqual(a.s.last_reset["reason"], "calibration")
        self.assertLess(b.s.soc, 100)
        self.assertLess(c.s.soc, 100)
        self.assertEqual(c.s.quality, "uncertain")

    def test_disconnect(self):
        self.f.disconnect(60, 60)
        self.f.receive("interne", "current_A", 4, 61, 61)
        self.assertAlmostEqual(self.f.batteries["interne"].s.charged, .1)
        summary = self.f.diagnostics(61, 61)["global"]
        self.assertNotIn("soc", summary)
        self.assertNotIn("power_W", summary)
