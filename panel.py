from datetime import datetime
import sqlite3
from pathlib import Path
from PySide6.QtCore import Qt, Signal, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QWidget, QLabel, QPushButton, QFrame, QVBoxLayout,
    QHBoxLayout, QStackedWidget, QDialog, QCheckBox, QTableWidget, QTableWidgetItem,
    QHeaderView, QAbstractItemView)
from artwork import Illustration
from device_serial import MODELS
from version import build_label

STYLE = """
QWidget {background:#faf9f6;color:#15201f;font: 15px "Segoe UI","DejaVu Sans";}
QLabel {background:transparent;}
QPushButton {background:#fffdfa;border:1px solid #c5cbca;border-radius:7px;padding:8px 14px;}
QPushButton:hover {background:#edf1f3;}
QPushButton:disabled {color:#73807d;}
QPushButton:checked {background:#284dcf;color:white;border-color:#284dcf;}
QFrame#card {background:white;border:1px solid #c9cfcb;border-radius:12px;}
QLabel#serial {background:#f5f5f2;border-radius:8px;padding:10px;font: bold 32px "Consolas","DejaVu Sans Mono";}
QTableWidget {background:white;border:0;gridline-color:#e4e6e3;}
QHeaderView::section {background:#eeefeb;border:0;padding:5px;font-weight:bold;}
"""
COMMAND = {
    "NOTICE":"Служебная этикетка. Отключите прибор",
    "SKIPPED":"Прибор пропущен. Отключите прибор",
    "CHECKING":"Проверка… Оставьте прибор подключённым",
    "PRINTING":"Печать… Оставьте прибор подключённым",
    "DONE":"Отключите прибор", "SWAPPED":"Этикетка не для этого прибора. Не клеить",
    "ALREADY_PRINTED":"Этот прибор уже печатался. Отключите прибор или нажмите «Напечатать ещё раз»",
    "REJECTED":"Проверка не пройдена. Отключите прибор",
    "WRONG_MODEL":"Другая модель. Отключите прибор",
    "MULTIPLE":"Подключено несколько приборов. Оставьте один",
}
FAULTS = ("NOTICE", "REJECTED", "WRONG_MODEL", "MULTIPLE", "SWAPPED")
RED_CARD = "QFrame#card {background:#fbeceb;border-color:#d27a82;}"
# Строки «Печати за сегодня»: первая печать зелёная, перепечатка жёлтая.
ROW_COLORS = {"Ошибка":"#fbeceb", "Печать":"#e3f4e6", "Перепечатка":"#fdf0c8"}
CENTER = Qt.AlignmentFlag.AlignCenter

class Journal:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.path) as db:
            db.execute("CREATE TABLE IF NOT EXISTS prints (stamp TEXT, serial TEXT, operation TEXT)")
            db.execute("CREATE INDEX IF NOT EXISTS prints_serial ON prints (serial)")

    def add(self, serial, operation):
        with sqlite3.connect(self.path) as db:
            db.execute("INSERT INTO prints VALUES (?, ?, ?)", (datetime.now().isoformat(), serial, operation))

    def last(self, serial):
        """Когда этикетка этого прибора печаталась последний раз, или None."""
        with sqlite3.connect(self.path) as db:
            row = db.execute("SELECT max(stamp) FROM prints WHERE serial=? AND operation != 'Ошибка'", (serial,)).fetchone()
        if not row or not row[0]:
            return None
        return datetime.fromisoformat(row[0]).strftime("%d.%m.%Y %H:%M")

    def today(self):
        day = datetime.now().date().isoformat()
        with sqlite3.connect(self.path) as db:
            return db.execute("SELECT substr(stamp,12,8),serial,operation FROM prints WHERE substr(stamp,1,10)=? ORDER BY stamp DESC,rowid DESC",(day,)).fetchall()


