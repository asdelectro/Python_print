from reportlab.pdfbase import pdfmetrics
from reportlab.pdfgen import canvas
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from PyPDF2 import PdfReader, PdfWriter
import io
import win32con
import win32ui
from PIL import Image, ImageOps, ImageWin
from time import perf_counter
import fitz
import logging
import os
import socket
from device_serial import serial_model
import subprocess
import toml

# Data Matrix import
try:
    from pylibdmtx import pylibdmtx

    DATAMATRIX_AVAILABLE = True
except ImportError:
    print("Warning: Data Matrix not available")
    DATAMATRIX_AVAILABLE = False


class LabelPrinter:
    def __init__(self, config_file="conf.toml"):
        """Initialize LabelPrinter with settings from TOML config file"""

        # Load configuration
        try:
            with open(config_file, "r", encoding="utf-8") as f:
                config = toml.load(f)
        except FileNotFoundError:
            raise FileNotFoundError(
                f"Configuration file {config_file} not found. Please create the config file."
            )
        except Exception as e:
            raise Exception(f"Error loading configuration: {e}")

        # General settings
        general = config["general"]
        self.enable_logging = general["enable_logging"]
        self.temp_filename = general["temp_filename"]

        # Label position settings
        labels = config["label_positions"]

        self.serial_number_prefix_x_mm = labels["serial_number_prefix_x_mm"]
        self.serial_number_prefix_y_mm = labels["serial_number_prefix_y_mm"]
        self.serialLabel_x_mm = labels["serialLabel_x_mm"]
        self.serialLabel_y_mm = labels["serialLabel_y_mm"]
        self.serialLabel_font_size = labels["serialLabel_font_size"]
        self.typeLabel_x_mm = labels["typeLabel_x_mm"]
        self.typeLabel_y_mm = labels["typeLabel_y_mm"]
        self.typeLabel_font_size = labels["typeLabel_font_size"]
        self.fccLabel_x_mm = labels["fccLabel_x_mm"]
        self.fccLabel_y_mm = labels["fccLabel_y_mm"]
        self.powerLabels_font_size = labels["powerLabels_font_size"]
        self.powerULabel_x_mm = labels["powerULabel_x_mm"]
        self.powerULabel_y_mm = labels["powerULabel_y_mm"]
        self.powerALabel_x_mm = labels["powerALabel_x_mm"]
        self.powerALabel_y_mm = labels["powerALabel_y_mm"]
        self.powerWLabel_x_mm = labels["powerWLabel_x_mm"]
        self.powerWLabel_y_mm = labels["powerWLabel_y_mm"]
        self.powerILabel_x_mm = labels["powerILabel_x_mm"]
        self.powerILabel_y_mm = labels["powerILabel_y_mm"]
        self.powermAhLabel_x_mm = labels["powermAhLabel_x_mm"]
        self.powermAhLabel_y_mm = labels["powermAhLabel_y_mm"]
        self.powerWhLabel_x_mm = labels["powerWhLabel_x_mm"]
        self.powerWhLabel_y_mm = labels["powerWhLabel_y_mm"]

        # Data Matrix settings
        dm = config["datamatrix"]
        self.dm_x_mm = dm["dm_x_mm"]
        self.dm_y_mm = dm["dm_y_mm"]
        self.dm_size_mm = dm["dm_size_mm"]
        self.dm_pixels = dm["dm_pixels"]

        # Print settings
        printing = config["printing"]
        self.print_errors = printing.get("print_errors", False) is True
        self.error_layout = config.get("error_label", {})
        self.print_method = printing.get("print_method", "acrobat")
        if self.print_method not in ("acrobat", "gdi"):
            raise ValueError("[printing].print_method: допустимы acrobat и gdi")
        self.print_scale = printing["print_scale"]
        self.printer_name = printing["printer_name"]
        self.print_dpi = printing["print_dpi"]
        self.print_offset_x = printing["print_offset_x"]
        self.print_offset_y = printing["print_offset_y"]
        self.print_width = printing["print_width"]
        self.print_height = printing["print_height"]

        # Path to printer executable (Adobe Acrobat)
        acrobat = config["acrobat"]
        self.acrobat_path = acrobat["path"]

        # Get computer name for station_id
        self.station_id = socket.gethostname()

        # Configure logging
        if self.enable_logging:
            logging.basicConfig(
                level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
            )
            self.logger = logging.getLogger(__name__)
            self.logger.info(
                f"LabelPrinter initialized from {config_file} (Station: {self.station_id})"
            )
        else:

            class NullLogger:
                def debug(self, msg):
                    pass

                def info(self, msg):
                    pass

                def warning(self, msg):
                    pass

                def error(self, msg):
                    pass

            self.logger = NullLogger()

    def create_datamatrix_image(self, data: str, size_pixels: int = None):
        """Create Data Matrix image"""
        if not DATAMATRIX_AVAILABLE:
            self.logger.warning("Data Matrix not available")
            return None

        if size_pixels is None:
            size_pixels = self.dm_pixels

        try:
            # Generate Data Matrix
            encoded = pylibdmtx.encode(data.encode("utf-8"))

            if encoded:
                # Convert to image
                dm_img = Image.frombytes(
                    "RGB", (encoded.width, encoded.height), encoded.pixels
                )

                # Scale to required size
                dm_img = dm_img.resize((size_pixels, size_pixels), Image.NEAREST)

                return dm_img
            else:
                print("Error creating Data Matrix")
                return None

        except Exception as e:
            self.logger.error(f"Data Matrix creation error: {e}")
            return None

    def add_datamatrix_to_canvas(
        self, canvas_obj, data: str, x_mm: float, y_mm: float, size_mm: float
    ):
        """Add Data Matrix to canvas"""
        try:
            # Create Data Matrix image
            pixels_per_mm = self.print_dpi / 25.4  # Convert DPI to pixels per mm
            size_pixels = int(size_mm * pixels_per_mm)

            dm_img = self.create_datamatrix_image(data, size_pixels)
            if dm_img is None:
                return False

            canvas_obj.drawImage(
                ImageReader(dm_img), x_mm * mm, y_mm * mm,
                width=size_mm * mm, height=size_mm * mm, preserveAspectRatio=True,
            )

            self.logger.info(f"Data Matrix added at position ({x_mm}, {y_mm})")
            return True

        except Exception as e:
            self.logger.error(f"Error adding Data Matrix: {e}")
            return False

    def _Create102Label(self, c, serial_number):
        # Add serial number
        c.setFont("Helvetica-Bold", self.serialLabel_font_size)
        c.setFillColorRGB(0, 0, 0)
        c.drawString(
            self.serialLabel_x_mm * mm, self.serialLabel_y_mm * mm, serial_number
        )

        # Add serial perfix number
        c.setFont("Helvetica-Bold", self.powerLabels_font_size)
        c.setFillColorRGB(0, 0, 0)
        c.drawString(
            self.serial_number_prefix_x_mm * mm,
            self.serial_number_prefix_y_mm * mm,
            "Ser.No.",
        )

        # Add type label
        c.setFont("Helvetica-Bold", self.typeLabel_font_size)
        c.drawString(
            self.typeLabel_x_mm * mm, self.typeLabel_y_mm * mm, "Type RADIACODE-102"
        )

        # Add FCC label
        c.setFont("Helvetica-Bold", self.powerLabels_font_size)
        c.drawString(
            self.fccLabel_x_mm * mm, self.fccLabel_y_mm * mm, "FCC ID: 2BDDP-102"
        )

        # Add power labels
        c.drawString(self.powerULabel_x_mm * mm, self.powerULabel_y_mm * mm, "5.0 V")
        c.drawString(self.powerILabel_x_mm * mm, self.powerILabel_y_mm * mm, "3.7 V")
        c.drawString(self.powerALabel_x_mm * mm, self.powerALabel_y_mm * mm, "0.5 A")
        c.drawString(self.powerWLabel_x_mm * mm, self.powerWLabel_y_mm * mm, "2.5 W")
        c.drawString(
            self.powermAhLabel_x_mm * mm, self.powermAhLabel_y_mm * mm, "1000 mAh"
        )
        c.drawString(self.powerWhLabel_x_mm * mm, self.powerWhLabel_y_mm * mm, "3.7 Wh")

    def _Create103Label(self, c, serial_number):
        # Add serial number
        c.setFont("Helvetica-Bold", self.serialLabel_font_size)
        c.setFillColorRGB(0, 0, 0)
        c.drawString(
            self.serialLabel_x_mm * mm, self.serialLabel_y_mm * mm, serial_number
        )

        # Add serial perfix number
        c.setFont("Helvetica-Bold", self.powerLabels_font_size)
        c.setFillColorRGB(0, 0, 0)
        c.drawString(
            self.serial_number_prefix_x_mm * mm,
            self.serial_number_prefix_y_mm * mm,
            "Ser.No.",
        )

        # Add type label
        c.setFont("Helvetica-Bold", self.typeLabel_font_size)
        c.drawString(
            self.typeLabel_x_mm * mm, self.typeLabel_y_mm * mm, "Type RADIACODE-103"
        )

        # Add FCC label
        c.setFont("Helvetica-Bold", self.powerLabels_font_size)
        c.drawString(
            self.fccLabel_x_mm * mm, self.fccLabel_y_mm * mm, "FCC ID: 2BDDP-103"
        )

        # Add power labels
        c.drawString(self.powerULabel_x_mm * mm, self.powerULabel_y_mm * mm, "5.0 V")
        c.drawString(self.powerILabel_x_mm * mm, self.powerILabel_y_mm * mm, "3.7 V")
        c.drawString(self.powerALabel_x_mm * mm, self.powerALabel_y_mm * mm, "0.5 A")
        c.drawString(self.powerWLabel_x_mm * mm, self.powerWLabel_y_mm * mm, "2.5 W")
        c.drawString(
            self.powermAhLabel_x_mm * mm, self.powermAhLabel_y_mm * mm, "1000 mAh"
        )
        c.drawString(self.powerWhLabel_x_mm * mm, self.powerWhLabel_y_mm * mm, "3.7 Wh")
        # ...

    def _Create103GLabel(self, c, serial_number):
        """Создание этикетки для RC-103G"""
        # Add serial number
        c.setFont("Helvetica-Bold", self.serialLabel_font_size)
        c.setFillColorRGB(0, 0, 0)
        c.drawString(
            (self.serialLabel_x_mm - 1.5) * mm,
            self.serialLabel_y_mm * mm,
            serial_number,
        )

        # Add serial perfix number
        c.setFont("Helvetica-Bold", self.powerLabels_font_size)
        c.setFillColorRGB(0, 0, 0)
        c.drawString(
            (self.serial_number_prefix_x_mm - 1.5) * mm,
            self.serial_number_prefix_y_mm * mm,
            "Ser.No.",
        )

        # Add type label
        c.setFont("Helvetica-Bold", self.typeLabel_font_size)
        c.drawString(
            self.typeLabel_x_mm * mm, self.typeLabel_y_mm * mm, "Type RADIACODE-103G"
        )

        # Add FCC label
        c.setFont("Helvetica-Bold", self.powerLabels_font_size)
        c.drawString(
            self.fccLabel_x_mm * mm, self.fccLabel_y_mm * mm, "FCC ID: 2BDDP-103"
        )

        # Add power labels
        c.drawString(self.powerULabel_x_mm * mm, self.powerULabel_y_mm * mm, "5.0 V")
        c.drawString(self.powerILabel_x_mm * mm, self.powerILabel_y_mm * mm, "3.7 V")
        c.drawString(self.powerALabel_x_mm * mm, self.powerALabel_y_mm * mm, "0.5 A")
        c.drawString(self.powerWLabel_x_mm * mm, self.powerWLabel_y_mm * mm, "2.5 W")
        c.drawString(
            self.powermAhLabel_x_mm * mm, self.powermAhLabel_y_mm * mm, "1000 mAh"
        )
        c.drawString(self.powerWhLabel_x_mm * mm, self.powerWhLabel_y_mm * mm, "3.7 Wh")
        # ...

    def _Create110Label(self, c, serial_number):
        """Создание этикетки для RC-110"""
        # Add serial number
        c.setFont("Helvetica-Bold", self.serialLabel_font_size)
        c.setFillColorRGB(0, 0, 0)
        c.drawString(
            self.serialLabel_x_mm * mm, self.serialLabel_y_mm * mm, serial_number
        )

        # Add serial perfix number
        c.setFont("Helvetica-Bold", self.powerLabels_font_size)
        c.setFillColorRGB(0, 0, 0)
        c.drawString(
            self.serial_number_prefix_x_mm * mm,
            self.serial_number_prefix_y_mm * mm,
            "Ser.No.",
        )

        # Add type label
        c.setFont("Helvetica-Bold", self.typeLabel_font_size)
        c.drawString(
            self.typeLabel_x_mm * mm, self.typeLabel_y_mm * mm, "Type RADIACODE-110"
        )

        # Add FCC label
        c.setFont("Helvetica-Bold", self.powerLabels_font_size)
        c.drawString(
            self.fccLabel_x_mm * mm, self.fccLabel_y_mm * mm, "FCC ID: 2BDDP-110"
        )

        # Add power labels
        c.drawString(self.powerULabel_x_mm * mm, self.powerULabel_y_mm * mm, "5.0 V")
        c.drawString(self.powerILabel_x_mm * mm, self.powerILabel_y_mm * mm, "3.7 V")
        c.drawString(self.powerALabel_x_mm * mm, self.powerALabel_y_mm * mm, "0.8 A")
        c.drawString(self.powerWLabel_x_mm * mm, self.powerWLabel_y_mm * mm, "4.0 W")
        c.drawString(
            self.powermAhLabel_x_mm * mm, self.powermAhLabel_y_mm * mm, "1500 mAh"
        )
        c.drawString(
            (self.powerWhLabel_x_mm - 0.7) * mm, self.powerWhLabel_y_mm * mm, "5.55 Wh"
        )

    def _Create410Label(self, c, serial_number):
        """Создание этикетки для RC-410"""
        c.setFont("Helvetica-Bold", self.serialLabel_font_size)
        c.setFillColorRGB(0, 0, 0)
        # "RC-"
        c.drawString((self.serialLabel_x_mm) * mm, self.serialLabel_y_mm * mm, "RC-")
        # "410-000000" с микро отступом
        c.drawString(
            (self.serialLabel_x_mm + 3.8) * mm,
            self.serialLabel_y_mm * mm,
            serial_number[3:],
        )

        # Add serial prefix number
        c.setFont("Helvetica-Bold", self.powerLabels_font_size)
        c.setFillColorRGB(0, 0, 0)
        c.drawString(
            (self.serial_number_prefix_x_mm) * mm,
            self.serial_number_prefix_y_mm * mm,
            "Ser.No.",
        )

        # Add type label
        c.setFont("Helvetica-Bold", self.typeLabel_font_size)
        c.drawString(
            self.typeLabel_x_mm * mm, self.typeLabel_y_mm * mm, "Type RADIACODE ZERO"
        )

        # Add FCC label
        c.setFont("Helvetica-Bold", self.powerLabels_font_size)
        c.drawString(
            self.fccLabel_x_mm * mm, self.fccLabel_y_mm * mm, "FCC ID: 2BDDP-ZERO"
        )

        # Add power labels (same as RC-110)
        c.drawString(self.powerULabel_x_mm * mm, self.powerULabel_y_mm * mm, "5.0 V")
        c.drawString(self.powerILabel_x_mm * mm, self.powerILabel_y_mm * mm, "3.7 V")
        c.drawString(self.powerALabel_x_mm * mm, self.powerALabel_y_mm * mm, "0.8 A")
        c.drawString(self.powerWLabel_x_mm * mm, self.powerWLabel_y_mm * mm, "4.0 W")
        c.drawString(
            self.powermAhLabel_x_mm * mm, self.powermAhLabel_y_mm * mm, "1500 mAh"
        )
        c.drawString(
            (self.powerWhLabel_x_mm - 0.7) * mm, self.powerWhLabel_y_mm * mm, "5.55 Wh"
        )

    def _validate_serial_number(self, serial_number: str) -> str:
        return serial_model(serial_number)

    def create_error_label(self, serial, reason, output_pdf):
        """Отдельная служебная этикетка без фона изделия и DataMatrix."""
        layout = self.error_layout
        center = layout.get("center_x_mm", 25.5) * mm
        font = "Helvetica-Bold"
        page = canvas.Canvas(output_pdf, pagesize=(51 * mm, 25 * mm))

        def line(text, y, size):
            page.setFont(font, size)
            page.drawCentredString(center, (25 - y) * mm, text)

        prefix = "Этикетка уже печаталась: "
        if reason.startswith(prefix):
            title = "LABEL ALREADY PRINTED"
            message = reason.removeprefix(prefix)
        else:
            title = "CHECK FAILED"
            fields = {
                "тесты": "tests",
                "калибровка": "calibration",
                "время программирования": "programming time",
                "время калибровки": "calibration time",
            }
            message = ", ".join(fields[item] for item in reason.split(", ")).capitalize()
        line(title, layout.get("title_y_mm", 6), 8)
        line(serial, layout.get("serial_y_mm", 12), 12)
        y = layout.get("reason_y_mm", 17)
        lines = [""]
        for word in message.split():
            candidate = (lines[-1] + " " + word).strip()
            if pdfmetrics.stringWidth(candidate, font, 6) > 47 * mm:
                lines.append(word)
            else:
                lines[-1] = candidate
        for index, text in enumerate(lines):
            line(text, y + index * layout.get("line_spacing_mm", 4), 6)
        page.save()

    def create_label(
        self,
        serial_number: str,
        template_pdf: str,
        output_pdf: str = None,
        add_datamatrix=True,
    ):
        """Create label with serial number and Data Matrix"""
        if output_pdf is None:
            output_pdf = self.temp_filename

        self.logger.info(f"Creating label: {serial_number}")

        # Remove existing file
        if os.path.exists(output_pdf):
            try:
                os.remove(output_pdf)
            except Exception as e:
                self.logger.error(f"Could not delete file {output_pdf}: {e}")

        # Template dimensions
        template_width = 51 * mm
        template_height = 25 * mm

        # Validate serial number and get device type
        try:
            device_type = self._validate_serial_number(serial_number)
        except ValueError as e:
            self.logger.error(str(e))
            return False

        # Create PDF in memory
        packet = io.BytesIO()
        c = canvas.Canvas(packet, pagesize=(template_width, template_height))

        # Select label creation function based on device type
        try:
            if device_type == "RC-102":
                self._Create102Label(c, serial_number)
            elif device_type == "RC-103":
                self._Create103Label(c, serial_number)
            elif device_type == "RC-103G":
                self._Create103GLabel(c, serial_number)
            elif device_type == "RC-110":
                self._Create110Label(c, serial_number)
            elif device_type == "RC-410":
                self._Create410Label(c, serial_number)
        except Exception as e:
            self.logger.error(f"Error creating label for {device_type}: {e}")
            return False

        # Add Data Matrix
        if add_datamatrix:
            if self.add_datamatrix_to_canvas(
                c, serial_number, self.dm_x_mm, self.dm_y_mm, self.dm_size_mm
            ):
                self.logger.info("Data Matrix added to label")
            else:
                self.logger.warning("Data Matrix not created")

        c.save()
        packet.seek(0)

        # Merge with template
        try:
            new_pdf = PdfReader(packet)
            template = PdfReader(template_pdf)
            page = template.pages[0]
            page.merge_page(new_pdf.pages[0])

            writer = PdfWriter()
            writer.add_page(page)
            with open(output_pdf, "wb") as f:
                writer.write(f)

            self.logger.info(f"Label created: {output_pdf}")
            return True
        except Exception as e:
            self.logger.error(f"Label creation error: {e}")
            return False

    def pdf_to_image(self, pdf_path: str, dpi_x=None, dpi_y=None):
        """Растрировать первую страницу в физической сетке принтера."""
        dpi_x = self.print_dpi if dpi_x is None else dpi_x
        dpi_y = dpi_x if dpi_y is None else dpi_y
        if dpi_x <= 0 or dpi_y <= 0:
            raise ValueError("Драйвер вернул недопустимое разрешение")
        with fitz.open(pdf_path) as document:
            pixmap = document[0].get_pixmap(
                matrix=fitz.Matrix(dpi_x / 72, dpi_y / 72),
                colorspace=fitz.csGRAY, alpha=False,
            )
            image = Image.frombytes("L", (pixmap.width, pixmap.height), pixmap.samples)
        return image.convert("1", dither=Image.Dither.NONE)

    def _print_gdi(self, pdf_path, printer_name):
        started = perf_counter()
        dc = win32ui.CreateDC()
        dc.CreatePrinterDC(printer_name)
        try:
            dpi_x = dc.GetDeviceCaps(win32con.LOGPIXELSX)
            dpi_y = dc.GetDeviceCaps(win32con.LOGPIXELSY)
            image = self.pdf_to_image(pdf_path, dpi_x, dpi_y)
            ink = ImageOps.invert(image.convert("L")).getbbox()
            if ink is None:
                raise ValueError("На этикетке нет печатаемого изображения")

            # PDF begins at the sheet corner, the DC at the printable corner.
            x = dc.GetDeviceCaps(win32con.PHYSICALOFFSETX)
            y = dc.GetDeviceCaps(win32con.PHYSICALOFFSETY)
            width = dc.GetDeviceCaps(win32con.HORZRES)
            height = dc.GetDeviceCaps(win32con.VERTRES)
            left, top, right, bottom = ink
            if left - x < 0 or top - y < 0 or right - x > width or bottom - y > height:
                raise ValueError("Макет выходит за печатную область драйвера")

            # Сдвиг всего изображения, мм: компенсирует смещение стикера в ленте.
            # Ушедшая за край часть обрезается, печать не отменяется.
            piece = image.crop(ink)
            shift_x = left - x + round(self.print_offset_x * dpi_x / 25.4)
            shift_y = top - y + round(self.print_offset_y * dpi_y / 25.4)
            cut_left, cut_top = max(0, -shift_x), max(0, -shift_y)
            cut_right = min(piece.width, width - shift_x)
            cut_bottom = min(piece.height, height - shift_y)
            if cut_left >= cut_right or cut_top >= cut_bottom:
                raise ValueError("Сдвиг выводит изображение за печатную область")
            piece = piece.crop((cut_left, cut_top, cut_right, cut_bottom))
            target = (shift_x + cut_left, shift_y + cut_top, shift_x + cut_right, shift_y + cut_bottom)

            dib = ImageWin.Dib(piece)
            dc.StartDoc(os.path.basename(pdf_path))
            try:
                dc.StartPage()
                dib.draw(ImageWin.HDC(dc.GetSafeHdc()), target)
                dc.EndPage()
                dc.EndDoc()
            except Exception:
                dc.AbortDoc()
                raise
            self.logger.info(f"GDI: задание передано в {printer_name} за {perf_counter() - started:.3f} с")
            return True
        finally:
            dc.DeleteDC()

    def print_label(
        self, pdf_path: str = None, printer_name: str = None, scale: float = None
    ):
        """Отправить PDF выбранным в конфигурации способом."""
        if pdf_path is None:
            pdf_path = self.temp_filename
        if printer_name is None:
            printer_name = self.printer_name

        try:
            if self.print_method == "gdi":
                return self._print_gdi(pdf_path, printer_name)

            full_pdf_path = os.path.abspath(pdf_path)
            acrobat_path = self.acrobat_path

            # Direct call without PowerShell
            cmd = [acrobat_path, "/t", full_pdf_path, printer_name]

            self.logger.info(f"Running command: {' '.join(cmd)}")

            # Use Popen to control the process
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

            # Wait for printing to complete (give it time to send to printer)
            import time

            time.sleep(7)  # Wait 5 seconds for printing to start

            # Force terminate the Acrobat process
            try:
                if proc.poll() is None:  # Process still running
                    self.logger.info("Terminating Acrobat process...")
                    proc.terminate()

                    # Wait a bit for graceful termination
                    time.sleep(1)

                    # If still running, force kill
                    if proc.poll() is None:
                        self.logger.info("Force killing Acrobat process...")
                        proc.kill()

                    proc.wait()  # Wait for process to fully terminate

                self.logger.info(f"Acrobat process ended with code: {proc.returncode}")

            except Exception as term_error:
                self.logger.warning(f"Error terminating process: {term_error}")

            self.logger.info("Print command completed and Acrobat closed")
            return True

        except Exception as e:
            self.logger.error(f"Printing error: {e}")
            return False

    def create_and_print_label(
        self,
        serial_number: str,
        template_pdf: str,
        output_pdf: str = None,
        add_datamatrix=True,
        print_after_create=True,
        printer_name: str = None,
        scale: float = None,
    ):
        """Create and print label with Data Matrix and save to database"""
        if output_pdf is None:
            output_pdf = self.temp_filename

        self.logger.info(f"Processing label: {serial_number}")

        try:
            # Create label
            if not self.create_label(
                serial_number, template_pdf, output_pdf, add_datamatrix
            ):
                raise Exception("Label creation error")

            # Print if needed
            if print_after_create:
                if self.print_label(output_pdf, printer_name, scale):  # print_label
                    self.logger.info(
                        f"Label {serial_number} printed and saved to database"
                    )
                    return True
                else:
                    self.logger.error(f"Printing error for {serial_number}")
                    return False
            else:
                self.logger.info(f"Label {serial_number} created and saved to database")
                return True

        except Exception as e:
            self.logger.error(f"Processing error for {serial_number}: {e}")
            return False


# Simple test
if __name__ == "__main__":
    printer = LabelPrinter()

    # Test Data Matrix
    print("Testing Data Matrix...")

    # Create and print label (test without actual printing)
    result = printer.create_and_print_label(
        "RC-103G-000000",
        "template51x25.pdf",
        output_pdf="web_label.pdf",
        print_after_create=True,  # Don't print, just create PDF
        add_datamatrix=True,
    )

    print(f"Result: {result}")
