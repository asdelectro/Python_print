"""Рабочее место оператора. Команды переходят в поток владельца станции."""
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

import toml
from PySide6.QtCore import (
    QObject, QProcess, QStandardPaths, QThread, QTimer, Qt, QUrl, QUrlQuery, Signal, Slot,
)
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDoubleSpinBox,
    QFileDialog, QFormLayout, QHBoxLayout,
    QLabel, QLineEdit, QMessageBox, QPushButton,
)

from device_serial import MODELS
from hardware import RCDevicesClient
from panel import Journal, Panel
from station import Station


def _toml_literal(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def format_number(value) -> str:
    """Записать число как в conf.toml: целое без дробной части, иначе до двух знаков."""
    number = float(value)
    if number.is_integer():
        return str(int(number))
    return f"{number:.2f}".rstrip("0").rstrip(".")


def write_toml_keys(path, updates: dict):
    """Точечно заменить ключи в conf.toml, не трогая остальной файл и комментарии."""
    text = Path(path).read_text(encoding="utf-8")
    for key, value in updates.items():
        pattern = re.compile(rf"^(?P<indent>[ \t]*){re.escape(key)}(?P<sep>\s*=\s*).*$", re.MULTILINE)
        text, count = pattern.subn(
            lambda m, value=value: f"{m.group('indent')}{key}{m.group('sep')}{value}", text, count=1
        )
        if not count and key == "print_errors":
            text, count = re.subn(r"(?m)^\[printing\].*$", lambda m: f"{m[0]}\n{key} = {value}", text, count=1)
        if not count:
            raise KeyError(key)
    Path(path).write_text(text, encoding="utf-8")


class DeviceWorker(QObject):
    changed = Signal(object)
    failed = Signal(str)
    warned = Signal(str)
    journalChanged = Signal()
    wake = Signal()

    def __init__(self, printer_factory, template, device_factory):
        super().__init__()
        self.printer_factory = printer_factory
        self.template = template
        self.device_factory = device_factory
        self.station = None
        self.printer = None
        self.last_view = None
        self.repeat_serial = None
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.directory = None
        self.wake.connect(self.poll, Qt.ConnectionType.QueuedConnection)

    @Slot()
    def start(self):
        try:
            self.printer = self.printer_factory()
            hardware = self.device_factory()
            self.directory = TemporaryDirectory(prefix="radiacode-label-")
            pdf = str(Path(self.directory.name) / "label.pdf")

            def prepare(serial):
                if not self.printer.create_label(serial, str(self.template), pdf):
                    raise ValueError("проверьте шаблон и настройки")

            def prepare_error(serial, reason):
                self.printer.create_error_label(serial, reason, pdf)

            def send(serial, physical):
                if not physical:
                    return True
                operation = "Перепечатка" if self.repeat_serial == serial else "Печать"
                if self.station.notice_reason:
                    operation = "Ошибка"
                self.repeat_serial = None
                printer = self.printer

                def print_and_record():
                    result = printer.print_label(pdf)
                    if result:
                        try:
                            self.journal.add(serial, operation)
                            self.journalChanged.emit()
                        except Exception as exc:
                            self.warned.emit(f"Не удалось сохранить историю печати: {exc}")
                    return result

                job = self.pool.submit(print_and_record)
                job.add_done_callback(lambda _: self.wake.emit())
                return job

            def last_printed(serial):
                journal = getattr(self, "journal", None)
                if journal is None:
                    return None
                try:
                    return journal.last(serial)
                except Exception as exc:
                    self.warned.emit(f"Не удалось прочитать историю печати: {exc}")
                    return None

            self.station = Station(hardware.read_snapshot, send)
            self.station.prepare = prepare
            self.station.prepare_error = prepare_error
            self.station.print_errors = getattr(self.printer, "print_errors", False) is True
            self.station.on_progress = self.publish
            self.station.last_printed = last_printed
            self.timer = QTimer(self)
            self.timer.setInterval(300)
            self.timer.timeout.connect(self.poll)
            self.timer.start()
            self.publish()
        except Exception as exc:
            self.failed.emit(f"Не удалось запустить станцию: {exc}")

    @Slot()
    def stop(self):
        if hasattr(self, "timer"):
            self.timer.stop()
        self.pool.shutdown(wait=True)
        if self.directory:
            self.directory.cleanup()

    def publish(self):
        s = self.station
        view = (s.state, s.model, s.current, s.printed_serial, s.detail,
                s.checks_enabled, s.physical_print, s.held_serial, s.notice_duplicate)
        if self.last_view != view:
            self.changed.emit(view)
            self.last_view = view

    @Slot()
    def poll(self):
        if not self.station:
            return
        self.station.poll()
        self.publish()

    @Slot()
    def reload_printer(self):
        """Перечитать conf.toml: сдвиг, принтер и способ печати действуют со следующей этикетки."""
        try:
            self.printer = self.printer_factory()
            if self.station:
                self.station.print_errors = self.printer.print_errors
        except Exception as exc:
            self.warned.emit(f"Настройки не применены, печать идёт по старым: {exc}")

    @Slot(str)
    def model(self, name):
        if self.station:
            self.station.select_model(name)
            self.poll()

    @Slot(str)
    def reprint(self, serial):
        if self.station and serial == self.station.printed_serial:
            self.repeat_serial = self.station.printed_serial
            self.station.reprint()
            # Если перепечатка отклонена до отправки, следующая печать не должна стать «Перепечаткой».
            self.repeat_serial = None
            self.publish()

    @Slot(str)
    def resume(self, serial):
        if self.station and serial == self.station.held_serial:
            self.station.resume()
            self.poll()

    @Slot()
    def reset_model(self):
        if self.station and self.station.reset_model():
            self.repeat_serial = None
            self.poll()

    @Slot(bool)
    def checks(self, value):
        if self.station:
            self.station.checks_enabled = value
            self.publish()

    @Slot(bool)
    def physical(self, value):
        if self.station:
            self.station.physical_print = value
            self.publish()


def open_driver_preferences(printer_name):
    """Окно «Настройка печати» драйвера: плотность (яркость), скорость, носитель.

    Драйвер сам сохраняет выбор как настройки пользователя по умолчанию,
    а GDI и Acrobat берут их при каждом задании.
    """
    return QProcess.startDetached("rundll32", ["printui.dll,PrintUIEntry", "/e", "/n", printer_name])


class Window(Panel):
    configSaved = Signal()

    def __init__(self, journal, conf_path=None):
        self.notice = ""
        self.halted = False
        super().__init__(journal, MODELS)
        self.conf_path = conf_path
        self.configure.setEnabled(bool(conf_path))
        self.printerSettings.connect(self.open_printer_settings)
        self.diagnosis.connect(self.diagnose)
        self.noticeTimer = QTimer(self, singleShot=True, interval=20_000)
        self.noticeTimer.timeout.connect(lambda: self.warn(""))

    @Slot(object)
    def render(self, view):
        if self.halted:
            return
        self.view = view
        super().render(view)
        if self.notice:
            text = self.warning.text()
            self.warning.setText(f"{text}   /   {self.notice}" if text else self.notice)
            self.warning.show()

    @Slot(str)
    def warn(self, message):
        self.notice = message
        if message:
            self.noticeTimer.start()
        self.render(self.view)

    def open_printer_settings(self):
        if not self.conf_path:
            return
        try:
            config = toml.load(self.conf_path)
        except Exception as exc:
            QMessageBox.warning(self, "Настройки принтера", f"Не удалось прочитать conf.toml: {exc}")
            return

        dialog = QDialog(self)
        dialog.setWindowTitle("Настройки принтера")
        dialog.setMinimumWidth(420)
        form = QFormLayout(dialog)

        errors = QCheckBox("Печатать этикетку с ошибкой вместо блокировки")
        errors.setChecked(config.get("printing", {}).get("print_errors", False) is True)
        form.addRow(errors)
        hint = QLabel("При отказе или повторном номере станция выдаст служебную этикетку. "
                      "Если флажок снят, станция ждёт решения оператора.")
        hint.setWordWrap(True)
        form.addRow(hint)

        method = QComboBox()
        method.addItems(["gdi", "acrobat"])
        method.setCurrentText(config.get("printing", {}).get("print_method", "gdi"))
        form.addRow("Способ печати", method)

        printer_name = QLineEdit(config.get("printing", {}).get("printer_name", ""))
        form.addRow("Принтер", printer_name)

        driver = QPushButton("Драйвер принтера: плотность (яркость), скорость…")

        def open_driver():
            started = open_driver_preferences(printer_name.text())
            if not (started[0] if isinstance(started, tuple) else started):
                QMessageBox.warning(dialog, "Настройки принтера", "Не удалось открыть настройки драйвера")

        driver.clicked.connect(open_driver)
        form.addRow(driver)

        acrobat_row = QHBoxLayout()
        acrobat_path = QLineEdit(config.get("acrobat", {}).get("path", ""))
        browse = QPushButton("Обзор…")

        def pick_acrobat():
            path, _ = QFileDialog.getOpenFileName(
                dialog, "Путь к Acrobat.exe", acrobat_path.text(), "Исполняемый файл (*.exe)"
            )
            if path:
                acrobat_path.setText(path)

        browse.clicked.connect(pick_acrobat)
        acrobat_row.addWidget(acrobat_path)
        acrobat_row.addWidget(browse)
        form.addRow("Путь к Acrobat", acrobat_row)

        offset_caption = QLabel("Сдвиг изображения на этикетке (если стикер смещается при печати)")
        offset_caption.setWordWrap(True)
        offset_caption.setStyleSheet("font-weight: 600; color: #284dcf; margin-top: 8px;")
        form.addRow(offset_caption)

        offset_x = QDoubleSpinBox()
        offset_x.setRange(-20, 20)
        offset_x.setDecimals(2)
        offset_x.setSingleStep(0.1)
        offset_x.setValue(float(config.get("printing", {}).get("print_offset_x", 0)))
        form.addRow("По X, мм", offset_x)

        offset_y = QDoubleSpinBox()
        offset_y.setRange(-20, 20)
        offset_y.setDecimals(2)
        offset_y.setSingleStep(0.1)
        offset_y.setValue(float(config.get("printing", {}).get("print_offset_y", 0)))
        form.addRow("По Y, мм", offset_y)

        note = QLabel("Сдвиг и принтер применяются со следующей этикетки. Плотность задаётся в драйвере "
                      "и действует сразу после «ОК» в его окне.")
        note.setWordWrap(True)
        form.addRow(note)

        buttons = QHBoxLayout()
        save = QPushButton("Сохранить")
        cancel = QPushButton("Отмена")
        buttons.addWidget(save)
        buttons.addWidget(cancel)
        form.addRow(buttons)
        cancel.clicked.connect(dialog.reject)

        def save_config():
            if QMessageBox.question(
                dialog, "Настройки принтера",
                "Сохранить настройки печати и режим обработки ошибок в conf.toml?",
            ) != QMessageBox.StandardButton.Yes:
                return
            updates = {
                "print_errors": str(errors.isChecked()).lower(),
                "printer_name": _toml_literal(printer_name.text()),
                "print_method": _toml_literal(method.currentText()),
                "path": _toml_literal(acrobat_path.text()),
                "print_offset_x": format_number(offset_x.value()),
                "print_offset_y": format_number(offset_y.value()),
            }
            try:
                write_toml_keys(self.conf_path, updates)
            except Exception as exc:
                QMessageBox.warning(dialog, "Настройки принтера", f"Не удалось сохранить conf.toml: {exc}")
                return
            self.configSaved.emit()
            dialog.accept()

        save.clicked.connect(save_config)
        dialog.exec()

    @Slot()
    def diagnose(self):
        if self.serial:
            url = QUrl("http://192.168.88.132:5000/")
            query = QUrlQuery()
            query.addQueryItem("serial", self.serial)
            url.setQuery(query)
            QDesktopServices.openUrl(url)

    @Slot(str)
    def failure(self, message):
        # Станция не запустилась: дальнейшие render не должны вернуть кнопки и перекрасить плашку.
        self.halted = True
        self.banner.setStyleSheet(
            "background:#a5303d;color:white;font-size:24px;font-weight:bold;border-radius:6px;padding:12px;"
        )
        self.banner.setText(message)
        self.banner.show()
        for b in self.buttons.values():
            b.setEnabled(False)
        self.reset.hide()
        self.again.hide()


def run_window(printer_factory, template, device_factory=RCDevicesClient, conf_path=None, journal=None):
    app = QApplication.instance() or QApplication([])
    if journal is None:
        data = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))
        journal = Journal(data / "Radiacode" / "prints.sqlite")
    window = Window(journal, conf_path)
    device_thread = QThread()
    worker = DeviceWorker(printer_factory, template, device_factory)
    worker.journal = journal
    worker.journalChanged.connect(window.refresh)
    worker.moveToThread(device_thread)
    worker.changed.connect(window.render)
    worker.failed.connect(window.failure)
    worker.warned.connect(window.warn)
    window.selectModel.connect(worker.model)
    window.reprint.connect(worker.reprint)
    window.resumeRequested.connect(worker.resume)
    window.resetModel.connect(worker.reset_model)
    window.checksChanged.connect(worker.checks)
    window.physicalChanged.connect(worker.physical)
    window.configSaved.connect(worker.reload_printer)
    device_thread.started.connect(worker.start)
    device_thread.finished.connect(worker.stop)
    device_thread.finished.connect(worker.deleteLater)
    device_thread.start()
    window.showMaximized()
    try:
        return app.exec()
    finally:
        device_thread.quit()
        device_thread.wait()
