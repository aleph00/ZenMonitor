"""Construit l'exécutable sans embarquer la configuration ni les dépendances."""
import shutil
import tempfile
import zipapp
from pathlib import Path


def build(root, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as work:
        package = Path(work) / "zenmonitor"
        package.mkdir()
        for source in (root / "zenmonitor").glob("*.py"):
            shutil.copyfile(source, package / source.name)
        zipapp.create_archive(work, target, interpreter="/usr/bin/python3 -I",
                              main="zenmonitor.__main__:cli")


if __name__ == "__main__":
    root = Path(__file__).resolve().parent
    build(root, root / "dist" / "zenmonitor")
