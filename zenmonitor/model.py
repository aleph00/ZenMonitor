"""Comptage par SN. Les temps t sont monotones, les dates persistées sont Unix."""
from copy import deepcopy
from dataclasses import asdict, dataclass, field
import logging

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
    soc_date: float | None = None
    integrated_s: float = 0
    charging_s: float = 0
    discharging_s: float = 0
    gap_count: int = 0
    gap_s: float = 0
    open_gap: dict = field(default_factory=dict)
    last_gap: dict = field(default_factory=dict)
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
    def __init__(self, pack, opts, saved, date, interrupted=False, name="pack"):
        self.opts = opts
        self.name = name
        self.gap_tick = None
        if saved:
            data = deepcopy(saved)
            data.pop("soc_est_percent", None)  # toujours recalculé depuis les Ah
            self.s = State(**data)
        else:
            self.s = State(pack.effective_capacity_Ah)
        s = self.s
        for key in ("capacity", "charged", "discharged", "wh_in", "wh_out", "efc",
                    "integrated_s", "charging_s", "discharging_s", "gap_s", "gap_count"):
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
            self.invalidate()

    def invalidate(self):
        self.s.quality = "uncertain"
        self.s.cycle_gap = self.s.energy_gap = True
        self.cursor = self.full_since = None
        self.confirmed = False
        self.live.pop("current_A", None)

    def gap(self, t, date, cause):
        s = self.s
        # L'intervalle écarté commence au dernier courant, avant la détection.
        if self.cursor is not None and not s.open_gap:
            stamp, amps = self.live["current_A"]
            s.gap_count += 1
            s.gap_s += t - stamp
            s.open_gap = dict(started=s.last["current_A"]["date"], cause=cause,
                              current_A=amps, elapsed_s=t - stamp)
            self.gap_tick = t
            s.audit(date, "gap_start", **s.open_gap)
            logging.info("%s, début interruption (%s), dernier courant %g A à %.3f",
                         self.name, cause, amps, s.open_gap["started"])
        self.invalidate()

    def end_gap(self, date):
        s = self.s
        duration = s.open_gap["elapsed_s"]
        s.last_gap = dict(**s.open_gap, ended=date)
        s.audit(date, "gap_end", **s.last_gap)
        logging.info("%s, fin interruption (%s), %.3f s écartées",
                     self.name, s.open_gap["cause"], duration)
        s.open_gap = {}
        self.gap_tick = None

    def fresh(self, key, t):
        if key not in self.live:
            return None
        stamp, value = self.live[key]
        limit = self.opts.soc_fresh_seconds if key == "soc_bms" else self.opts.max_hold_seconds
        return value if 0 <= t - stamp <= limit else None

    def expire(self, t, date):
        if self.s.open_gap:
            # Après reprise, conserver le temps observé sans compter l'arrêt.
            if self.gap_tick is not None:
                elapsed = t - self.gap_tick
                self.s.open_gap["elapsed_s"] += elapsed
                self.s.gap_s += elapsed
            self.gap_tick = t
        if "current_A" in self.live and self.fresh("current_A", t) is None:
            self.gap(t, date, "timeout")

    def snapshot(self, t, date):
        self.expire(t, date)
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
            s.soc_date = date
            s.quality = "uncalibrated"
        elif not self.previous.get("fresh") or not 0 <= date - self.previous["date"] <= self.opts.soc_fresh_seconds:
            s.quality = "uncertain"
        self.ready = True

    def reset(self, date, reason, **proof):
        s = self.s
        s.last_reset = s.audit(date, reason, old=s.soc, new=100, **proof)
        s.remaining = s.capacity
        s.soc_date = date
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

    def current(self, t, date):
        s = self.s
        if s.open_gap:
            self.end_gap(date)
        if self.cursor is not None:
            # Maintien de la valeur précédente entre deux courants frais.
            start, amps = self.live["current_A"]
            seconds = t - start
            s.integrated_s += seconds
            if amps > 0:
                s.charging_s += seconds
            elif amps < 0:
                s.discharging_s += seconds
            s.soc_date = date
            ah = amps * seconds / 3600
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
        self.expire(t, date)
        if value is None:
            if key == "current_A":
                self.gap(t, date, "invalid")
            elif key == "soc_bms":
                self.full_since = None
                self.confirmed = False
            elif key == "voltage_V":
                self.pending_gap = True
            self.live.pop(key, None)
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
            self.current(t, date)
        elif key == "voltage_V":
            self.stage_energy(t)
        self.live[key] = (t, value)
        self.s.last[key] = dict(value=value, date=date, source=source)

    def diagnostics(self, t, date):
        self.expire(t, date)
        s = self.s
        row = {key: self.fresh(key, t) for key in self.live}
        amps = row.get("current_A")
        volts = row.get("voltage_V")
        bms = row.get("soc_bms")
        active = self.ready and amps is not None and not s.open_gap
        row["quality"] = s.quality if active else "uncertain"
        row["soc_bms_quality"] = ("fresh" if bms is not None else
                                  "stale" if "soc_bms" in s.last else "missing")
        row.update(integrated_s=s.integrated_s, charging_s=s.charging_s,
                   discharging_s=s.discharging_s, gap_count=s.gap_count,
                   gap_s=s.gap_s, gap_active=bool(s.open_gap))
        if s.open_gap or s.last_gap:
            row["last_gap"] = dict(s.open_gap or s.last_gap)
        # Valeurs historiques distinctes des clés temps réel publiables.
        if s.remaining is not None:
            row["last_soc"] = s.soc
            if s.soc_date is not None:
                row["last_soc_date"] = s.soc_date
                row["soc_age_s"] = max(0, date - s.soc_date)
        if "soc_bms" in s.last:
            sample = s.last["soc_bms"]
            row.update(last_soc_bms=sample["value"], last_soc_bms_date=sample["date"],
                       soc_bms_age_s=max(0, date - sample["date"]),
                       soc_bms_source=sample.get("source"))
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
            row["last_current_A"] = s.last["current_A"]["value"]
            row["last_current_date"] = s.last["current_A"]["date"]
            row["current_age_s"] = max(0, date - s.last["current_A"]["date"])
        if "temperature_C" in s.last:
            sample = s.last["temperature_C"]
            row.update(last_temperature_C=sample["value"], last_temperature_date=sample["date"],
                       temperature_age_s=max(0, date - sample["date"]))
        if active:
            row["soc"] = s.soc
            if bms is not None:
                row["delta_soc"] = s.soc - bms
        if amps is not None and volts is not None:
            row["power_W"] = amps * volts
        if row.get("min_V") is not None and row.get("max_V") is not None and row["max_V"] >= row["min_V"]:
            row["delta_mV"] = 1000 * (row["max_V"] - row["min_V"])
        return {k: v for k, v in row.items() if v is not None}
