"""Последовательный цикл станции. Один рабочий поток обслуживает все команды."""
from concurrent.futures import Future
from dataclasses import dataclass
from enum import Enum, auto
from threading import RLock
from typing import Callable

from device_serial import MODELS, serial_model


class State(Enum):
    SELECT_MODEL = auto()
    CONNECT = auto()
    CHECKING = auto()
    PRINTING = auto()
    DONE = auto()
    ALREADY_PRINTED = auto()
    REJECTED = auto()
    WRONG_MODEL = auto()
    MULTIPLE = auto()
    SWAPPED = auto()
    NOTICE = auto()
    SKIPPED = auto()


@dataclass(frozen=True)
class DeviceSnapshot:
    count: int
    serial: str | None = None
    tests_ok: int = 0
    calibration_ok: int = 0
    prog_time: int = 0
    calib_time: int = 0


class Station:
    def __init__(
        self,
        read_device: Callable[[bool], DeviceSnapshot],
        send_label: Callable[[str, bool], bool | Future],
    ):
        self._read = read_device
        self._send = send_label
        self.prepare = None
        self.prepare_error = None
        self.print_errors = False
        self.held_serial = None
        self.notice_reason = None
        self.notice_duplicate = False
        self._skipped_serial = None
        self.on_progress = None
        # serial -> когда этикетка уже печаталась (строка) или None. Задаёт окно из журнала.
        self.last_printed: Callable[[str], str | None] | None = None
        self._pending = None
        self._mismatch = None
        self._lock = RLock()
        self.state = State.SELECT_MODEL
        self.model = None
        self.current: DeviceSnapshot | None = None
        self.printed_serial = None
        self.detail = ""
        self.checks_enabled = True
        self.physical_print = True

    def select_model(self, model: str) -> bool:
        with self._lock:
            if model not in MODELS or self.state not in (State.SELECT_MODEL, State.CONNECT):
                return False
            self.model = model
            self.state = State.CONNECT
            return True

    def reset_model(self) -> bool:
        """Сбросить выбор модели. Во время проверки, печати и после подмены нельзя."""
        with self._lock:
            if self.state not in (State.CONNECT, State.DONE, State.NOTICE, State.SKIPPED, State.MULTIPLE):
                return False
            self.model = None
            self.printed_serial = None
            self.detail = ""
            self.state = State.SELECT_MODEL
            return True

    def _read_current(self) -> bool:
        try:
            self.current = self._read(self.checks_enabled)
        except Exception as exc:
            self.current = None
            self.detail = f"Ошибка чтения прибора: {exc}"
            return False
        return True

    def _identity_error(self) -> tuple[State, str] | None:
        device = self.current
        if device.count == 0:
            return State.CONNECT, "Прибор отключён"
        if device.count > 1:
            return State.MULTIPLE, "Подключено несколько приборов. Оставьте один"
        try:
            model = serial_model(device.serial or "")
        except ValueError:
            return State.REJECTED, "Неверный серийный номер"
        if model != self.model:
            return State.WRONG_MODEL, f"Подключён {model}, выбран {self.model}"
        return None

    def _check_failure(self) -> tuple[State, str] | None:
        device = self.current
        if self.checks_enabled:
            failures = [
                reason for passed, reason in (
                    (device.tests_ok == 1, "тесты"),
                    (device.calibration_ok == 1, "калибровка"),
                    (device.prog_time > 0, "время программирования"),
                    (device.calib_time > 0, "время калибровки"),
                ) if not passed
            ]
            if failures:
                return State.REJECTED, ", ".join(failures)
        return None

    def _hold(self, serial):
        self.held_serial = serial or "Номер неизвестен"

    def resume(self):
        with self._lock:
            if not self.held_serial:
                return
            self._skipped_serial = self.held_serial
            self.held_serial = None
            self.printed_serial = None
            self.detail = ""
            self.state = State.SKIPPED

    def poll(self):
        with self._lock:
            if self.state == State.PRINTING and self._pending is not None:
                self._poll_job()
                return
            if self.state in (State.CHECKING, State.PRINTING, State.SWAPPED):
                return
            if self.held_serial:
                reason = self.detail
                self._read_current()
                self.detail = reason
                return
            if not self._read_current():
                return
            if self.state == State.SELECT_MODEL:
                # Прибор читаем, чтобы экран попросил выбрать модель, но ничего не печатаем.
                self.detail = ""
                return
            if self.current.count == 0:
                self._ready_for_device()
                return
            # Тот же прибор после печати не печатается повторно; другой номер — новый прибор.
            if self.state == State.SKIPPED and self.current.serial == self._skipped_serial:
                return
            if self.state in (State.DONE, State.NOTICE) and self.current.serial == self.printed_serial:
                return
            self.printed_serial = None
            self.detail = ""
            self.notice_reason = None
            self.notice_duplicate = False
            self.state = State.CHECKING
            identity_error = self._identity_error()
            refusal = identity_error or self._check_failure()
            if refusal:
                self.state, self.detail = refusal
                if self.state == State.MULTIPLE:
                    return
                if self.print_errors and not identity_error:
                    self._send_checked(self.current.serial, refusal)
                else:
                    self._hold(self.current.serial)
                return
            earlier = self._earlier_print(self.current.serial)
            if earlier:
                # Уже печатался: только ручное подтверждение через reprint().
                self.detail = f"Этикетка уже печаталась: {earlier}"
                if self.print_errors:
                    self._send_checked(self.current.serial, (State.ALREADY_PRINTED, self.detail))
                else:
                    self.printed_serial = self.current.serial
                    self.state = State.ALREADY_PRINTED
                    self._hold(self.current.serial)
                return
            self._send_checked(self.current.serial)

    def _earlier_print(self, serial: str) -> str | None:
        if not self.last_printed:
            return None
        try:
            return self.last_printed(serial)
        except Exception:
            return None

    def _send_checked(self, serial: str, notice=None):
        self.notice_reason = notice[1] if notice else None
        self.notice_duplicate = bool(notice and notice[0] == State.ALREADY_PRINTED)
        self.detail = self.notice_reason or ""
        self._submit(serial, None if self.notice_duplicate else notice)
        if self.state in (State.REJECTED, State.WRONG_MODEL):
            self._hold(serial)

    def _submit(self, serial, expected_refusal):
        self.state = State.CHECKING
        if self.on_progress:
            self.on_progress()
        if self.notice_reason or self.prepare:
            try:
                if self.notice_reason:
                    self.prepare_error(serial, self.notice_reason)
                else:
                    self.prepare(serial)
            except Exception as exc:
                self.current = None
                self.detail = f"Ошибка создания этикетки: {exc}"
                self.state = State.REJECTED
                return
        if not self._read_current():
            self.state = State.REJECTED
            return
        refusal = self._identity_error() or self._check_failure()
        if self.current.serial != serial or refusal != expected_refusal:
            self.state, self.detail = refusal or (State.REJECTED, "Серийный номер или результат проверки изменился")
            return

        self.state = State.PRINTING
        if self.on_progress:
            self.on_progress()
        try:
            sent = self._send(serial, self.physical_print)
        except Exception as exc:
            self.detail = f"Ошибка печати: {exc}"
            sent = False
        else:
            self.detail = "" if sent else "Ошибка печати"
        if isinstance(sent, Future):
            self._pending = (sent, serial)
            self._mismatch = None
            return
        self._finish_job(sent, serial)

    def _poll_job(self):
        job, serial = self._pending
        if not job.done():
            if not self._read_current() or self.current.count != 1 or self.current.serial != serial:
                if self._mismatch is None:
                    self._mismatch = (self.current, self.detail)
            return
        self._pending = None
        try:
            sent = job.result()
        except Exception as exc:
            self.detail = f"Ошибка печати: {exc}"
            sent = False
        self._finish_job(sent, serial)

    def _finish_job(self, sent, serial):
        if not sent:
            self._hold(serial)
            if not self.detail:
                self.detail = "Ошибка печати"
            self.state = State.REJECTED
            return
        self.printed_serial = serial
        read_ok = self._read_current()
        if self._mismatch is not None:
            self.current, self.detail = self._mismatch
            self._mismatch = None
            self.state = State.SWAPPED
            return
        if not read_ok or self.current.count != 1 or self.current.serial != serial:
            self.state = State.SWAPPED
            return
        self.state = State.NOTICE if self.notice_reason else State.DONE
        self.detail = self.notice_reason or ""

    def reprint(self):
        with self._lock:
            if self.state == State.ALREADY_PRINTED or (self.state == State.NOTICE and self.notice_duplicate):
                if not self.current or self.current.count != 1 or self.current.serial != self.printed_serial:
                    return
            elif self.state != State.DONE:
                return
            self.held_serial = None
            self._send_checked(self.printed_serial)

    def _ready_for_device(self):
        self.state = State.CONNECT
        self.printed_serial = None
        self.detail = ""
