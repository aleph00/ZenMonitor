"""Entrées en lecture seule. Les valeurs MQTT ne suivent pas le codage HTTP."""
import http.client
import json
import logging
import re
import time
from collections import Counter

from .config import check, number


def startup_soc(host, timeout):
    conn = http.client.HTTPConnection(host, timeout=timeout)
    try:
        conn.request("GET", "/properties/report")
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError("Échec GET")
        report = json.loads(response.read(65536))
        if "timestamp" in report:
            stamp = report["timestamp"]
            check(number(stamp) and abs(time.time() - stamp) <= timeout + 5,
                  "Rapport HTTP périmé ou horloge décalée")
        rows = report["packData"]
        check(isinstance(rows, list), "Liste de packs absente")
        counts = Counter(r["sn"] for r in rows if isinstance(r, dict)
                         and isinstance(r.get("sn"), str))
        result = {}
        for row in rows:
            if not isinstance(row, dict):
                continue
            sn, value = row.get("sn"), row.get("socLevel")
            if isinstance(sn, str) and counts[sn] == 1 and number(value) and 0 <= value <= 100:
                result[sn] = value
        return result
    finally:
        conn.close()


class Decoder:
    def __init__(self, cfg):
        self.routes = {}
        self.unverified = {}
        self.device = cfg.mqtt["device"]
        self.packs = {p.sn: name for name, p in cfg.packs.items()}
        fields = cfg.fields

        def add(sn, field, key, low, high, scale=1, offset=0):
            if field is None:
                return
            check(re.fullmatch(r"[a-zA-Z0-9_]+", field), "Suffixe MQTT invalide")
            prefix = "" if sn == self.device else sn + "_"
            topic = f"Zendure/sensor/{sn}/{prefix}{field}"
            check(topic not in self.routes, "Champ MQTT dupliqué")
            self.routes[topic] = (self.packs.get(sn, "global"), key, low, high, scale, offset)

        add(self.device, "electricLevel", "soc_bms", 0, 100)
        add(self.device, fields.get("calibration"), "calibration", 0, 1)
        for sn in self.packs:
            for option, field in (("soc", "socLevel"), ("voltage", "totalVol")):
                if option not in fields:
                    self.unverified[f"Zendure/sensor/{sn}/{sn}_{field}"] = option
            add(sn, "batcur", "current_A", -200, 200)
            add(sn, "power", "reported_W", 0, 10000)
            add(sn, "minVol", "min_V", 0.1, 5)
            add(sn, "maxVol", "max_V", 0.1, 5)
            add(sn, fields.get("soc"), "soc_bms", 0, 100)
            add(sn, fields.get("voltage"), "voltage_V", 1, 100,
                fields.get("voltage_scale", 1))
            add(sn, fields.get("temperature"), "temperature_C", -60, 120,
                offset=fields.get("temperature_offset", 0))
            add(sn, fields.get("state"), "state", 0, 2)

    def decode(self, topic, payload, retained=False):
        if retained:
            return None
        if topic not in self.routes:
            # Signaler une piste par pack sans adopter d'unité non vérifiée.
            if topic in self.unverified:
                raw = payload if isinstance(payload, bytes) else str(payload).encode()
                row = self.observe(topic, raw, False)
                if row:
                    logging.info("%s, MQTT %s observé (%s), vérifier l'unité avant "
                                 "d'activer fields.%s", row["name"], row["field"],
                                 row["payload"], self.unverified.pop(topic))
            return None
        name, key, low, high, scale, offset = self.routes[topic]
        try:
            value = float(payload) * scale + offset
            if low <= value <= high and (key not in ("state", "calibration") or value.is_integer()):
                return name, key, value
        except (ValueError, TypeError, OverflowError):
            pass
        return name, key, None  # invalider immédiatement une mesure illisible

    def observe(self, topic, payload, retained):
        # Conserver aussi les champs pas encore décodés, sans recopier les SN.
        parts = topic.split("/")
        if len(parts) != 4 or parts[:2] != ["Zendure", "sensor"]:
            return None
        sn, key = parts[2:]
        if sn in self.packs and key.startswith(sn + "_"):
            name, key = self.packs[sn], key[len(sn)+1:]
        elif sn == self.device:
            name = "global"
        else:
            return None
        if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,40}", key):
            return None
        if any(s in key for s in [self.device, *self.packs]):
            return None
        if not re.fullmatch(rb"-?\d{1,6}(?:\.\d{1,10})?", payload):
            return None
        return dict(name=name, field=key, payload=payload.decode("ascii"), retain=retained)

    def replay_topic(self, name, field):
        if name == "global":
            return f"Zendure/sensor/{self.device}/{field}"
        sn = next(sn for sn, alias in self.packs.items() if alias == name)
        return f"Zendure/sensor/{sn}/{sn}_{field}"