class Panel(QWidget):
    selectModel = Signal(str)
    resetModel = Signal()
    reprint = Signal(str)
    resumeRequested = Signal(str)
    checksChanged = Signal(bool)
    physicalChanged = Signal(bool)
    diagnosis = Signal()
    printerSettings = Signal()

    def __init__(self, journal, models=MODELS):
        super().__init__()
        self.journal = journal
        self.setWindowTitle("Radiacode / LabelPrinter")
        self.setStyleSheet(STYLE)
        self.resize(1160, 670)
        self.root = QVBoxLayout(self)
        self.root.setContentsMargins(24,16,24,16)
        self.root.setSpacing(12)
        top = QHBoxLayout()
        top.addWidget(QLabel('<span style="font-size:27px"><b>Radiacode</b> <b style="color:#2752cb">/</b> LabelPrinter</span>'))
        top.addStretch()
        settings = QPushButton("⚙  Настройки")
        top.addWidget(settings)
        self.root.addLayout(top)
        row = QHBoxLayout()
        row.addWidget(QLabel("Модель прибора"))
        self.buttons = {}
        for model in models:
            b = QPushButton(model)
            b.setCheckable(True)
            b.clicked.connect(lambda _, m=model: self.selectModel.emit(m))
            row.addWidget(b)
            self.buttons[model] = b
        row.addStretch()
        self.status = QLabel()
        row.addWidget(self.status)
        self.root.addLayout(row)
        self.warning = QLabel()
        self.warning.setStyleSheet("background:#a62b38;color:white;padding:6px;")
        self.root.addWidget(self.warning)
        self.banner = QLabel(alignment=CENTER)
        self.banner.setTextFormat(Qt.TextFormat.PlainText)
        self.banner.setWordWrap(True)
        self.root.addWidget(self.banner)
        self.pages = QStackedWidget()
        self.root.addWidget(self.pages, 1)
        pair = QWidget()
        cards = QHBoxLayout(pair)
        cards.setContentsMargins(0,0,0,0)
        self.cards, self.numbers, self.pictures = [], [], []
        for title, kind in [("Прибор","device"),("Напечатанная этикетка","roll")]:
            card = QFrame(objectName="card")
            layout = QVBoxLayout(card)
            layout.setContentsMargins(16,12,16,8)
            header = QLabel(title)
            header.setStyleSheet("font-size:20px;font-weight:bold")
            layout.addWidget(header)
            number = QLabel(alignment=CENTER,objectName="serial")
            layout.addWidget(number)
            picture = Illustration(kind)
            layout.addWidget(picture,1)
            cards.addWidget(card,1)
            self.cards.append(card)
            self.numbers.append(number)
            self.pictures.append(picture)
        self.pages.addWidget(pair)
        self.middle = QFrame(objectName="middle")
        mid = QVBoxLayout(self.middle)
        self.plug = Illustration("plug")
        mid.addWidget(self.plug,1)
        self.title = QLabel(alignment=CENTER)
        self.title.setStyleSheet("font-size:34px;font-weight:bold")
        mid.addWidget(self.title)
        self.completedDevice = Illustration("device")
        self.completedDevice.setFixedHeight(68)
        mid.addWidget(self.completedDevice)
        self.last = QLabel(alignment=CENTER)
        self.last.setStyleSheet("font-size:23px;font-weight:bold")
        mid.addWidget(self.last)
        mid.addStretch()
        self.pages.addWidget(self.middle)
        self.feedback = QLabel()
        self.feedback.setTextFormat(Qt.TextFormat.PlainText)
        self.feedback.setWordWrap(True)
        self.root.addWidget(self.feedback)
        foot = QHBoxLayout()
        self.history = QPushButton()
        self.history.setCheckable(True)
        foot.addWidget(self.history)
        foot.addStretch()
        self.reset = QPushButton("Сбросить выбор модели")
        self.again = QPushButton("Перепечатать")
        self.diag = QPushButton("Диагностика")
        foot.addWidget(self.reset)
        foot.addWidget(self.diag)
        self.resume = QPushButton()
        self.resume.clicked.connect(lambda: self.resumeRequested.emit(self.held_serial))
        foot.addWidget(self.resume)
        foot.addWidget(self.again)
        self.root.addLayout(foot)
        self.table = QTableWidget(0,3)
        self.table.setHorizontalHeaderLabels(["Время","Серийный номер","Операция"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setMaximumHeight(160)
        self.table.hide()
        self.root.addWidget(self.table)
        self.history.toggled.connect(self.toggle_history)
        self.reset.clicked.connect(self.resetModel)
        self.again.clicked.connect(lambda: self.reprint.emit(self.serial))
        self.diag.clicked.connect(self.diagnosis)
        self.dialog = QDialog(self)
        self.dialog.setWindowTitle("Служебное окно")
        form = QVBoxLayout(self.dialog)
        self.checks = QCheckBox("Проверки устройства")
        self.physical = QCheckBox("Физическая печать")
        for control in (self.checks,self.physical):
            form.addWidget(control)
        self.configure = QPushButton("Настройки принтера")
        form.addWidget(self.configure)
        self.about = QLabel(build_label())
        self.about.setStyleSheet("color:#5b6664;font-size:13px;margin-top:8px;")
        form.addWidget(self.about)
        self.configure.clicked.connect(self.printerSettings)
        self.checks.toggled.connect(self.checksChanged)
        self.physical.toggled.connect(self.physicalChanged)
        settings.clicked.connect(self.dialog.show)
        self.refresh()
        self.refreshTimer = QTimer(self)
        self.refreshTimer.timeout.connect(self.refresh)
        self.refreshTimer.start(60000)
        self.render(("SELECT_MODEL",None,None,None,"",True,True))

    def toggle_history(self, opened):
        self.table.setVisible(opened)
        self.refresh()

    def refresh(self):
        rows = self.journal.today()
        self.history.setText(f"Печати за сегодня · {len(rows)}  {'⌃' if self.history.isChecked() else '⌄'}")
        if self.history.isChecked():
            self.table.setRowCount(len(rows))
            for i, row in enumerate(rows):
                color = QColor(ROW_COLORS.get(row[2], "white"))
                for j, value in enumerate(row):
                    item = QTableWidgetItem(value)
                    item.setBackground(color)
                    self.table.setItem(i,j,item)

    def render(self, view):
        state, model, current, printed, detail, checks, physical, *extra = view
        held = extra[0] if extra else None
        self.held_serial = held
        duplicate = len(extra) > 1 and extra[1]
        state = getattr(state,"name",state)
        count = current.count if current is not None else None
        self.serial = current.serial if current is not None else None
        idle = state in ("SELECT_MODEL","CONNECT")
        done = state == "DONE"
        repeat = state == "ALREADY_PRINTED"
        notice = state == "NOTICE"
        # Прибор подключён, а модель не выбрана: не молчим, просим выбрать.
        unselected = state == "SELECT_MODEL" and bool(count)
        match = bool(printed and count == 1 and self.serial == printed)
        for name,b in self.buttons.items():
            b.setEnabled(idle)
            b.setChecked(name == model)
        self.status.setText({None:"Ожидание прибора",0:"●  Прибор отключён",1:"●  Подключён один прибор"}.get(count,f"Подключено: {count}"))
        for box, value in ((self.checks, checks),(self.physical, physical)):
            box.blockSignals(True)
            box.setChecked(value)
            box.blockSignals(False)
        warnings = []
        if not checks:
            warnings.append("Проверки устройства выключены")
        if not physical:
            warnings.append("Только PDF · физическая печать выключена")
        self.warning.setText("   /   ".join(warnings))
        self.warning.setVisible(bool(warnings))
        # Станция пишет "Ошибка …" при сбое чтения, создания PDF или печати: прибор тут ни при чём.
        station_fault = state == "REJECTED" and detail.startswith("Ошибка")
        command = COMMAND.get(state,"Требуется проверка станции")
        if station_fault:
            command = "Этикетка не напечатана. Отключите прибор и подключите снова"
        if held:
            detail = f"{held} · {detail}"
            command = "Печать заблокирована. Подтвердите отказ"
            if repeat:
                command = "Этот прибор уже печатался. Повторите печать или пропустите"
            elif station_fault:
                command = "Ошибка станции. Проверьте очередь печати и подтвердите"
            command = f"{held} · {command}"
        if notice and not physical:
            command = "Служебная этикетка сохранена в PDF. Отключите прибор"
        if unselected:
            command = "Выберите модель прибора — без неё печать не начнётся"
        color = {"DONE":"#168345","CHECKING":"#f2c34c","PRINTING":"#f2c34c"}.get(state,"#a5303d")
        ink = "#29230f" if state in ("CHECKING","PRINTING") else "white"
        self.banner.setStyleSheet(f"background:{color};color:{ink};font-size:24px;font-weight:bold;border-radius:6px;padding:12px;")
        self.banner.setText(command)
        self.banner.setVisible(not idle or unselected)
        self.pages.setCurrentIndex(int(idle or done))
        self.title.setText("Отключите прибор" if done else "Подключите один прибор" if model else "Выберите модель")
        self.middle.setStyleSheet("QFrame#middle {background:#ecf8ed;border-radius:12px;}" if done else "")
        self.plug.kind = "unplug" if done else "plug"
        self.plug.animate(done)
        self.plug.update()
        self.last.setText(printed or self.serial or "")
        self.last.setVisible(done)
        self.completedDevice.setVisible(done)
        self.resume.setVisible(bool(held))
        self.resume.setText("Пропустить и продолжить" if repeat else "Подтвердить и продолжить")
        self.reset.setVisible(bool(model) and not held and state not in ("CHECKING","PRINTING","SWAPPED"))
        self.cards[0].setStyleSheet(RED_CARD if state in FAULTS else "")
        self.cards[1].setStyleSheet(RED_CARD if state == "SWAPPED" else "")
        self.numbers[0].setText(self.serial or "—")
        # При «уже печатался» новой этикетки ещё нет.
        label = None if repeat else printed
        self.numbers[1].setText(label or "—")
        self.pictures[1].serial = label or ""
        self.pictures[1].update()
        self.pictures[1].animate(state == "PRINTING" and physical)
        self.feedback.setText(detail)
        self.feedback.setVisible(bool(detail))
        repeat = repeat or (notice and duplicate)
        self.again.setText("Напечатать ещё раз" if repeat else "Перепечатать")
        self.again.setVisible(done or repeat)
        self.again.setEnabled(match)
        rejected = state == "REJECTED" or (notice and not duplicate)
        self.diag.setVisible(rejected and not station_fault and bool(self.serial) and (not held or self.serial == held))
