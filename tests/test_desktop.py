import unittest
from unittest.mock import Mock, patch


class VersionTests(unittest.TestCase):
    def test_settings_show_version_and_build_time(self):
        import version
        self.assertIn(version.VERSION, version.build_label())
        self.assertIn("сборка", version.build_label())


class CliTests(unittest.TestCase):
    def test_cli_deletes_then_prints_even_if_deletion_fails(self):
        import main
        events = []
        printer = Mock()
        printer.create_and_print_label.side_effect = lambda **kw: events.append(kw["serial_number"]) or False
        with patch.object(main, "inventree_delete_if_exists", side_effect=lambda serial: events.append("delete")), \
             patch.object(main, "make_printer", return_value=printer):
            self.assertEqual(main.run(["--serial", "RC-103-123456"]), 1)
        self.assertEqual(events, ["delete", "RC-103-123456"])

class AsyncPrintTests(unittest.TestCase):
    def test_disconnect_during_pending_send_is_retained(self):
        from concurrent.futures import Future
        from station import DeviceSnapshot, State, Station
        first = DeviceSnapshot(1, "RC-103-000001", 1, 1, 2, 2)
        reads = Mock(side_effect=[first, first, DeviceSnapshot(0), first])
        job = Future()
        station = Station(reads, lambda serial, physical: job)
        station.select_model("RC-103")
        station.poll()
        self.assertEqual(station.state, State.PRINTING)
        station.poll()
        job.set_result(True)
        station.poll()
        self.assertEqual(station.state, State.SWAPPED)
        self.assertEqual(station.current.count, 0)

class DesktopCycleTests(unittest.TestCase):
    def test_operator_cycle_offscreen(self):
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        import tempfile
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication
        from panel import Journal
        from ui_qt import Window, run_window
        from station import DeviceSnapshot

        app = QApplication.instance() or QApplication([])
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        journal = Journal(os.path.join(folder.name, "prints.sqlite"))
        device = Mock()
        device.read_snapshot.return_value = DeviceSnapshot(1, "RC-103-123456", 1, 1, 1, 1)
        printer = Mock()
        printer.create_label.return_value = True
        printer.print_label.return_value = True
        seen = []
        errors = []
        timer = QTimer()
        timer.setInterval(30)

        def interact():
            try:
                w = next(w for w in app.topLevelWidgets() if isinstance(w, Window))
                if not seen and w.title.text() == "Выберите модель":
                    self.assertTrue(w.isMaximized())
                    w.checks.setChecked(False)
                    w.buttons["RC-103"].click()
                    seen.append("start")
                elif seen == ["start"] and w.title.text() == "Отключите прибор" and w.again.isEnabled():
                    self.assertTrue(w.warning.isVisible())
                    self.assertEqual(w.pages.currentIndex(), 1)
                    self.assertEqual(w.last.text(), "RC-103-123456")
                    w.again.click()
                    seen.append("reprint")
                elif seen == ["start", "reprint"] and w.history.text().startswith("Печати за сегодня · 2"):
                    self.assertEqual(w.title.text(), "Отключите прибор")
                    device.read_snapshot.return_value = DeviceSnapshot(0)
                    seen.append("done")
                elif seen == ["start", "reprint", "done"] and w.title.text() == "Подключите один прибор":
                    seen.append("disconnected")
                    device.read_snapshot.return_value = DeviceSnapshot(1, "RC-103-123456", 1, 1, 1, 1)
                elif seen[-1:] == ["disconnected"] and w.again.text() == "Напечатать ещё раз" \
                        and w.again.isVisible():
                    self.assertIn("уже печатался", w.banner.text())
                    seen.append("held")
                    app.quit()
            except Exception as exc:
                errors.append(exc)
                app.quit()

        timer.timeout.connect(interact)
        timeout = QTimer()
        timeout.setSingleShot(True)
        timeout.timeout.connect(app.quit)
        timeout.start(5000)
        timer.start()
        try:
            run_window(lambda: printer, "unused.pdf", lambda: device, journal=journal)
        finally:
            timer.stop()
            timeout.stop()
        self.assertEqual(errors, [])
        self.assertEqual(seen, ["start", "reprint", "done", "disconnected", "held"])
        self.assertEqual(printer.print_label.call_count, 2)
        self.assertEqual(sorted(row[2] for row in journal.today()), ["Перепечатка", "Печать"])

    def test_saved_settings_reach_printer_without_restart(self):
        from ui_qt import DeviceWorker

        printers = [Mock(name="old"), Mock(name="new")]
        worker = DeviceWorker(lambda: printers.pop(0), "unused.pdf", Mock)
        worker.printer = worker.printer_factory()
        worker.reload_printer()
        self.assertEqual(worker.printer._mock_name, "new")
        warnings = []
        worker.warned.connect(warnings.append)
        worker.printer_factory = Mock(side_effect=ValueError("conf"))
        worker.reload_printer()
        self.assertEqual(worker.printer._mock_name, "new")
        self.assertEqual(len(warnings), 1)


