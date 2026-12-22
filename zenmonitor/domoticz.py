"""Unique sortie réseau de données. Le topic n'est pas configurable."""
import json
import logging

from .config import check

LOG = logging.getLogger(__name__)
TOPIC = "domoticz/in"

COMMON = {"soc", "soc_bms", "delta_soc", "power_W", "quality"}
GLOBAL = COMMON | {"present", "spread", "calibration"}
PACK = COMMON | {
    "current_A", "voltage_V", "temperature_C", "state", "min_V", "max_V",
    "delta_mV", "reported_W", "charged_Ah", "discharged_Ah", "charged_Wh",
    "discharged_Wh", "cycles_efc", "initial_efc", "monitoring_efc", "discharge_efc",
    "cycles_quality", "energy_quality", "age_s", "current_age_s",
}


class Publisher:
    def __init__(self, cfg):
        self.opts = cfg.domoticz
        self.last = {}
        for path in self.opts["idx"]:
            name, _, field = path.partition(".")
            check(field in GLOBAL if name == "global" else name in cfg.packs and field in PACK,
                  "Mesure Domoticz inconnue")
        if self.opts["enabled"]:
            check(not set(self.opts["idx"].values()).intersection(range(90001, 90008)),
                  "Remplacer les IDX fictifs avant activation")

    def send(self, rows, t, client):
        if not (self.opts["enabled"] or self.opts["debug"]):
            return
        for path, idx in self.opts["idx"].items():
            name, key = path.split(".")
            value = rows[name].get(key)
            if value is None:
                continue
            if idx in self.last:
                stamp, old = self.last[idx]
                changed = (value != old if isinstance(value, str) else
                           abs(value - old) >= threshold(key))
                if (t - stamp < self.opts["min_interval_seconds"]
                        or (not changed and t - stamp < self.opts["reminder_seconds"])):
                    continue
            text = value if isinstance(value, str) else format(value, ".10g")
            payload = json.dumps(dict(idx=idx, nvalue=0, svalue=text))
            if self.opts["debug"]:
                LOG.debug("%s %s", TOPIC, payload)
            if self.opts["enabled"]:
                result = client.publish(TOPIC, payload, qos=0, retain=False)
                if result.rc != 0:
                    continue
            # La simulation suit la même cadence qu'une publication réussie.
            self.last[idx] = (t, value)


def threshold(key):
    if key.endswith("_efc"):
        return 0.0001
    if key.endswith("_V"):
        return 0.001
    if key.endswith("_Ah"):
        return 0.01
    if key.endswith("_s"):
        return 60
    return 0.1
