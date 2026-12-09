"""Версия программы. Меняй VERSION перед сборкой, время сборки build.spec пишет сам."""
from pathlib import Path

VERSION = "2.0.0"
BUILD_INFO = "build_info.txt"


def build_label() -> str:
    stamp = Path(__file__).resolve().parent / BUILD_INFO
    try:
        built = stamp.read_text(encoding="utf-8").strip()
    except OSError:
        built = "запуск из исходников"
    return f"Версия {VERSION} · сборка {built}"
