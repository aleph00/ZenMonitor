"""Paramètres locaux. Aucune découverte ni création automatique de packs."""
import math
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Pack:
    sn: str
    nominal_capacity_Ah: float
    effective_capacity_Ah: float
    initial_cycles_efc: float = 0
    initial_charged_Ah: float = 0
    initial_discharged_Ah: float = 0


@dataclass(frozen=True)
class Monitor:
    solarflow_host: str = ""
    http_timeout: float = 4
    state_file: str = "/var/lib/zenmonitor/state.json"
    checkpoint_seconds: float = 60
    max_hold_seconds: float = 60
    soc_fresh_seconds: float = 900
    efficiency: float = 1
    confirmation_seconds: float = 30
    end_current_A: float = 2


@dataclass
class Config:
    mqtt: dict
    monitor: Monitor
    fields: dict
    packs: dict[str, Pack]
    domoticz: dict


def number(value):
    return type(value) in (float, int) and math.isfinite(value)


def check(condition, message):
    if not condition:
        raise ValueError(message)


def toml_error(error, source):
    # Certains messages de tomllib contiennent des clés privées. Ne reprendre
    # que la position et un motif connu, y compris sous Python 3.11 à 3.13.
    message = str(error)
    position = re.search(r"\(at line (\d+), column (\d+)\)$", message)
    if position:
        line, column = position.groups()
    else:
        line = source.count("\n") + 1
        column = len(source.rpartition("\n")[2]) + 1
    reasons = {
        "Invalid value": "valeur absente ou invalide après =",
        "Cannot overwrite": "clé déjà définie ou en conflit",
        "Cannot declare": "section déclarée plusieurs fois",
        "Expected '='": "signe = attendu après la clé",
        "Expected ']'": "crochet fermant manquant",
        "Unterminated string": "chaîne non terminée",
        "Illegal character": "caractère interdit ou guillemet manquant",
        "Expected newline": "texte inattendu après la valeur",
        "Invalid initial character": "nom de clé invalide",
        "Unescaped": "séquence d'échappement invalide",
    }
    reason = next((hint for prefix, hint in reasons.items() if message.startswith(prefix)),
                  "syntaxe invalide")
    return f"TOML ligne {line}, colonne {column} — {reason}"


def load(path):
    source = Path(path).read_bytes().decode("utf-8").replace("\r\n", "\n")
    try:
        raw = tomllib.loads(source)
    except tomllib.TOMLDecodeError as error:
        raise ValueError(f"{path} — {toml_error(error, source)}") from None
    mqtt, fields = raw["mqtt"], raw.get("fields", {})
    opts = Monitor(**raw.get("monitor", {}))
    packs = {name: Pack(**p) for name, p in raw["packs"].items()}
    dom = {"enabled": False, "debug": False, "idx": {}, "reminder_seconds": 300,
           "min_interval_seconds": 10, **raw.get("domoticz", {})}
    check(mqtt["host"] and type(mqtt.get("port", 1883)) is int
          and 0 < mqtt.get("port", 1883) <= 65535, "Broker invalide")
    check(len(packs) == 3, "Trois packs requis")
    ids = [mqtt["device"], *(p.sn for p in packs.values())]
    check(len(set(ids)) == 4 and all(re.fullmatch(r"[a-zA-Z0-9_<>.-]+", s) for s in ids),
          "Identifiants invalides ou dupliqués")
    for name, pack in packs.items():
        check(re.fullmatch(r"[a-zA-Z0-9_-]+", name) and name != "global", "Alias invalide")
        for key, value in vars(pack).items():
            if key != "sn":
                check(number(value) and (value >= 0 if key.startswith("initial") else value > 0),
                      f"Paramètre invalide pour {name} ({key})")
    for key, value in vars(opts).items():
        if key not in ("solarflow_host", "state_file"):
            check(number(value) and value > 0, f"Paramètre invalide ({key})")
    check(opts.efficiency <= 1, "Rendement supérieur à 1")
    check(isinstance(opts.state_file, str) and opts.state_file.endswith(".json"),
          "L'état doit être un fichier .json")
    check(isinstance(opts.solarflow_host, str) and
          not re.search(r"[/@?#\s]", opts.solarflow_host), "Hôte HTTP invalide")
    check(set(fields) <= {"soc", "voltage", "voltage_scale", "state", "temperature",
                          "temperature_offset", "calibration"}, "Champ MQTT inconnu")
    for key, setting in (("voltage", "voltage_scale"), ("temperature", "temperature_offset")):
        check((key in fields) == (setting in fields) and number(fields.get(setting, 0)),
              f"Configurer {key} et {setting} ensemble")
    check(fields.get("voltage_scale", 1) > 0, "Échelle invalide")
    for key in ("reminder_seconds", "min_interval_seconds"):
        check(number(dom[key]) and dom[key] > 0, "Cadence Domoticz invalide")
    for key in ("enabled", "debug"):
        check(type(dom[key]) is bool, f"domoticz.{key} doit être true ou false")
    idx = list(dom["idx"].values())
    check(len(set(idx)) == len(idx)
          and all(type(i) is int and i > 0 for i in idx), "IDX invalides ou dupliqués")
    return Config(mqtt, opts, fields, packs, dom)
