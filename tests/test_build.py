"""Contrôles de l'exécutable destiné au serveur, sans accès réseau."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from zipfile import ZipFile

from build import build


class ServerBuild(unittest.TestCase):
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
