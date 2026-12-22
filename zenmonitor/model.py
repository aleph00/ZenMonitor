"""Comptage par SN. Les temps t sont monotones, les dates persistées sont Unix."""
from copy import deepcopy
from dataclasses import asdict, dataclass, field

from .config import check, number


@dataclass
class State:
    capacity: float
    remaining: float | None = None
    quality: str = "uncalibrated"
    charged: float = 0
    discharged: float = 0
    wh_in: float = 0
    wh_out: float = 0
    efc: float = 0
    charge_seen: bool = False
    initial_cycles: float = 0
    initial_in: float = 0
    initial_out: float = 0
    energy_seen: bool = False
    energy_gap: bool = False
    cycle_gap: bool = False
    last: dict = field(default_factory=dict)
    last_reset: dict = field(default_factory=dict)
    changes: list = field(default_factory=list)

    @property
    def soc(self):
        return None if self.remaining is None else 100 * self.remaining / self.capacity

    def audit(self, date, reason, **details):
        event = dict(date=date, reason=reason, **details)
        self.changes = self.changes[-49:] + [event]
        return event


class Battery:
    def __init__(self, pack, opts, saved, date, interrupted=False):
        self.opts = opts
        if saved:
            data = deepcopy(saved)
            data.pop("soc_est_percent", None)  # toujours recalculé depuis les Ah
            self.s = State(**data)
        else:
            self.s = State(pack.effective_capacity_Ah)
        s = self.s
        for key in ("capacity", "charged", "discharged", "wh_in", "wh_out", "efc"):
            check(number(getattr(s, key)) and getattr(s, key) >= 0, "Compteur invalide")
        check(s.capacity > 0 and (s.remaining is None or number(s.remaining)), "Charge invalide")
        if s.capacity != pack.effective_capacity_Ah:
            s.audit(date, "capacity", old=s.capacity, new=pack.effective_capacity_Ah)
            s.capacity = pack.effective_capacity_Ah
            s.quality = "uncertain"
        # Les bases historiques sont remplacées, jamais ajoutées aux compteurs acquis.
        bases = (pack.initial_cycles_efc, pack.initial_charged_Ah, pack.initial_discharged_Ah)
        old = (s.initial_cycles, s.initial_in, s.initial_out)
        if saved and old != bases:
            s.audit(date, "history", old=old, new=bases)
        s.initial_cycles, s.initial_in, s.initial_out = bases
        self.ready = False
        self.live = {}
        self.previous = s.last.get("soc_bms")
        self.pending_wh = 0
        self.cursor = None
        self.pending_gap = False
        self.full_since = None
        self.confirmed = False
        if interrupted and saved:
            self.gap()

    def gap(self):
        self.s.quality = "uncertain"
        self.s.cycle_gap = self.s.energy_gap = True
        self.cursor = self.full_since = None
        self.confirmed = False
        self.live.pop("current_A", None)

    def fresh(self, key, t):
        if key not in self.live:
            return None
        stamp, value = self.live[key]
        limit = self.opts.soc_fresh_seconds if key == "soc_bms" else self.opts.max_hold_seconds
        return value if 0 <= t - stamp <= limit else None

    def expire(self, t):
        if "current_A" in self.live and self.fresh("current_A", t) is None:
            self.gap()

    def snapshot(self, t):
        self.expire(t)
        data = asdict(self.s)
        data["soc_est_percent"] = self.s.soc
        for key, sample in data["last"].items():
            sample["fresh"] = self.fresh(key, t) is not None
        return data

    def resume(self, soc, date, source):
        s = self.s
        if s.remaining is None or self.previous is None or self.previous["value"] != soc:
            s.audit(date, "initial" if s.remaining is None else "resume",
                    source=source, old=s.soc, new=soc)
            if s.remaining is not None:
                s.cycle_gap = s.energy_gap = True
            s.remaining = s.capacity * soc / 100
            s.quality = "uncalibrated"
        elif not self.previous.get("fresh") or not 0 <= date - self.previous["date"] <= self.opts.soc_fresh_seconds:
            s.quality = "uncertain"
        self.ready = True

    def reset(self, date, reason, **proof):
        s = self.s
        s.last_reset = s.audit(date, reason, old=s.soc, new=100, **proof)
        s.remaining = s.capacity
        s.quality = "valid" if reason == "calibration" else "uncalibrated"
        self.cursor = None  # ne jamais traverser le point de recalage
        self.full_since = None
        self.confirmed = False

    def stage_energy(self, t):
        # Découper au changement de tension, sans valider avant le prochain courant.
        if self.cursor is None or t == self.cursor:
            return
        voltage = self.fresh("voltage_V", t)
        if voltage is None:
            self.pending_gap = True
        else:
            current = self.live["current_A"][1]
            self.pending_wh += voltage * current * (t - self.cursor) / 3600
        self.cursor = t

    def current(self, t):
        s = self.s
        if self.cursor is not None:
            # Maintien de la valeur précédente entre deux courants frais.
            start, amps = self.live["current_A"]
            ah = amps * (t - start) / 3600
            s.charge_seen |= t > start
            s.charged += max(ah, 0)
            s.discharged += max(-ah, 0)
            s.remaining += ah * (self.opts.efficiency if ah > 0 else 1)
            s.efc += abs(ah) / (2 * s.capacity)
            if not 0 <= s.remaining <= s.capacity:
                s.quality = "uncertain"
            self.stage_energy(t)
            if self.pending_gap:
                s.energy_gap = True
            elif t > start:
                s.energy_seen = True
                s.wh_in += max(self.pending_wh, 0)
                s.wh_out += max(-self.pending_wh, 0)
        self.cursor = t
        self.pending_wh = 0
        self.pending_gap = False

    def receive(self, key, value, t, date, calibrating=False, source="mqtt"):
        self.expire(t)
        if value is None:
            self.live.pop(key, None)
            if key == "current_A":
                self.gap()
            elif key == "soc_bms":
                self.full_since = None
                self.confirmed = False
            elif key == "voltage_V":
                self.pending_gap = True
            return
        if key == "soc_bms":
            if not self.ready:
                self.resume(value, date, source)
            if calibrating and source == "mqtt" and value == 100:
                if self.full_since is None or self.fresh("soc_bms", t) != 100:
                    self.full_since = t
                self.confirmed = t - self.full_since >= self.opts.confirmation_seconds
            else:
                self.full_since = None
                self.confirmed = False
        elif key == "current_A" and self.ready:
            self.current(t)
        elif key == "voltage_V":
            self.stage_energy(t)
        self.live[key] = (t, value)
        self.s.last[key] = dict(value=value, date=date, source=source)

    def diagnostics(self, t, date):
        self.expire(t)
        s = self.s
        row = {key: self.fresh(key, t) for key in self.live}
        amps = row.get("current_A")
        volts = row.get("voltage_V")
        bms = row.get("soc_bms")
        active = self.ready and amps is not None
        row["quality"] = s.quality if active else "uncertain"
        if s.charge_seen or s.initial_cycles:
            row["cycles_efc"] = s.initial_cycles + s.efc
            row["initial_efc"] = s.initial_cycles
        if s.charge_seen:
            row["monitoring_efc"] = s.efc
        if s.charge_seen or s.initial_in:
            row["charged_Ah"] = s.initial_in + s.charged
        if s.charge_seen or s.initial_out:
            row["discharged_Ah"] = s.initial_out + s.discharged
            row["discharge_efc"] = row["discharged_Ah"] / s.capacity
        row["cycles_quality"] = "valid" if active and s.charge_seen and not s.cycle_gap else "uncertain"
        row["energy_quality"] = "valid" if active and volts is not None and s.energy_seen and not s.energy_gap else "uncertain"
        if s.energy_seen:
            row.update(charged_Wh=s.wh_in, discharged_Wh=s.wh_out)
        if s.last:
            row["age_s"] = max(0, date - max(x["date"] for x in s.last.values()))
        if "current_A" in s.last:
            row["current_age_s"] = max(0, date - s.last["current_A"]["date"])
        if active:
            row["soc"] = s.soc
            if bms is not None:
                row["delta_soc"] = s.soc - bms
        if amps is not None and volts is not None:
            row["power_W"] = amps * volts
        if row.get("min_V") is not None and row.get("max_V") is not None and row["max_V"] >= row["min_V"]:
            row["delta_mV"] = 1000 * (row["max_V"] - row["min_V"])
        return {k: v for k, v in row.items() if v is not None}
