"""Un seul consommateur modifie le modèle. Les callbacks déposent les événements."""
import http.client
import json
import logging
import queue
import signal
import threading
import time

from .config import check, number
from .domoticz import Publisher
from .monitor import Fleet
from .telemetry import Decoder, startup_soc


def replay(cfg, lines):
    decoder = Decoder(cfg)
    fleet = Fleet(cfg, None, 0)
    t = 0
    for i, line in enumerate(lines, 1):
        row = json.loads(line)
        check(number(row["t"]) and row["t"] >= t, f"Temps invalide à la ligne {i}")
        t = row["t"]
        if row.get("event") == "disconnect":
            fleet.disconnect(t, t)
            continue
        check(row["name"] in {*cfg.packs, "global"}, f"Alias inconnu à la ligne {i}")
        topic = decoder.replay_topic(row["name"], row["field"])
        decoded = decoder.decode(topic, row["payload"], row.get("retain", False))
        if decoded:
            fleet.receive(*decoded, t, t)
    return fleet.diagnostics(t, t)


def read_startup(fleet, opts):
    if not opts.solarflow_host:
        logging.info("Lecture HTTP désactivée, attente des SoC MQTT")
        return
    try:
        values = startup_soc(opts.solarflow_host, opts.http_timeout)
    except (OSError, ValueError, TypeError, KeyError, http.client.HTTPException):
        logging.warning("Lecture HTTP indisponible, attente des SoC MQTT")
        return
    fleet.startup(values, time.monotonic(), time.time())
    waiting = [name for name, pack in fleet.batteries.items() if not pack.ready]
    if waiting:
        logging.warning("En attente du SoC MQTT pour %s", ", ".join(waiting))


def client_for(cfg, events):
    import paho.mqtt.client as mqtt

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, protocol=mqtt.MQTTv311)
    if "username" in cfg.mqtt:
        client.username_pw_set(cfg.mqtt["username"], cfg.mqtt.get("password"))

    def connected(client, userdata, flags, code, properties):
        if code.is_failure:
            logging.warning("Connexion MQTT refusée")
            return
        client.subscribe("Zendure/#", qos=0)

    def subscribed(client, userdata, mid, codes, properties):
        events.put((time.monotonic(), time.time(), "refused" if any(
            c.is_failure for c in codes) else "online", None))

    def disconnected(client, userdata, flags, code, properties):
        events.put((time.monotonic(), time.time(), "disconnect", None))

    def message(client, userdata, msg):
        events.put((time.monotonic(), time.time(), "message", msg))

    client.on_connect = connected
    client.on_subscribe = subscribed
    client.on_disconnect = disconnected
    client.on_message = message
    client.reconnect_delay_set(min_delay=2, max_delay=60)
    client.connect_async(cfg.mqtt["host"], cfg.mqtt.get("port", 1883), 60)
    return client


def run(cfg, store=None, duration=None):
    decoder = Decoder(cfg)
    events = queue.Queue()
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    origin = time.monotonic()
    if store:
        publisher = Publisher(cfg)
        if cfg.domoticz["debug"]:
            mode = "publication réelle activée" if cfg.domoticz["enabled"] else "simulation sans publication"
            logging.info("Domoticz en mode debug, %s", mode)
        if not cfg.monitor.solarflow_host and "soc" not in cfg.fields:
            logging.warning("Aucune source de SoC individuel configurée, intégration en attente")
        fleet = Fleet(cfg, store.load(), time.time())
        read_startup(fleet, cfg.monitor)
        store.save(fleet.snapshot(time.monotonic(), time.time()))
    client = client_for(cfg, events)
    client.loop_start()
    online = False
    next_save = time.monotonic() + cfg.monitor.checkpoint_seconds
    next_publish = 0
    try:
        while not stop.is_set() and (duration is None or time.monotonic() - origin < duration):
            try:
                t, date, kind, msg = events.get(timeout=0.25)
            except queue.Empty:
                t, date, kind = time.monotonic(), time.time(), "tick"
            if kind == "refused":
                raise ValueError("Souscription MQTT refusée")
            if kind == "online":
                online = True
                logging.info("Abonné à Zendure/#")
            elif kind == "disconnect":
                online = False
                logging.warning("Déconnexion MQTT")
                if store:
                    fleet.disconnect(t, date)
                    publisher.last.clear()
                    next_save = t
                else:
                    print(json.dumps(dict(t=t-origin, event=kind)), flush=True)
            elif kind == "message":
                if store:
                    decoded = decoder.decode(msg.topic, msg.payload, msg.retain)
                    if decoded:
                        fleet.receive(*decoded, t, date)
                else:
                    row = decoder.observe(msg.topic, msg.payload, msg.retain)
                    if row:
                        print(json.dumps(dict(t=t-origin, **row)), flush=True)
            if store and t >= next_save:
                store.save(fleet.snapshot(t, date))
                next_save = t + cfg.monitor.checkpoint_seconds
            if store and online and t >= next_publish and events.empty():
                publisher.send(fleet.diagnostics(t, date), t, client)
                next_publish = t + 1
    finally:
        client.disconnect()
        client.loop_stop()
    if store:
        store.save(fleet.snapshot(time.monotonic(), time.time(), clean=True))
        logging.info("État sauvegardé, arrêt propre")
