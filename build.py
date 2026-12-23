"""Construit l'exécutable et, sur demande, la distribution Mageia."""
import argparse
import hashlib
import shutil
import tarfile
import tempfile
import zipapp
from pathlib import Path

from zenmonitor import __version__


MODULES = ("__init__", "__main__", "config", "domoticz", "model", "monitor",
           "runtime", "storage", "telemetry")
RELEASE_FILES = ("dist/zenmonitor", "config.example.toml", "systemd/zenmonitor.service",
                 "README.md", "INSTALL.md", "UTILISATION.md", "PARAMETRES.md",
                 "OBSERVATION_MQTT.md", "CHANGELOG.md")


def build(root, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as work:
        package = Path(work) / "zenmonitor"
        package.mkdir()
        for module in MODULES:
            source = root / "zenmonitor" / f"{module}.py"
            shutil.copyfile(source, package / source.name)
        zipapp.create_archive(work, target, interpreter="/usr/bin/python3 -I",
                              main="zenmonitor.__main__:cli")


def release(root):
    build(root, root / "dist/zenmonitor")
    archive = root / "dist" / f"zenmonitor-{__version__}-mageia10.tar.gz"
    with tarfile.open(archive, "w:gz") as bundle:
        for name in RELEASE_FILES:
            path = root / name
            info = bundle.gettarinfo(str(path), arcname=name)
            if not info.isfile():
                raise ValueError(f"Fichier de distribution invalide : {name}")
            info.uid = info.gid = 0
            info.uname = info.gname = "root"
            info.mode = 0o755 if name == "dist/zenmonitor" else 0o644
            with path.open("rb") as stream:
                bundle.addfile(info, stream)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    checksum = archive.with_suffix(".gz.sha256")
    checksum.write_text(f"{digest}  {archive.name}\n", encoding="ascii")
    return archive, checksum


if __name__ == "__main__":
    root = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", action="store_true", help="produire aussi l'archive et son SHA-256")
    if parser.parse_args().release:
        for path in release(root):
            print(path.name)
    else:
        build(root, root / "dist" / "zenmonitor")
