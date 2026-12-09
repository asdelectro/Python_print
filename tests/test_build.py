"""Сборка: всё, от чего зависит RCDevices.dll, лежит в проекте и попадает в exe."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Системные библиотеки Windows и sqlite3.dll, которую PyInstaller кладёт вместе с модулем sqlite3.
PROVIDED = {"advapi32.dll", "gdi32.dll", "kernel32.dll", "oleaut32.dll", "setupapi.dll",
            "shell32.dll", "user32.dll", "wininet.dll", "sqlite3.dll", "rcdevices.dll"}


class BuildTests(unittest.TestCase):
    def test_device_dll_dependencies_are_bundled(self):
        text = (ROOT / "RCDevices.dll").read_bytes().decode("ascii", "ignore")
        names = {name.lower() for name in re.findall(r"[A-Za-z0-9_\-]+\.dll", text, re.IGNORECASE)}
        spec = (ROOT / "build.spec").read_text(encoding="utf-8").lower()
        for name in sorted(names - PROVIDED):
            with self.subTest(dll=name):
                self.assertTrue((ROOT / name).is_file() or any(p.name.lower() == name for p in ROOT.glob("*.dll")))
                self.assertIn(f"('{name}'", spec)
