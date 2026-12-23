import unittest
from unittest.mock import Mock, patch

from hardware import RCDevicesClient
from station import DeviceSnapshot, State, Station


A = "RC-103-111111"
B = "RC-103-222222"
READY = dict(tests_ok=1, calibration_ok=1, prog_time=42, calib_time=43)


def device(serial=A, **changes):
    return DeviceSnapshot(1, serial, **(READY | changes))


class StationTests(unittest.TestCase):
    def setUp(self):
        self.current = device()
        self.read = Mock(side_effect=lambda checks: self.current)
        self.send = Mock(return_value=True)
        self.s = Station(self.read, self.send)
        self.assertEqual(self.s.state, State.SELECT_MODEL)
        self.s.select_model("RC-103")

    def test_hold_survives_disconnect_and_swap_until_acknowledged(self):
        for duplicate in (False, True):
            self.setUp()
            self.current = device(tests_ok=int(duplicate))
            self.s.last_printed = lambda serial: "вчера" if serial == A else None
            self.s.poll()
            reason = self.s.detail
            self.assertFalse(self.s.reset_model())
            for self.current in (DeviceSnapshot(0), device(B)):
                self.s.poll()
                self.assertEqual(self.s.held_serial, A)
                self.assertEqual(self.s.detail, reason)
                self.s.reprint()
                self.send.assert_not_called()
            self.s.resume()
            self.s.poll()
            self.send.assert_called_once_with(B, True)

    def test_skip_does_not_prompt_again_until_device_changes(self):
        self.s.last_printed = lambda serial: "вчера" if serial == A else None
        self.s.poll()
        self.s.resume()
        self.s.poll()
        self.assertEqual(self.s.state, State.SKIPPED)
        self.current = device(B)
        self.s.poll()
        self.send.assert_called_once_with(B, True)

    def test_notice_once_then_next_device_without_pause(self):
        for duplicate in (False, True):
            self.setUp()
            self.s.print_errors = True
            self.s.prepare_error = Mock()
            self.s.prepare = Mock()
            self.current = device(tests_ok=int(duplicate))
            self.s.last_printed = lambda serial: "вчера" if serial == A else None
            self.s.poll()
            self.s.poll()
            self.send.assert_called_once_with(A, True)
            self.s.prepare.assert_not_called()
            self.s.prepare_error.assert_called_once_with(A, self.s.detail)
            self.assertIn("вчера" if duplicate else "тесты", self.s.detail)
            self.assertEqual(self.s.state, State.NOTICE)
            self.current = device(B)
            self.s.poll()
            self.s.prepare.assert_called_once_with(B)
            self.assertEqual(self.s.state, State.DONE)

    def test_notice_send_failure_requires_acknowledgement(self):
        self.s.print_errors = True
        self.s.prepare_error = Mock()
        self.current = device(tests_ok=0)
        self.send.return_value = False
        self.s.poll()
        self.current = device(B)
        self.s.poll()
        self.assertEqual(self.s.held_serial, A)
        self.assertEqual(self.s.detail, "Ошибка печати")
        self.send.assert_called_once_with(A, True)

    def test_notice_requires_same_device_and_reason(self):
        self.s.print_errors = True
        self.s.prepare_error = Mock()
        self.read.side_effect = [device(tests_ok=0), device(B, tests_ok=0)]
        self.s.poll()
        self.s.prepare_error.assert_called_once()
        self.send.assert_not_called()

    def test_swap_before_print_blocks_send(self):
        self.read.side_effect = [device(), device(B)]
        self.s.poll()
        self.send.assert_not_called()
        self.assertEqual(self.s.state, State.REJECTED)

    def test_swap_or_disconnect_during_print(self):
        for replacement in [device(B), DeviceSnapshot(0), DeviceSnapshot(2)]:
            with self.subTest(replacement=replacement):
                self.setUp()
                self.read.side_effect = [device(), device(), replacement]
                self.s.poll()
                self.send.assert_called_once_with(A, True)
                self.assertEqual(self.s.state, State.SWAPPED)
                self.assertEqual(self.s.printed_serial, A)
                self.assertEqual(self.s.current.serial, replacement.serial)

    def test_post_print_read_failure_keeps_label_and_marks_current_unknown(self):
        self.read.side_effect = [device(), device(), OSError("DLL")]
        self.s.poll()
        self.assertEqual(self.s.printed_serial, A)
        self.assertEqual(self.s.state, State.SWAPPED)
        self.assertIsNone(self.s.current)
        self.assertIn("DLL", self.s.detail)

    def test_printed_goes_straight_to_unplug_and_never_prints_twice(self):
        self.s.poll()
        self.assertEqual(self.s.state, State.DONE)
        self.assertFalse(self.s.select_model("RC-102"))
        self.read.side_effect = OSError("DLL")
        self.s.poll()
        self.assertEqual(self.s.state, State.DONE)
        self.read.side_effect = lambda checks: self.current
        self.s.poll()
        self.assertEqual(self.send.call_count, 1)
        self.current = DeviceSnapshot(0)
        self.s.poll()
        self.assertEqual(self.s.state, State.CONNECT)
        self.current = device()
        self.s.poll()
        self.assertEqual(self.send.call_count, 2)

    def test_next_device_without_observed_disconnect_is_printed(self):
        self.s.poll()
        self.current = device(B)
        self.s.poll()
        self.assertEqual(self.s.state, State.DONE)
        self.assertEqual([x.args[0] for x in self.send.call_args_list], [A, B])
        self.assertEqual(self.s.printed_serial, B)

    def test_reprint_rechecks_device(self):
        self.s.poll()
        self.s.reprint()
        self.assertEqual(self.send.call_count, 2)
        self.assertEqual(self.s.state, State.DONE)
        self.current = device(B)
        self.s.reprint()
        self.assertEqual(self.send.call_count, 2)
        self.assertEqual(self.s.state, State.REJECTED)

    def test_failed_reprint_is_red(self):
        self.s.poll()
        self.send.return_value = False
        self.s.reprint()
        self.assertEqual(self.s.state, State.REJECTED)
        self.assertEqual(self.s.detail, "Ошибка печати")
        self.s.poll()
        self.assertEqual(self.send.call_count, 2)

    def test_device_before_model_is_read_but_not_printed(self):
        s = Station(self.read, self.send)
        s.poll()
        self.assertEqual(s.state, State.SELECT_MODEL)
        self.assertEqual(s.current.serial, A)
        self.send.assert_not_called()
        s.select_model("RC-103")
        s.poll()
        self.assertEqual(s.state, State.DONE)

    def test_already_printed_waits_for_manual_confirmation(self):
        self.s.last_printed = lambda serial: "09.12.2026 10:15" if serial == A else None
        self.s.poll()
        self.assertEqual(self.s.state, State.ALREADY_PRINTED)
        self.assertIn("09.12.2026 10:15", self.s.detail)
        self.s.poll()
        self.send.assert_not_called()
        self.s.reprint()
        self.send.assert_called_once_with(A, True)
        self.assertEqual(self.s.state, State.DONE)
        self.current = device(B)
        self.s.poll()
        self.assertEqual(self.s.state, State.DONE)
        self.assertEqual(self.s.printed_serial, B)

    def test_already_printed_still_checks_device_first(self):
        self.s.last_printed = lambda serial: "вчера"
        self.current = device(tests_ok=0)
        self.s.poll()
        self.assertEqual(self.s.state, State.REJECTED)

    def test_journal_failure_does_not_block_printing(self):
        self.s.last_printed = Mock(side_effect=OSError("disk"))
        self.s.poll()
        self.assertEqual(self.s.state, State.DONE)

    def test_reset_model(self):
        self.s.poll()
        self.assertTrue(self.s.reset_model())
        self.assertEqual((self.s.state, self.s.model, self.s.printed_serial), (State.SELECT_MODEL, None, None))
        self.s.poll()
        self.assertEqual(self.send.call_count, 1)
        self.assertFalse(self.s.reset_model())
        self.s.select_model("RC-103")
        self.s.state = State.SWAPPED
        self.assertFalse(self.s.reset_model())

    def test_recheck_each_flag_and_model(self):
        for field in READY:
            with self.subTest(field=field):
                self.setUp()
                self.read.side_effect = [device(), device(**{field: 0})]
                self.s.poll()
                self.assertEqual(self.s.state, State.REJECTED)
                self.send.assert_not_called()
        self.setUp()
        self.current = DeviceSnapshot(2)
        self.s.poll()
        self.assertEqual(self.s.state, State.MULTIPLE)
        self.current = device("RC-103G-111111")
        self.s.poll()
        self.assertEqual(self.s.state, State.WRONG_MODEL)
        self.send.assert_not_called()

    def test_disabled_checks_and_print(self):
        self.current = device(tests_ok=0)
        self.s.checks_enabled = False
        self.s.physical_print = False
        self.s.poll()
        self.send.assert_called_once_with(A, False)
        self.assertEqual(self.s.state, State.DONE)
        self.assertEqual(self.read.call_args.args, (False,))

    def test_reentrant_print_and_failure(self):
        def fail(serial, physical):
            self.assertEqual(self.s.state, State.PRINTING)
            self.s.poll()
            self.s.reprint()
            return False
        self.send.side_effect = fail
        self.s.poll()
        self.assertEqual(self.s.state, State.REJECTED)
        self.send.assert_called_once()


class HardwareTests(unittest.TestCase):
    def test_snapshot_enumerates_once_and_uses_same_handle(self):
        client = object.__new__(RCDevicesClient)
        with patch.object(client, "get_device_list", return_value=[9]) as listing, \
             patch.object(client, "get_device_serial", return_value=A) as serial, \
             patch.object(client, "get_device_database_info", return_value={"result": 0, **READY}) as db:
            self.assertEqual(client.read_snapshot(True), device())
            listing.assert_called_once_with()
            serial.assert_called_once_with(9)
            db.assert_called_once_with(9)

    def test_snapshot_skips_optional_database_and_propagates_read_errors(self):
        client = object.__new__(RCDevicesClient)
        with patch.object(client, "get_device_list", return_value=[9]), \
             patch.object(client, "get_device_serial", return_value=A), \
             patch.object(client, "get_device_database_info", return_value={"result": 5}) as db:
            self.assertEqual(client.read_snapshot(False), DeviceSnapshot(1, A))
            db.assert_not_called()
            with self.assertRaises(OSError):
                client.read_snapshot(True)
