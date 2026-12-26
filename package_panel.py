"""Reproducible, flat Pterodactyl distribution. Never package local credentials."""
import subprocess
import sys
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parent
FILES = ("main.py", "requirements.txt", "README.md", "CONTRIBUTORS.md", "LICENSE",
         "main/main.py", "tests/test_shop.py")
EXAMPLE = 'BOT_TOKEN=\nADMIN_IDS=\n'


def build():
    target = ROOT / "dist" / "SellBot-Pterodactyl.zip"
    target.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        package = Path(tmp) / target.name
        with ZipFile(package, "w") as archive:
            archive.writestr(ZipInfo("config.example.env"), EXAMPLE, ZIP_DEFLATED)
            for name in FILES:
                archive.writestr(ZipInfo(name), (ROOT / name).read_bytes(), ZIP_DEFLATED)
        with ZipFile(package) as archive:
            archive.extractall(tmp)
        subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-q", "-s", "tests"],
                       cwd=tmp, check=True)
        package.replace(target)


if __name__ == "__main__":
    build()
