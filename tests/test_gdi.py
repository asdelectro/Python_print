import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import win32con
from PIL import Image
from pylibdmtx.pylibdmtx import decode

from print_labels import LabelPrinter


class GdiTests(unittest.TestCase):
    def setUp(self):
        self.printer = LabelPrinter()
        self.printer.print_method = "gdi"
        self.caps = {
            win32con.LOGPIXELSX: 300, win32con.LOGPIXELSY: 300,
            win32con.PHYSICALOFFSETX: 2, win32con.PHYSICALOFFSETY: 3,
            win32con.HORZRES: 598, win32con.VERTRES: 292,
        }
        self.dc = Mock()
        self.dc.GetDeviceCaps.side_effect = self.caps.__getitem__
        self.dc.GetSafeHdc.return_value = 123
        self.addCleanup(patch.stopall)
        patch("print_labels.win32ui.CreateDC", return_value=self.dc).start()
        self.dib = patch("print_labels.ImageWin.Dib").start()
        self.popen = patch("print_labels.subprocess.Popen").start()

    def test_driver_resolution_and_content_on_all_models(self):
        with tempfile.TemporaryDirectory() as folder:
            for model in ["RC-102", "RC-103", "RC-103G", "RC-110", "RC-410"]:
                with self.subTest(model=model):
                    serial = f"{model}-123456"
                    pdf = str(Path(folder) / "label.pdf")
                    self.assertTrue(self.printer.create_label(serial, "template51x25.pdf", pdf))
                    self.assertTrue(self.printer.print_label(pdf))
                    raster = self.dib.call_args.args[0]
                    self.assertEqual(raster.mode, "1")
                    self.assertEqual([x.data for x in decode(raster.convert("L"))], [serial.encode()])
                    _, (left, top, right, bottom) = self.dib.return_value.draw.call_args.args
                    self.assertEqual((right-left, bottom-top), raster.size)
                    self.assertGreaterEqual(left, 0)
                    self.assertGreaterEqual(top, 0)
                    self.assertLessEqual(right, 598)
                    self.assertLessEqual(bottom, 292)
        self.assertEqual(self.dc.EndDoc.call_count, 5)
        self.assertEqual(self.dc.DeleteDC.call_count, 5)
        self.popen.assert_not_called()

    def test_driver_dpi_used_on_both_axes(self):
        self.caps[win32con.LOGPIXELSY] = 203
        bitmap = Image.new("1", (30, 25), 0)
        self.caps[win32con.PHYSICALOFFSETX] = 0
        self.caps[win32con.PHYSICALOFFSETY] = 0
        with patch.object(self.printer, "pdf_to_image", return_value=bitmap) as render:
            self.assertTrue(self.printer.print_label("example.pdf"))
            render.assert_called_once_with("example.pdf", 300, 203)

    def test_unprintable_ink_refused_before_job(self):
        self.caps[win32con.HORZRES] = 50
        self.assertFalse(self.printer.print_label("template51x25.pdf"))
        self.dc.StartDoc.assert_not_called()
        self.dc.DeleteDC.assert_called_once()
        self.popen.assert_not_called()

    def test_offset_shifts_whole_image(self):
        self.assertTrue(self.printer.print_label("template51x25.pdf"))
        baseline = self.dib.return_value.draw.call_args.args[1]
        self.dib.reset_mock()
        self.printer.print_offset_x = 1
        self.printer.print_offset_y = 1
        self.assertTrue(self.printer.print_label("template51x25.pdf"))
        shifted = self.dib.return_value.draw.call_args.args[1]
        dpi = self.caps[win32con.LOGPIXELSX]
        dx = dy = round(1 * dpi / 25.4)
        self.assertEqual(
            shifted, (baseline[0] + dx, baseline[1] + dy, baseline[2] + dx, baseline[3] + dy)
        )

    def test_offset_past_edge_clips_instead_of_failing(self):
        self.printer.print_offset_x = -3
        self.printer.print_offset_y = 4
        self.assertTrue(self.printer.print_label("template51x25.pdf"))
        raster = self.dib.call_args.args[0]
        left, top, right, bottom = self.dib.return_value.draw.call_args.args[1]
        self.assertEqual((right - left, bottom - top), raster.size)
        self.assertEqual((left, bottom <= 292), (0, True))
        self.printer.print_offset_x = -60
        self.assertFalse(self.printer.print_label("template51x25.pdf"))

    def test_draw_failure_cancels_job(self):
        self.dib.return_value.draw.side_effect = OSError("driver")
        self.assertFalse(self.printer.print_label("template51x25.pdf"))
        self.dc.AbortDoc.assert_called_once()
        self.dc.EndDoc.assert_not_called()
        self.dc.DeleteDC.assert_called_once()
        self.popen.assert_not_called()

    def test_legacy_config_uses_acrobat(self):
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / "legacy.toml"
            lines = Path("conf.toml").read_text(encoding="utf-8").splitlines()
            config.write_text("\n".join(x for x in lines if not x.startswith("print_method")), encoding="utf-8")
            printer = LabelPrinter(str(config))
        with patch("time.sleep"):
            self.assertTrue(printer.print_label("template51x25.pdf"))
        self.assertEqual(self.popen.call_args.args[0][:2], [printer.acrobat_path, "/t"])
        self.dc.StartDoc.assert_not_called()
