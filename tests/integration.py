"""Test explicite sur un broker éphémère limité à la boucle locale."""
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager

import paho.mqtt.client as mqtt


@contextmanager
def process(*args):
    child = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        yield child
    finally:
        if child.poll() is None:
            child.terminate()
        out, _ = child.communicate(timeout=10)
        if child.returncode:
            print(out)


def wait_until(test):
    for _ in range(100):
        if test():
            return
        time.sleep(0.05)
    raise AssertionError("Délai dépassé")


def main():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        state = root/"state.json"
        config = root/"config.toml"
        example = Path("config.example.toml").read_text()
        example = example.replace("localhost", "127.0.0.1").replace("1883", str(port))
        example = example.replace('"/var/lib/zenmonitor/state.json"', f'"{state}"').replace("# soc =", "soc =")
        example = example.replace("checkpoint_seconds = 60", "checkpoint_seconds = 0.3")
        for alias in ("appareil", "interne", "extension_a", "extension_b"):
            example = example.replace(f"<{alias}>", alias)
        assert str(state) in example
        config.write_text(example)
        command = [sys.executable, "-m", "zenmonitor", "-c", str(config)]
        with process("mosquitto", "-p", str(port)) as broker:
            time.sleep(0.3)
            assert broker.poll() is None
            client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
            client.connect("127.0.0.1", port)
            client.loop_start()
            try:
                def publish(key, value):
                    assert broker.poll() is None
                    topic = f"Zendure/sensor/interne/interne_{key}"
                    client.publish(topic, value, qos=1).wait_for_publish(2)

                with process(*command, "observe", "--seconds", "2") as obs:
                    time.sleep(0.7)
                    publish("batcur", "-3.4")
                    out, _ = obs.communicate(timeout=5)
                    assert '"payload": "-3.4"' in out and not state.exists(), out
                for run in range(2):
                    with process(*command, "run") as daemon:
                        wait_until(lambda: state.exists() and not json.loads(state.read_text())["clean"])
                        time.sleep(0.4)
                        publish("socLevel", "55")
                        if run == 0:
                            publish("batcur", "-3.4")
                            time.sleep(0.25)
                            publish("batcur", "0")
                        time.sleep(0.5)
                        assert daemon.poll() is None
                    doc = json.loads(state.read_text())
                    assert doc["clean"]
                    pack = doc["packs"]["interne"]
                    assert pack["efc"] > 0 and pack["remaining"] < 27.5
                    if run:
                        assert pack["efc"] == previous["efc"]
                        assert pack["remaining"] == previous["remaining"]
                    previous = pack
            finally:
                client.disconnect()
                client.loop_stop()
    print("OK : observation, mesure, checkpoint, SIGTERM et reprise sur Mosquitto local")


if __name__ == "__main__":
    main()
