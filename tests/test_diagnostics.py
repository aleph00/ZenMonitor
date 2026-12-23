"""Intervalles comptés et écartés, mémoire locale et diagnostics MQTT."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from zenmonitor.config import load
from zenmonitor.domoticz import Publisher
from zenmonitor.monitor import Fleet
from zenmonitor.storage import Storage
from zenmonitor.telemetry import Decoder


class Diagnostics(unittest.TestCase):
    def setUp(self):
        self.cfg = load("config.example.toml")
        self.f = Fleet(self.cfg, None, 1000)
        self.sn = self.cfg.packs["interne"].sn
        self.f.startup({self.sn: 50}, 0, 1000)

    def current(self, t, value):
        self.f.receive("interne", "current_A", value, t, 1000+t)

    def row(self, t):
        return self.f.diagnostics(t, 1000+t)["interne"]

    def test_timeout_and_resume(self):
        self.assertEqual(self.row(100)["gap_count"], 0)
        for t, amps in [(100, 6), (160, -3), (190, 0), (200, -2)]:
            self.current(t, amps)
        row = self.row(260)
        self.assertEqual((row["integrated_s"], row["charging_s"], row["discharging_s"]),
                         (100, 60, 30))
        self.assertEqual(row["gap_count"], 0)
        with self.assertLogs(level="INFO") as logs:
            stale = self.row(261)
            self.assertTrue(stale["gap_active"])
            self.assertEqual(stale["gap_s"], 61)
            self.assertEqual(stale["last_current_A"], -2)
            self.assertEqual(stale["last_soc_date"], 1200)
            self.assertEqual(stale["last_soc"], row["soc"])
            self.assertNotIn("soc", stale)
            self.f.receive("interne", "min_V", 3.2, 270, 1270)
            self.f.snapshot(275, 1275)
            self.current(280, 5)
        self.assertEqual(len(logs.records), 2)
        self.assertIn("interne", logs.output[0])
        self.assertIn("-2 A", logs.output[0])
        new = self.row(280)
        self.assertEqual((new["gap_count"], new["gap_s"], new["gap_active"]), (1, 80, False))
        self.assertEqual(new["last_gap"], dict(started=1200, ended=1280, cause="timeout",
                                               elapsed_s=80, current_A=-2))
        for key in ("soc", "cycles_efc", "charged_Ah", "discharged_Ah", "integrated_s"):
            self.assertEqual(new[key], row[key])
        self.assertEqual(new["quality"], "uncertain")
        self.current(290, 0)
        self.assertEqual(self.row(290)["charging_s"], 70)

    def test_invalid_disconnect_and_checkpoint(self):
        self.current(0, -5)
        self.current(5, None)
        self.current(6, None)
        self.f.disconnect(7, 1007)
        self.current(9, 2)
        self.assertEqual(self.row(9)["last_gap"]["cause"], "invalid")
        self.f.disconnect(12, 1012)
        doc = json.loads(json.dumps(self.f.snapshot(13, 1013)))
        self.assertEqual(doc["diagnostics"]["interne"]["gap_s"], 13)
        self.assertEqual(doc["packs"][self.sn]["gap_s"], 13)
        for clean in (True, False):
            doc["clean"] = clean
            fleet = Fleet(self.cfg, doc, 2000)
            fleet.startup({self.sn: 50}, 0, 2000)
            fleet.receive("interne", "current_A", 0, 3, 2003)
            rows = fleet.diagnostics(3, 2003)
            row = rows["interne"]
            self.assertEqual(row["last_gap"]["cause"], "disconnect")
            self.assertEqual(row["last_gap"]["current_A"], 2)
            self.assertEqual((row["gap_count"], row["gap_s"], row["integrated_s"]), (2, 16, 0))
            self.assertEqual(rows["extension_a"]["gap_count"], 0)
            self.assertNotIn("cycles_efc", row)
            self.assertEqual(row["soc"], 50)

    def test_invalid_gap_uses_backup(self):
        self.current(0, -2)
        self.current(20, 1)
        with TemporaryDirectory() as folder:
            store = Storage(Path(folder) / "state.json")
            checkpoint = self.f.snapshot(81, 1081)
            store.save(checkpoint)
            bad = self.f.snapshot(90, 1090)
            bad["packs"][self.sn]["open_gap"]["elapsed_s"] = -1
            store.save(bad)
            with self.assertLogs(level="WARNING"):
                self.assertEqual(Storage(store.path).load(), checkpoint)

    def test_old_state_and_standby(self):
        self.current(0, -3)
        self.current(60, -1)
        doc = self.f.snapshot(60, 1060, True)
        for pack in doc["packs"].values():
            for key in ("gap_count", "gap_s", "integrated_s", "charging_s",
                        "discharging_s", "open_gap", "last_gap", "soc_date"):
                del pack[key]
        fleet = Fleet(self.cfg, doc, 5000)
        row = fleet.diagnostics(0, 5000)["interne"]
        self.assertEqual(row["last_soc"], 49.9)
        self.assertEqual(row["last_soc_bms"], 50)
        self.assertEqual(row["last_soc_bms_date"], 1000)
        self.assertEqual(row["soc_bms_age_s"], 4000)
        self.assertEqual(row["soc_bms_quality"], "stale")
        self.assertEqual(row["soc_bms_source"], "http")
        self.assertNotIn("last_soc_date", row)
        self.assertNotIn("soc_bms", row)
        self.assertNotIn("soc", row)
        self.assertEqual(row["integrated_s"], 0)
        self.assertAlmostEqual(row["cycles_efc"], .0005)

    def test_both_soc_and_pack_measurements(self):
        self.cfg.fields.update(soc="socLevel")
        decoder = Decoder(self.cfg)
        for i, name in enumerate(self.cfg.packs):
            for field, value in [("socLevel", 50+i), ("batcur", -3), ("power", 145),
                                 ("maxTemp", 292.1+i),
                                 ("totalVol", 48.5), ("minVol", 3.21), ("maxVol", 3.24),
                                 ("socLevel", 48+i)]:
                topic = decoder.replay_topic(name, field)
                self.f.receive(*decoder.decode(topic, str(value)), 1, 1001)
        example = self.cfg.domoticz["idx"]
        indices = {k: i for i, k in enumerate(example, 1)}
        self.cfg.domoticz.update(enabled=True, idx=indices)
        pub = Publisher(self.cfg)
        client = Mock()
        client.publish.return_value.rc = 0

        def sent(t):
            client.reset_mock()
            pub.send(self.f.diagnostics(t, 1000+t), t, client)
            messages = {}
            for call in client.publish.call_args_list:
                self.assertEqual(call.args[0], "domoticz/in")
                self.assertFalse(call.kwargs["retain"])
                payload = json.loads(call.args[1])
                messages[payload["idx"]] = payload["svalue"]
            return {k: messages[idx] for k, idx in indices.items() if idx in messages}

        fresh = sent(1)
        for i, name in enumerate(self.cfg.packs):
            for key, value in dict(soc=50+i, soc_bms=48+i, delta_soc=2, power_W=-146,
                                   voltage_V=48.5, delta_mV=30, temperature_C=19+i).items():
                self.assertAlmostEqual(float(fresh[f"{name}.{key}"]), value)
            self.assertEqual(fresh[f"{name}.soc_bms_quality"], "fresh")
            self.assertNotIn(f"{name}.reported_W", indices)
        self.assertEqual(sent(902), {f"{name}.{key}": value for name in self.cfg.packs
                                     for key, value in (("quality", "uncertain"),
                                                        ("soc_bms_quality", "stale"))})
        self.assertEqual(self.row(902)["last_soc_bms"], 48)
        self.assertEqual(self.row(902)["soc_bms_source"], "mqtt")
        self.current(903, 0)
        self.assertNotIn("delta_soc", self.row(903))
        self.assertEqual(self.row(903)["soc"], 50)

    def test_signed_power_never_falls_back_to_unsigned_power(self):
        self.f.receive("interne", "reported_W", 165, 0, 1000)
        self.current(0, -3.4)
        self.assertNotIn("power_W", self.row(0))
        self.f.receive("interne", "voltage_V", 48.2, 1, 1001)
        self.assertAlmostEqual(self.row(1)["power_W"], -163.88)
        self.current(10, 3.4)
        self.assertAlmostEqual(self.row(10)["power_W"], 163.88)
        self.current(20, 0)
        self.assertEqual(self.row(20)["power_W"], 0)
        self.f.receive("interne", "reported_W", 160, 62, 1062)
        self.assertEqual(self.row(62)["reported_W"], 160)
        self.assertNotIn("power_W", self.row(62))

    def test_pack_temperature_expires_independently(self):
        decoder = Decoder(self.cfg)
        topic = decoder.replay_topic("interne", "maxTemp")
        self.assertIsNone(decoder.decode(topic, b"292.1", True))
        self.assertIsNone(decoder.decode(decoder.replay_topic("global", "hyperTmp"), b"304.1"))
        for raw in (b"2921", b"19", b"nan"):
            self.assertIsNone(decoder.decode(topic, raw)[2])
        self.f.receive(*decoder.decode(topic, b"292.1"), 0, 1000)
        self.assertEqual(self.row(0)["temperature_C"], 19)
        self.current(55, 1)
        row = self.row(61)
        self.assertNotIn("temperature_C", row)
        self.assertEqual(row["last_temperature_C"], 19)
        self.assertEqual(row["temperature_age_s"], 61)
        self.assertEqual(row["last_temperature_date"], 1000)
        self.assertNotIn("last_temperature_C", self.f.diagnostics(61, 1061)["extension_a"])
        restored = Fleet(self.cfg, self.f.snapshot(61, 1061, True), 1070)
        row = restored.diagnostics(0, 1070)["interne"]
        self.assertNotIn("temperature_C", row)
        self.assertEqual(row["temperature_age_s"], 70)

    def test_incomplete_or_expired_cells(self):
        self.f.receive("interne", "min_V", 3.22, 1, 1001)
        self.f.receive("extension_a", "max_V", 3.23, 1, 1001)
        self.assertNotIn("delta_mV", self.row(1))
        self.f.receive("interne", "max_V", 3.21, 2, 1002)
        self.assertNotIn("delta_mV", self.row(2))
        self.f.receive("interne", "max_V", 3.25, 62, 1062)
        self.assertNotIn("delta_mV", self.row(62))

    def test_example_protection_and_no_historical_publication(self):
        indices = self.cfg.domoticz["idx"]
        for key, idx in indices.items():
            self.cfg.domoticz.update(enabled=True, idx={key: idx})
            with self.assertRaisesRegex(ValueError, "IDX fictifs"):
                Publisher(self.cfg)
        for key in ("last_soc", "last_soc_bms", "last_current_A", "last_temperature_C", "last_gap"):
            self.cfg.domoticz.update(idx={f"interne.{key}": 42})
            with self.assertRaisesRegex(ValueError, "inconnue"):
                Publisher(self.cfg)
