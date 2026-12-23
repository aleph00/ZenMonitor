import argparse
import json
import logging
from pathlib import Path
import sys
import time

from . import __version__
from .config import check, load
from .domoticz import Publisher
from .monitor import Fleet
from .runtime import replay, run
from .storage import Storage, locked
from .telemetry import Decoder


def main():
    parser = argparse.ArgumentParser(prog="zenmonitor", description="Diagnostic passif Zendure")
    parser.add_argument("--version", action="version", version=f"ZenMonitor {__version__}")
    parser.add_argument("-c", "--config", default="config.toml")
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("check", help="valider la configuration hors ligne")
    commands.add_parser("run", help="démarrer le démon")
    commands.add_parser("status", help="afficher le dernier instantané hors ligne")
    obs = commands.add_parser("observe", help="lecture MQTT seule, JSONL sur stdout")
    obs.add_argument("--seconds", type=int)
    commands.add_parser("replay", help="relire hors ligne").add_argument("file")
    manual = commands.add_parser("full", help="recalage local à 100 %% à l'arrêt")
    manual.add_argument("alias")
    manual.add_argument("--reason", required=True)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    cfg = load(args.config)
    if cfg.domoticz["debug"]:
        logging.getLogger("zenmonitor.domoticz").setLevel(logging.DEBUG)
    if args.action == "replay":
        with open(args.file) as stream:
            print(json.dumps(replay(cfg, stream), indent=2))
        return
    if args.action == "check":
        Decoder(cfg)
        Publisher(cfg)
        print("Configuration valide")
        return
    path = Path(cfg.monitor.state_file)
    if args.action == "status":
        saved = Storage(path).load()
        check(saved is not None, "Aucun instantané enregistré")
        print(json.dumps({key: saved[key] for key in ("date", "clean", "diagnostics")}, indent=2))
        return
    check(all("<" not in sn and ">" not in sn for sn in
              [cfg.mqtt["device"], *(p.sn for p in cfg.packs.values())]),
          "Renseigner les identifiants locaux")
    if args.action == "observe":
        run(cfg, duration=args.seconds)
        return
    with locked(path):
        store = Storage(path)
        if args.action == "run":
            run(cfg, store)
        else:
            saved = store.load()
            check(saved and args.alias in cfg.packs and args.reason.strip(),
                  "Recalage impossible sans état, alias et motif")
            date = time.time()
            fleet = Fleet(cfg, saved, date)
            pack = fleet.batteries[args.alias]
            check(pack.s.remaining is not None, "Pack non initialisé")
            pack.reset(date, "manual", comment=args.reason)
            saved["packs"][cfg.packs[args.alias].sn] = pack.snapshot(0, date)
            saved["diagnostics"] = fleet.diagnostics(0, date)
            store.save(saved)
            logging.info("Recalage local consigné pour %s", args.alias)


def cli():
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError, ImportError) as error:
        logging.error("%s", str(error) if type(error) is ValueError else type(error).__name__)
        sys.exit(1)


if __name__ == "__main__":
    cli()
