"""Reprise, calibration et diagnostics des trois packs."""
import logging

from .config import check
from .model import Battery


class Fleet:
    def __init__(self, cfg, saved, date):
        self.opts = cfg.monitor
        self.ids = {name: p.sn for name, p in cfg.packs.items()}
        prior = saved["packs"] if saved else {}
        check(not saved or set(prior) == set(self.ids.values()),
              "Les SN configurés diffèrent de l'état sauvegardé")
        interrupted = saved and (not saved["clean"] or
                                 not 0 <= date - saved["date"] <= self.opts.max_hold_seconds)
        self.batteries = {name: Battery(p, self.opts, prior.get(p.sn), date, interrupted, name)
                          for name, p in cfg.packs.items()}
        self.global_live = {}
        self.calibration_start = None

    def snapshot(self, t, date, clean=False):
        packs = {self.ids[name]: b.snapshot(t, date) for name, b in self.batteries.items()}
        return dict(version=1, date=date, clean=clean, packs=packs,
                    diagnostics=self.diagnostics(t, date))

    def startup(self, values, t, date):
        for name, b in self.batteries.items():
            sn = self.ids[name]
            if not b.ready and sn in values:
                b.receive("soc_bms", values[sn], t, date, source="http")
                logging.info("%s, reprise HTTP (%s)", name, b.s.quality)

    def disconnect(self, t, date):
        self.global_live.clear()
        self.calibration_start = None
        for b in self.batteries.values():
            b.expire(t, date)
            b.gap(t, date, "disconnect")
            b.live.clear()

    def receive(self, name, key, value, t, date):
        if name != "global":
            b = self.batteries[name]
            ready = b.ready
            b.receive(key, value, t, date, self.calibration_start is not None)
            if not ready and b.ready:
                logging.info("%s, reprise MQTT (%s)", name, b.s.quality)
            return
        if value is None:
            self.global_live.pop(key, None)
        else:
            self.global_live[key] = (t, value)
        if key != "calibration":
            return
        if value == 1:
            if self.calibration_start is None:
                self.calibration_start = date
                for b in self.batteries.values():
                    b.full_since = None
                    b.confirmed = False
            return
        if self.calibration_start is None:
            return
        for name, b in self.batteries.items():
            b.expire(t, date)
            amps = b.fresh("current_A", t)
            if (value == 0 and b.confirmed and b.fresh("soc_bms", t) == 100
                    and t - b.live["soc_bms"][0] <= self.opts.max_hold_seconds
                    and amps is not None and abs(amps) <= self.opts.end_current_A):
                b.reset(date, "calibration", started=self.calibration_start,
                        soc_date=b.s.last["soc_bms"]["date"], current_A=amps,
                        duration_full_s=t-b.full_since)
                logging.info("%s, calibration confirmée", name)
            else:
                b.s.quality = "uncertain"
                b.s.audit(date, "incomplete_calibration", started=self.calibration_start)
                logging.warning("%s, calibration non confirmée", name)
        self.calibration_start = None

    def diagnostics(self, t, date):
        rows = {name: b.diagnostics(t, date) for name, b in self.batteries.items()}
        summary = {k: v for k, (stamp, v) in self.global_live.items()
                   if t - stamp <= (self.opts.soc_fresh_seconds if k == "soc_bms"
                                     else self.opts.max_hold_seconds)}
        summary["present"] = sum(any(b.fresh(k, t) is not None for k in b.live)
                                 for b in self.batteries.values())
        qualities = {r["quality"] for r in rows.values()}
        summary["quality"] = ("uncertain" if "uncertain" in qualities else
                              "uncalibrated" if "uncalibrated" in qualities else "valid")
        if all("soc" in r for r in rows.values()):
            levels = [r["soc"] for r in rows.values()]
            summary["spread"] = max(levels) - min(levels)
            summary["soc"] = (100 * sum(b.s.remaining for b in self.batteries.values())
                              / sum(b.s.capacity for b in self.batteries.values()))
            if "soc_bms" in summary:
                summary["delta_soc"] = summary["soc"] - summary["soc_bms"]
        if all("power_W" in r for r in rows.values()):
            summary["power_W"] = sum(r["power_W"] for r in rows.values())
        return {**rows, "global": summary}
