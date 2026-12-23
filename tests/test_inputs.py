import unittest
from unittest.mock import patch
from zenmonitor.config import load
from zenmonitor.telemetry import Decoder, startup_soc


class Inputs(unittest.TestCase):
    def setUp(self):
        self.cfg = load("config.example.toml")
        self.d = Decoder(self.cfg)
        self.topic = self.d.replay_topic("interne", "batcur")

    def test_signed_and_retained(self):
        self.assertEqual(self.d.decode(self.topic, b"-3.4"), ("interne", "current_A", -3.4))
        self.assertIsNone(self.d.decode(self.topic, "5", True))
        for value in ("65502", "nan", "inf", "x"):
            self.assertIsNone(self.d.decode(self.topic, value)[2])
        self.assertIsNone(self.d.decode(self.topic.replace("<interne>", "<extension_a>", 1), "1"))

    def test_mqtt_voltage_in_volts(self):
        for name in self.cfg.packs:
            topic = self.d.replay_topic(name, "totalVol")
            self.assertEqual(self.d.decode(topic, b"48.20"), (name, "voltage_V", 48.2))
            self.assertIsNone(self.d.decode(topic, b"48.20", True))
            self.assertIsNone(self.d.decode(topic, b"4820")[2])

    def test_optional_voltage_scale(self):
        self.cfg.fields.clear()
        topic = self.d.replay_topic("extension_a", "totalVol")
        self.assertIsNone(Decoder(self.cfg).decode(topic, "4860"))
        self.cfg.fields.update(voltage="totalVol", voltage_scale=0.01)
        self.assertAlmostEqual(Decoder(self.cfg).decode(topic, "4860")[2], 48.6)

    def test_unverified_fields_are_only_reported_once_per_pack(self):
        self.cfg.fields.clear()
        self.d = Decoder(self.cfg)
        with self.assertLogs(level="INFO") as logs:
            for name in ("interne", "extension_a"):
                for field, raw in (("totalVol", b"48.6"), ("socLevel", b"52")):
                    topic = self.d.replay_topic(name, field)
                    for payload, retained in ((raw, True), (b"secret", False),
                                              (raw, False), (raw, False)):
                        self.assertIsNone(self.d.decode(topic, payload, retained))
        self.assertEqual(len(logs.records), 4)
        self.assertIn("interne, MQTT totalVol observé (48.6)", logs.output[0])
        self.assertIn("extension_a, MQTT socLevel observé (52)", logs.output[3])
        self.assertNotIn("<", "".join(logs.output))

    def test_observe(self):
        row = self.d.observe(self.topic, b"-3.4", True)
        self.assertEqual(row, dict(name="interne", field="batcur", payload="-3.4", retain=True))
        self.assertIsNone(self.d.observe(self.topic, b"secret", False))
        self.assertIsNone(self.d.observe("Zendure/number/x/outputLimit", b"42", False))

    @patch("zenmonitor.telemetry.http.client.HTTPConnection")
    def test_get(self, factory):
        conn = factory.return_value
        response = conn.getresponse.return_value
        response.status = 200
        response.read.return_value = b'{"packData":[{"sn":"<a>","socLevel":23},{"sn":"<b>","socLevel":120},{"sn":"<a>","socLevel":5},{"sn":"<c>","socLevel":0}]}'
        self.assertEqual(startup_soc("localhost", 4), {"<c>": 0})
        conn.request.assert_called_once_with("GET", "/properties/report")
        conn.close.assert_called_once()

    @patch("zenmonitor.telemetry.http.client.HTTPConnection")
    def test_expired_get(self, factory):
        response = factory.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = b'{"timestamp":1,"packData":[{"sn":"<a>","socLevel":50}]}'
        with self.assertRaises(ValueError):
            startup_soc("localhost", 4)

    def test_duplicate_field(self):
        self.cfg.fields["soc"] = "batcur"
        with self.assertRaises(ValueError):
            Decoder(self.cfg)
