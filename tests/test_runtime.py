import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from zenmonitor.config import load, Monitor
from zenmonitor.domoticz import Publisher
from zenmonitor.monitor import Fleet
from zenmonitor.runtime import read_startup, replay


class Runtime(unittest.TestCase):
    def setUp(self):
        self.cfg = load("config.example.toml")

    @patch("zenmonitor.runtime.startup_soc", side_effect=TimeoutError)
    def test_timeout_once(self, get):
        f = Fleet(self.cfg, None, 0)
        with self.assertLogs(level="WARNING"):
            read_startup(f, Monitor(solarflow_host="localhost"))
        f.disconnect(0, 0)
        f.receive("interne", "soc_bms", 21, 1, 1)
        get.assert_called_once()
        self.assertTrue(f.batteries["interne"].ready)
        self.assertFalse(f.batteries["extension_a"].ready)

    def test_replay(self):
        self.cfg.fields["soc"] = "socLevel"
        lines = [json.dumps(dict(t=t, name="interne", field=key, payload=p, retain=r))
                 for t, key, p, r in [(0, "socLevel", "55", False), (0, "batcur", "10", False),
                                      (10, "batcur", "100", True), (36, "batcur", "-3.4", False)]]
        row = replay(self.cfg, lines)["interne"]
        self.assertAlmostEqual(row["soc"], 55.2)
        self.assertNotIn("charged_Wh", row)

    def test_publisher(self):
        client = Mock()
        client.publish.return_value.rc = 0
        rows = {"interne": {"soc": 55}}
        Publisher(self.cfg).send(rows, 0, client)
        self.cfg.domoticz.update(enabled=True, idx={"interne.soc": 42, "interne.voltage_V": 43})
        pub = Publisher(self.cfg)
        for t, v in [(0, 55), (3, 54), (11, 54), (200, 54.01), (311, 54.01)]:
            rows["interne"]["soc"] = v
            pub.send(rows, t, client)
        self.assertEqual(client.publish.call_count, 3)
        for call in client.publish.call_args_list:
            self.assertEqual(call.args[0], "domoticz/in")
            self.assertEqual(json.loads(call.args[1])["idx"], 42)
            self.assertFalse(call.kwargs["retain"])

    def test_example_cycle_indices(self):
        indices = self.cfg.domoticz["idx"]
        self.assertNotIn("global.power_W", indices)
        for name in self.cfg.packs:
            path = f"{name}.cycles_efc"
            with self.subTest(path=path):
                self.cfg.domoticz.update(enabled=True, idx={path: indices[path]})
                with self.assertRaisesRegex(ValueError, "IDX fictifs"):
                    Publisher(self.cfg)

    def test_debug_config(self):
        source = Path("config.example.toml").read_text()
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "config.toml"
            path.write_text("\n".join(line for line in source.splitlines()
                                       if not line.startswith("debug =")))
            self.assertFalse(load(path).domoticz["debug"])
            path.write_text(source.replace("debug = false", 'debug = "false"'))
            with self.assertRaisesRegex(ValueError, "domoticz.debug"):
                load(path)

    def test_simulation_matches_real_messages_without_publishing(self):
        self.cfg.domoticz.update(idx={"interne.cycles_efc": 42, "interne.voltage_V": 43,
                                      "extension_a.quality": 44})
        client = Mock()
        client.publish.return_value.rc = 0

        def stream():
            pub = Publisher(self.cfg)
            for t, efc in [(0, 10), (2, 11), (10, 11), (30, 11.00001),
                           (300, 11.00001), (310, 11.00001)]:
                pub.send({"interne": {"cycles_efc": efc},
                          "extension_a": {"quality": "uncertain"}}, t, client)

        with self.assertNoLogs("zenmonitor.domoticz", level="DEBUG"):
            stream()
        self.cfg.domoticz["debug"] = True
        with self.assertLogs("zenmonitor.domoticz", level="DEBUG") as simulation:
            stream()
        client.publish.assert_not_called()
        messages = [r.getMessage() for r in simulation.records]
        self.assertEqual(len(messages), 5)
        self.cfg.domoticz["enabled"] = True
        with self.assertLogs("zenmonitor.domoticz", level="DEBUG") as live:
            stream()
        published = [" ".join(call.args) for call in client.publish.call_args_list]
        self.assertEqual(messages, published)
        self.assertEqual(messages, [r.getMessage() for r in live.records])
        self.assertEqual([json.loads(m.split(" ", 1)[1])["idx"] for m in messages],
                         [42, 44, 42, 44, 42])

    def test_debug_with_example_ids(self):
        self.cfg.domoticz["debug"] = True
        pub = Publisher(self.cfg)
        rows = {name: {} for name in self.cfg.packs}
        rows["interne"]["cycles_efc"] = 152.378
        with self.assertLogs("zenmonitor.domoticz", level="DEBUG") as log:
            pub.send(rows, 0, None)
        self.assertEqual(log.records[0].getMessage(),
                         'domoticz/in {"idx": 90005, "nvalue": 0, "svalue": "152.38"}')
        self.cfg.domoticz["enabled"] = True
        with self.assertRaisesRegex(ValueError, "IDX fictifs"):
            Publisher(self.cfg)

    def test_mqtt_precision(self):
        samples = {
            "interne.soc": (12.95675, "13.0"), "interne.soc_bms": (9, "9.0"),
            "interne.delta_soc": (-0.04, "0.0"), "global.spread": (1.25, "1.3"),
            "global.soc": (12.0317, "12.0"), "global.power_W": (-165.5, "-166"),
            "interne.voltage_V": (48.65, "48.7"), "interne.min_V": (3.21, "3.2"),
            "interne.max_V": (3.24, "3.2"), "interne.delta_mV": (29.999999, "30"),
            "interne.power_W": (-0.3, "0"), "interne.reported_W": (165.7, "166"),
            "interne.cycles_efc": (0.05261846, "0.05"), "interne.initial_efc": (7, "7.00"),
            "interne.monitoring_efc": (0.005, "0.01"), "interne.discharge_efc": (0.1026, "0.10"),
            "interne.current_A": (-3.47, "-3.47"), "interne.charged_Ah": (0.128529, "0.128529"),
        }
        client = Mock()
        client.publish.return_value.rc = 0
        indices = {path: i for i, path in enumerate(samples, 1)}
        self.cfg.domoticz.update(enabled=True, idx=indices)
        rows = {"interne": {}, "global": {}}
        for path, (value, _) in samples.items():
            name, key = path.split(".")
            rows[name][key] = value
        Publisher(self.cfg).send(rows, 0, client)
        messages = [json.loads(call.args[1]) for call in client.publish.call_args_list]
        self.assertEqual({m["idx"]: m["svalue"] for m in messages},
                         {idx: samples[path][1] for path, idx in indices.items()})
        self.assertEqual(rows["interne"]["cycles_efc"], 0.05261846)

    def test_rounded_changes_and_reminders(self):
        self.cfg.domoticz.update(enabled=True, idx={"interne.cycles_efc": 42})
        client = Mock()
        client.publish.return_value.rc = 0
        pub = Publisher(self.cfg)
        for t, value in [(0, .051), (12, .05499), (24, .055), (30, .065),
                         (35, .065), (334, .071), (335, .071)]:
            pub.send({"interne": {"cycles_efc": value}}, t, client)
        self.assertEqual([json.loads(call.args[1])["svalue"] for call in client.publish.call_args_list],
                         ["0.05", "0.06", "0.07", "0.07"])

    def test_cycle_totals_per_pack(self):
        client = Mock()
        client.publish.return_value.rc = 0
        indices = {f"{name}.cycles_efc": i for i, name in enumerate(self.cfg.packs, 1)}
        self.cfg.domoticz.update(enabled=True, idx=indices)
        fleet = Fleet(self.cfg, None, 0)
        for i, pack in enumerate(fleet.batteries.values(), 1):
            pack.s.initial_cycles = 10 * i
            pack.s.efc = i / 100
            pack.s.charge_seen = True
        Publisher(self.cfg).send(fleet.diagnostics(0, 0), 0, client)
        messages = [json.loads(call.args[1]) for call in client.publish.call_args_list]
        self.assertEqual({m["idx"]: m["svalue"] for m in messages},
                         {1: "10.01", 2: "20.02", 3: "30.03"})
