from math import sin, cos, pi
from xml.sax.saxutils import escape
from PySide6.QtCore import QByteArray, QRectF, QTimer
from PySide6.QtGui import QPainter
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QWidget


class Illustration(QWidget):
    """Vector illustrations in logical coordinates, independent of display DPI."""
    def __init__(self, kind):
        super().__init__()
        self.kind = kind
        self.frame = 0
        self.serial = ""
        self.timer = QTimer(self)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self.advance)
        self.setMinimumHeight(66)
        self.renderer = QSvgRenderer(self)

    def advance(self):
        self.frame = (self.frame + 1) % 60
        self.update()

    def animate(self, enabled):
        if enabled and not self.timer.isActive():
            self.timer.start()
        elif not enabled and self.timer.isActive():
            self.timer.stop()
            self.frame = 0
            self.update()

    def paintEvent(self, event):
        phase = self.frame / 60
        if self.kind == "device":
            body = ('<rect x="26" y="34" width="247" height="78" rx="18"/>'
                    '<rect x="33" y="40" width="232" height="65" rx="12"/>'
                    '<rect x="52" y="53" width="100" height="37" rx="4"/>'
                    '<circle cx="185" cy="72" r="13"/><path d="M212 62v20m7-20v20m7-20v20"/>')
        elif self.kind == "roll":
            width = 126 + (min(42, self.frame * 2) if self.timer.isActive() else 42)
            caption = (f'<text x="{230-width}" y="94" fill="#203433" stroke="none" font-family="monospace" font-size="12">{escape(self.serial)}</text>'
                       if self.serial and not self.timer.isActive() else f'<path d="M{234-width} 81h65m-65 9h43"/>')
            spin = 216 + 10 * sin(phase * 2 * pi)
            body = (f'<path fill="#fffdf8" d="M169 50v46c0 20 85 20 85 0V50"/>'
                    f'<ellipse cx="211.5" cy="50" rx="42.5" ry="12"/><ellipse cx="212" cy="50" rx="13" ry="4"/>'
                    f'<path d="M{spin:.1f} 39l4 4"/>'
                    f'<rect x="{222-width}" y="67" width="{width}" height="43" rx="6" fill="#fffdf8"/>'
                    f'{caption}')
        else:
            gap = int(10 * (1 - cos(2*pi*phase))) if self.kind == "unplug" else 0
            body = (f'<g transform="translate({-gap} 0)"><path d="M24 71h47"/>'
                    '<rect x="71" y="51" width="70" height="40" rx="7"/><path d="M141 57h35v28h-35"/>'
                    '<path d="M152 65v4m10-4v4M83 71h37m-12-5 12 5-12 5"/></g>')
            if self.kind == "unplug":
                body += f'<g transform="translate({gap} 0)"><rect x="188" y="50" width="58" height="42" rx="8"/><path d="M246 71h40m-89-6h20v12h-20z"/></g>'
        svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 145"><g fill="none" stroke="#203433" stroke-width="2.7" stroke-linecap="round" stroke-linejoin="round">{body}</g></svg>'
        self.renderer.load(QByteArray(svg.encode()))
        w = min(self.width(), self.height()*300/145, 470)
        h = w*145/300
        painter = QPainter(self)
        self.renderer.render(painter, QRectF((self.width()-w)/2,(self.height()-h)/2,w,h))
        painter.end()