class WindowRenderTests(unittest.TestCase):
    def setUp(self):
        import os
        import tempfile
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from panel import Journal
        from ui_qt import Window

        self.app = QApplication.instance() or QApplication([])
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.window = Window(Journal(os.path.join(folder.name, "prints.sqlite")))
        self.addCleanup(self.app.processEvents)
        self.addCleanup(self.window.close)

    def test_worker_records_notice_then_manual_reprint_only_for_same_serial(self):
        from station import DeviceSnapshot, State
        from ui_qt import DeviceWorker
        device = Mock()
        serial = "RC-103-111111"
        device.read_snapshot.return_value = DeviceSnapshot(1, serial, 1, 1, 1, 1)
        printer = Mock(print_errors=True)
        worker = DeviceWorker(lambda: printer, "unused", lambda: device)
        worker.journal = self.window.journal
        worker.journal.add(serial, "Печать")
        worker.start()
        self.addCleanup(worker.stop)
        worker.model("RC-103")
        worker.pool.submit(lambda: None).result(timeout=3)
        worker.poll()
        self.assertEqual(worker.station.state, State.NOTICE)
        self.assertEqual(worker.journal.today()[0][2], "Ошибка")
        printer.create_label.assert_not_called()
        worker.reprint("RC-103-222222")
        printer.create_label.assert_not_called()
        worker.reprint(serial)
        worker.pool.submit(lambda: None).result(timeout=3)
        worker.poll()
        self.assertEqual(worker.station.state, State.DONE)
        self.assertEqual(worker.journal.today()[0][2], "Перепечатка")

    def test_notice_pdf_and_history(self):
        import fitz
        from print_labels import LabelPrinter
        serial = "RC-103-123456"
        journal = self.window.journal
        journal.add(serial, "Ошибка")
        self.assertIsNone(journal.last(serial))
        pdf = journal.path.with_suffix(".pdf")
        printer = LabelPrinter()
        printer.create_error_label(serial, "тесты, калибровка, время программирования, время калибровки", str(pdf))
        with fitz.open(pdf) as doc:
            text = doc[0].get_text()
            self.assertIn(serial, text)
            self.assertIn("CHECK FAILED", text)
            self.assertIn("Tests, calibration, programming time, calibration time", " ".join(text.split()))
            self.assertTrue(text.isascii())
        printer.create_error_label(serial, "Этикетка уже печаталась: 23.12.2026 14:32", str(pdf))
        with fitz.open(pdf) as doc:
            text = doc[0].get_text()
            self.assertIn("LABEL ALREADY PRINTED", text)
            self.assertIn(serial, text)
            self.assertIn("23.12.2026 14:32", text)
            self.assertTrue(text.isascii())

    def test_existing_settings_accept_error_mode(self):
        import toml
        from ui_qt import write_toml_keys
        path = self.window.journal.path.with_suffix(".toml")
        path.write_text("[printing]\nprint_method = 'gdi'\n[acrobat]\n", encoding="utf-8")
        write_toml_keys(path, {"print_errors": "true"})
        self.assertIs(toml.load(str(path))["printing"]["print_errors"], True)

    def test_hold_shows_original_serial_and_disables_repeat_after_swap(self):
        from station import DeviceSnapshot, State
        w = self.window
        w.render((State.ALREADY_PRINTED, "RC-103", DeviceSnapshot(1, "RC-103-654321"),
                  "RC-103-123456", "вчера", True, True, "RC-103-123456"))
        self.assertIn("RC-103-123456", w.feedback.text())
        self.assertFalse(w.again.isEnabled())
        self.assertFalse(w.resume.isHidden())
        self.assertTrue(w.reset.isHidden())

    def test_done_is_green_and_reprint_needs_same_device(self):
        from station import DeviceSnapshot, State

        window = self.window
        serial = "RC-103-123456"
        window.render((State.DONE, "RC-103", DeviceSnapshot(1, serial), serial, "", True, True))
        self.assertEqual(window.title.text(), "Отключите прибор")
        self.assertIn("#168345", window.banner.styleSheet())
        self.assertFalse(window.again.isHidden())
        self.assertTrue(window.again.isEnabled())
        for current in (None, DeviceSnapshot(0), DeviceSnapshot(1, "RC-103-654321")):
            with self.subTest(current=current):
                window.render((State.DONE, "RC-103", current, serial, "", True, True))
                self.assertFalse(window.again.isEnabled())
        window.render((State.PRINTING, "RC-103", DeviceSnapshot(1, serial), None, "", True, True))
        self.assertTrue(window.again.isHidden())

    def test_faulty_device_is_never_green(self):
        from station import DeviceSnapshot, State

        device = DeviceSnapshot(1, "RC-110-123456")
        for state in (State.WRONG_MODEL, State.REJECTED, State.SWAPPED):
            with self.subTest(state=state):
                self.window.render((state, "RC-103", device, None, "тесты", True, True))
                self.assertIn("#fbeceb", self.window.cards[0].styleSheet())
                self.assertIn("#a5303d", self.window.banner.styleSheet())
        self.window.render((State.CHECKING, "RC-110", device, None, "", True, True))
        self.assertEqual(self.window.cards[0].styleSheet(), "")

    def test_print_error_is_not_reported_as_failed_device(self):
        from station import DeviceSnapshot, State

        device = DeviceSnapshot(1, "RC-103-123456")
        self.window.render((State.REJECTED, "RC-103", device, None, "Ошибка печати", True, True))
        self.assertEqual(self.window.banner.text(), "Этикетка не напечатана. Отключите прибор и подключите снова")
        self.assertTrue(self.window.diag.isHidden())
        self.window.render((State.REJECTED, "RC-103", device, None, "калибровка", True, True))
        self.assertEqual(self.window.banner.text(), "Проверка не пройдена. Отключите прибор")
        self.assertFalse(self.window.diag.isHidden())

    def test_device_without_model_asks_to_choose(self):
        from station import DeviceSnapshot, State

        self.window.render((State.SELECT_MODEL, None, None, None, "", True, True))
        self.assertTrue(self.window.banner.isHidden())
        self.assertTrue(self.window.reset.isHidden())
        self.window.render((State.SELECT_MODEL, None, DeviceSnapshot(1, "RC-103-123456"), None, "", True, True))
        self.assertFalse(self.window.banner.isHidden())
        self.assertIn("Выберите модель", self.window.banner.text())
        self.assertIn("#a5303d", self.window.banner.styleSheet())
        self.window.render((State.CONNECT, "RC-103", None, None, "", True, True))
        self.assertFalse(self.window.reset.isHidden())

    def test_already_printed_is_red_and_needs_confirmation(self):
        from station import DeviceSnapshot, State

        serial = "RC-103-123456"
        self.window.render((State.ALREADY_PRINTED, "RC-103", DeviceSnapshot(1, serial), serial,
                            "Этикетка уже печаталась: 09.12.2026 10:15", True, True))
        self.assertIn("#a5303d", self.window.banner.styleSheet())
        self.assertEqual(self.window.again.text(), "Напечатать ещё раз")
        self.assertFalse(self.window.again.isHidden())
        self.assertTrue(self.window.again.isEnabled())
        self.assertEqual(self.window.numbers[1].text(), "—")
        self.assertEqual(self.window.cards[0].styleSheet(), "")

    def test_history_rows_are_coloured_and_last_print_found(self):
        journal = self.window.journal
        journal.add("RC-103-123456", "Печать")
        journal.add("RC-103-123456", "Перепечатка")
        self.assertRegex(journal.last("RC-103-123456"), r"^\d\d\.\d\d\.\d{4} \d\d:\d\d$")
        self.assertIsNone(journal.last("RC-103-000000"))
        self.window.history.setChecked(True)
        colours = {self.window.table.item(i, 2).text(): self.window.table.item(i, 0).background().color().name()
                   for i in range(self.window.table.rowCount())}
        self.assertEqual(colours, {"Печать": "#e3f4e6", "Перепечатка": "#fdf0c8"})

    def test_startup_failure_stays_red_and_locked(self):
        from station import State

        self.window.failure("Не удалось запустить станцию: DLL")
        self.window.render((State.CONNECT, "RC-103", None, None, "", True, True))
        self.assertEqual(self.window.banner.text(), "Не удалось запустить станцию: DLL")
        self.assertIn("#a5303d", self.window.banner.styleSheet())
        self.assertFalse(any(b.isEnabled() for b in self.window.buttons.values()))

    def test_journal_warning_does_not_lock_station(self):
        from station import State

        self.window.warn("Не удалось сохранить историю печати: диск")
        self.window.render((State.CONNECT, "RC-103", None, None, "", True, True))
        self.assertIn("историю печати", self.window.warning.text())
        self.assertTrue(all(b.isEnabled() for b in self.window.buttons.values()))
