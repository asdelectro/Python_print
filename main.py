import argparse
from pathlib import Path
import shutil
import sys

import requests
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

INVENTREE_URL = "https://192.168.88.132"
INVENTREE_TOKEN = "inv-3d1c37e2156c24a5af7e384099de32dfd12e522d-20251015"
INVENTREE_HEADERS = {
    "Authorization": f"Token {INVENTREE_TOKEN}",
    "Content-Type": "application/json",
}



def resource(name):
    bundled = Path(__file__).resolve().parent / name
    if getattr(sys, "frozen", False):
        external = Path(sys.executable).parent / name
        return external if external.is_file() else bundled
    return bundled


def config_path():
    """conf.toml, который можно править: у exe — рядом с ним, а не во временной распаковке."""
    path = resource("conf.toml")
    if getattr(sys, "frozen", False):
        external = Path(sys.executable).parent / "conf.toml"
        if not external.is_file():
            try:
                shutil.copyfile(path, external)
            except OSError:
                return path
        return external
    return path


def make_printer():
    from print_labels import LabelPrinter
    return LabelPrinter(config_path())


def inventree_delete_if_exists(serial: str) -> bool:
    try:
        response = requests.get(
            f"{INVENTREE_URL}/api/stock/",
            params={"serial": serial, "limit": 1},
            headers=INVENTREE_HEADERS,
            timeout=10,
        )
        response.raise_for_status()
        data = response.json()

        if not data.get("results"):
            print(f"ℹ️  InvenTree: {serial} не найден")
            return True  # всё ок, просто нечего удалять

        pk = data["results"][0]["pk"]
        print(f"🔍 InvenTree: найден ID={pk}, удаляем...")
        requests.delete(
            f"{INVENTREE_URL}/api/stock/{pk}/",
            headers=INVENTREE_HEADERS,
            timeout=10,
            verify=False,
        ).raise_for_status()
        print(f"🗑️  InvenTree: {serial} удалён")
        return True

    except Exception as e:
        print(f"⚠️  InvenTree ошибка: {e}")
        return True  # не блокируем печать даже при ошибке


def cli_print_serial(serial: str):
    print(f"🖨️ CLI-печать серийника: {serial}")
    printer = make_printer()
    inventree_delete_if_exists(
        serial
    )  # Для возвратов с таможни.Если такой серийник есть удалим.
    success = printer.create_and_print_label(
        serial_number=serial,
        template_pdf=str(resource("template51x25.pdf")),
        add_datamatrix=True,
        print_after_create=True,
    )

    if success:
        print("⏳ Ожидание завершения отправки в печать...")

        print("✅ Этикетка отправлена в принтер")
        return 0
    else:
        print("❌ Ошибка печати этикетки")
        return 1


def run(argv=None):
    parser = argparse.ArgumentParser(description="Label Printer")
    parser.add_argument("-s", "--serial", help="Серийный номер для печати (CLI режим)")
    args = parser.parse_args(argv)
    if args.serial:
        return cli_print_serial(args.serial)
    from ui_qt import run_window
    return run_window(make_printer, resource("template51x25.pdf"), conf_path=config_path())


if __name__ == "__main__":
    sys.exit(run())
