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

    def test_optional(self):
        topic = self.d.replay_topic("extension_a", "totalVol")
        self.assertIsNone(self.d.decode(topic, "4860"))
        self.cfg.fields.update(voltage="totalVol", voltage_scale=0.01)
        self.assertAlmostEqual(Decoder(self.cfg).decode(topic, "4860")[2], 48.6)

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
