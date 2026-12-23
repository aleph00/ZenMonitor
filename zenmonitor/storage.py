"""Instantanés locaux atomiques et verrou exclusif du démon."""
import fcntl
import json
import logging
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path

from .config import check, number


@contextmanager
def locked(path):
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def atomic(path, content):
    with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as out:
        tmp = Path(out.name)
        try:
            out.write(content)
            out.flush()
            os.fsync(out.fileno())
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
    directory = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


class Storage:
    def __init__(self, path):
        self.path = Path(path)
        self.backup = self.path.with_suffix(".json.bak")
        self.previous = None

    def load(self):
        for path in (self.path, self.backup):
            if not path.exists():
                continue
            content = path.read_bytes()
            try:
                doc = json.loads(content)
                check(doc["version"] == 1, "Version d'état inconnue")
                check(number(doc["date"]) and type(doc["clean"]) is bool
                      and isinstance(doc["diagnostics"], dict) and len(doc["packs"]) == 3,
                      "État incomplet")
                for p in doc["packs"].values():
                    check(isinstance(p["last"], dict) and number(p["capacity"])
                          and p["capacity"] > 0 and (p["remaining"] is None or number(p["remaining"]))
                          and all(number(p[k]) and p[k] >= 0 for k in
                                  ("efc", "charged", "discharged", "wh_in", "wh_out")),
                          "État de pack invalide")
                    check(all(number(p.get(k, 0)) and p.get(k, 0) >= 0 for k in
                              ("integrated_s", "charging_s", "discharging_s", "gap_s"))
                          and type(p.get("gap_count", 0)) is int and p.get("gap_count", 0) >= 0
                          and (p.get("soc_date") is None or number(p["soc_date"])),
                          "Durées ou date de SoC invalides")
                    for key in ("open_gap", "last_gap"):
                        gap = p.get(key, {})
                        check(isinstance(gap, dict) and (not gap or (
                            gap["cause"] in ("timeout", "disconnect", "invalid")
                            and number(gap["started"]) and number(gap["current_A"])
                            and number(gap["elapsed_s"]) and gap["elapsed_s"] >= 0
                            and (key == "open_gap" or number(gap["ended"])))),
                            "Interruption invalide")
            except (ValueError, KeyError, TypeError, AttributeError) as error:
                if path == self.backup or not self.backup.exists():
                    raise ValueError("État illisible, reprise manuelle requise") from error
                logging.warning("État illisible, lecture de la sauvegarde précédente")
                continue
            if path == self.backup:
                doc["clean"] = False
            self.previous = content
            return doc
        return None

    def save(self, doc):
        content = json.dumps(doc, allow_nan=False, ensure_ascii=False, indent=2).encode()
        if self.previous is not None:
            atomic(self.backup, self.previous)
        atomic(self.path, content)
        self.previous = content
