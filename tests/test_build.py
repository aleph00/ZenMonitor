"""Contrôles de l'exécutable destiné au serveur, sans accès réseau."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from zipfile import ZipFile

from build import build, release
from zenmonitor import __version__


class ServerBuild(unittest.TestCase):
    def test_release_excludes_private_files(self):
        source = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            expected = {"config.example.toml", "systemd/zenmonitor.service", "README.md",
                        "INSTALL.md", "UTILISATION.md", "PARAMETRES.md", "OBSERVATION_MQTT.md",
                        "CHANGELOG.md"}
            for name in expected:
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source / name, root / name)
            shutil.copytree(source / "zenmonitor", root / "zenmonitor", ignore=shutil.ignore_patterns("__pycache__"))
            for name in ("config.toml", "state.json", "capture.jsonl", "zenmonitor/private.py"):
                (root / name).write_text("privé")
            archive, checksum = release(root)
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            self.assertEqual(checksum.read_text(), f"{digest}  {archive.name}\n")
            with tarfile.open(archive) as bundle:
                self.assertEqual(set(bundle.getnames()), expected | {"dist/zenmonitor"})
                self.assertEqual(bundle.getmember("dist/zenmonitor").mode, 0o755)
                with ZipFile(bundle.extractfile("dist/zenmonitor")) as exe:
                    self.assertNotIn("zenmonitor/private.py", exe.namelist())
            version = subprocess.check_output([root / "dist/zenmonitor", "--version"],
                                              cwd=root, text=True)
            self.assertEqual(version.strip(), f"ZenMonitor {__version__}")

    def test_check_locates_toml_errors_without_private_data(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as work:
            exe = Path(work) / "zenmonitor"
            build(root, exe)
            path = Path(work) / "config.toml"
            for source, location, reason in (
                ('[domoticz.idx]\r\n"interne.soc_bms" = \r\n', "2, colonne 21", "valeur absente"),
                ('[mqtt]\npassword = "privé', "2, colonne 18", "chaîne non terminée"),
                ('["privé"]\n["privé"]\n', "2, colonne", "section déclarée"),
            ):
                with self.subTest(location=location):
                    path.write_text(source)
                    result = subprocess.run([exe, "-c", path, "check"],
                                            capture_output=True, text=True)
                    self.assertEqual(result.returncode, 1)
                    self.assertIn(f"{path} — TOML ligne {location}", result.stderr)
                    self.assertIn(reason, result.stderr)
                    self.assertNotIn("privé", result.stderr + result.stdout)
                    self.assertNotIn("Traceback", result.stderr)

    def test_isolated_archive(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as work:
            exe = Path(work) / "opt/zenmonitor/bin/zenmonitor"
            build(root, exe)
            with exe.open("rb") as stream:
                self.assertEqual(stream.readline(), b"#!/usr/bin/python3 -I\n")
            with ZipFile(exe) as archive:
                files = {f.filename for f in archive.infolist() if not f.is_dir()}
                expected = {str(f.relative_to(root)) for f in (root / "zenmonitor").glob("*.py")}
                self.assertEqual(files, expected | {"__main__.py"})
            result = subprocess.run([exe, "-c", root / "config.example.toml", "check"],
                                    cwd=work, capture_output=True, text=True, check=True)
            self.assertIn("Configuration valide", result.stdout)
            self.assertIn("ExecStart=/opt/zenmonitor/bin/zenmonitor -c /etc/zenmonitor/config.toml run",
                          (root / "systemd/zenmonitor.service").read_text())
