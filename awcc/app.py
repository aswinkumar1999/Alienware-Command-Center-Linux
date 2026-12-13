# SPDX-License-Identifier: GPL-3.0-or-later
"""Tray icon and main window."""

from __future__ import annotations

import colorsys
import copy
import fcntl
import json
import math
import os
import signal
import sys
import threading
import time
import traceback

from PyQt5.QtCore import QObject, QPointF, QProcess, QRectF, Qt, QTimer, pyqtSignal, pyqtSlot
from PyQt5.QtGui import (
    QColor, QConicalGradient, QFont, QIcon, QLinearGradient, QPainter, QPainterPath, QPen,
    QPixmap, QRadialGradient,
)
from PyQt5.QtNetwork import QLocalServer, QLocalSocket
from PyQt5.QtWidgets import (
    QActionGroup, QApplication, QButtonGroup, QCheckBox, QComboBox,
    QFileDialog, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMenu, QProgressBar, QPushButton,
    QScrollArea, QSlider, QStackedWidget, QSystemTrayIcon, QVBoxLayout, QWidget,
)

from . import config as cfg
from . import devices, hidraw, layout, lighting, stage, system

APP_NAME = "Alienware Command Center"
RUNTIME = hidraw.runtime_dir()
SOCKET = os.path.join(RUNTIME, f"awcc-{os.getuid()}.sock")
INSTANCE_LOCK = os.path.join(RUNTIME, f"awcc-{os.getuid()}.instance")
LAUNCHER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "awcc")
AUTOSTART = os.path.join(
    os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
    "autostart", "awcc.desktop",
)
ACCENT = "#00c8ff"

STYLE = """
QWidget { background: #0b0e13; color: #d7dde5; font-size: 10.5pt; }
QWidget#sidebar { background: #080a0e; border-right: 1px solid #1a2029; }
QWidget#card, QWidget#inspector { background: #11161d; border: 1px solid #1d2530; border-radius: 14px; }
QWidget#card QLabel, QWidget#inspector QLabel, QWidget#card QCheckBox, QWidget#inspector QCheckBox { background: transparent; }
QWidget#stagecard { background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #0d1219, stop:1 #080a0e);
                    border: 1px solid #1d2530; border-radius: 14px; }
QPushButton#nav { text-align: left; padding: 11px 16px; border: none; border-radius: 10px;
                  background: transparent; color: #8b95a3; font-size: 11pt; }
QPushButton#nav:hover { background: #121820; color: #d7dde5; }
QPushButton#nav:checked { background: #10222b; color: #ffffff; border-left: 3px solid #00c8ff; }
QPushButton, QComboBox { background: #1a2029; border: 1px solid #2b3440; border-radius: 8px; padding: 6px 14px; }
QPushButton:hover, QComboBox:hover { border-color: #00c8ff; }
QPushButton:checked { background: #00566e; border-color: #00c8ff; color: #ffffff; }
QPushButton#segment { border-radius: 0; padding: 7px 8px; }
QPushButton#segment[first="true"] { border-top-left-radius: 8px; border-bottom-left-radius: 8px; }
QPushButton#segment[last="true"] { border-top-right-radius: 8px; border-bottom-right-radius: 8px; }
QPushButton#profile { padding: 14px 10px; border-radius: 12px; font-size: 10.5pt; }
QComboBox::drop-down { border: none; width: 26px; }
QComboBox QAbstractItemView { background: #1a2029; border: 1px solid #2b3440; selection-background-color: #00566e; outline: none; }
QSlider { background: transparent; }
QSlider::groove:horizontal { height: 4px; background: #2b3440; border-radius: 2px; }
QSlider::sub-page:horizontal { background: #00c8ff; border-radius: 2px; }
QSlider::handle:horizontal { width: 16px; margin: -6px 0; border-radius: 8px; background: #ffffff; }
QSlider::handle:horizontal:disabled { background: #4a5462; }
QSlider::sub-page:horizontal:disabled { background: #2b3440; }
QCheckBox::indicator, QMenu::indicator { width: 15px; height: 15px; border: 1px solid #4a5462; border-radius: 4px; background: #1a2029; }
QCheckBox::indicator:checked, QMenu::indicator:checked { background: #00c8ff; border-color: #00c8ff; }
QMenu::indicator { margin-left: 6px; }
QProgressBar { background: #1a2029; border: none; border-radius: 3px; max-height: 6px; }
QProgressBar::chunk { background: #00c8ff; border-radius: 3px; }
QLineEdit { background: #1a2029; border: 1px solid #2b3440; border-radius: 8px; padding: 5px 10px;
            selection-background-color: #00566e; }
QLineEdit:focus { border-color: #00c8ff; }
QScrollArea, QScrollArea > QWidget > QWidget#scrolled { background: transparent; border: none; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: #2b3440; border-radius: 3px; min-height: 30px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QLabel#title { font-size: 17pt; font-weight: 600; color: #ffffff; }
QLabel#brand { font-size: 10pt; font-weight: 600; color: #ffffff; letter-spacing: 1px; }
QLabel#heading { font-size: 12.5pt; font-weight: 600; color: #ffffff; }
QLabel#caption { color: #00c8ff; font-size: 8.5pt; font-weight: 600; letter-spacing: 1px; }
QLabel#muted { color: #8b95a3; }
QLabel#error { color: #ff6b6b; }
QMenu { background: #1a2029; border: 1px solid #2b3440; padding: 4px; }
QMenu::item { padding: 6px 18px; border-radius: 6px; }
QMenu::item:selected { background: #00566e; }
QToolTip { background: #1a2029; color: #d7dde5; border: 1px solid #2b3440; }
"""


_HEAD: list = []


def alien_head() -> QPainterPath | None:
    """The alien head outline from this laptop's imported model data, if there is one."""
    if not _HEAD:
        path = None
        try:
            with open(os.path.join(devices.DIR, "model.json")) as handle:
                shapes = json.load(handle)["chassis"]["shapes"]
            shape = next(s for s in shapes if s["view"] == "Back" and len(s["leds"]) == 1)
            path = stage.parse_path(shape["path"], shape["rect"])
            _HEAD.append((path, shape))
        except (OSError, ValueError, KeyError, StopIteration, TypeError):
            _HEAD.append((None, None))
    return _HEAD[0][0]


def install_logo() -> None:
    """Use the imported outline for the launcher icon too (kept in the user's own icon folder)."""
    alien_head()
    shape = _HEAD[0][1]
    target = os.path.expanduser("~/.local/share/icons/hicolor/scalable/apps/awcc.svg")
    if shape is None or not os.path.isfile(target) or os.path.islink(target):
        return
    try:
        with open(target) as handle:
            if 'rx="14" fill="#0e1116"' not in handle.read():
                return  # not the icon this app installed: leave the user's own alone
        left, top, width, height = shape["rect"]
        if not height:
            return
    except (OSError, TypeError, ValueError):
        return
    scale = 46 / height
    data = shape["path"].strip()
    data = data[2:] if data[:2] in ("F0", "F1") else data
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">\n'
           f'  <rect width="64" height="64" rx="14" fill="#0e1116"/>\n'
           f'  <g transform="translate({32 - width * scale / 2:.3f} 9) scale({scale:.5f}) '
           f'translate({-left} {-top})">\n    <path fill="#00c8ff" d="{data}"/>\n  </g>\n</svg>\n')
    try:
        with open(target) as handle:
            if handle.read() == svg:
                return
        with open(target, "w") as handle:
            handle.write(svg)
    except OSError:
        pass


def alien_icon(color: str = ACCENT, size: int = 128) -> QIcon:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.Antialiasing)
    head = alien_head()
    if head is not None:
        bounds = head.boundingRect()
        scale = size * 0.94 / bounds.height()
        p.translate(size / 2 - bounds.center().x() * scale, size / 2 - bounds.center().y() * scale)
        p.scale(scale, scale)
        p.fillPath(head, QColor(color))
        p.end()
        return QIcon(pixmap)
    p.scale(size / 64, size / 64)
    head = QPainterPath(QPointF(32, 4))
    head.cubicTo(54, 4, 60, 22, 54, 36)
    head.cubicTo(49, 48, 40, 60, 32, 60)
    head.cubicTo(24, 60, 15, 48, 10, 36)
    head.cubicTo(4, 22, 10, 4, 32, 4)
    p.fillPath(head, QColor(color))
    p.setCompositionMode(QPainter.CompositionMode_Clear)
    for sign in (-1, 1):
        eye = QPainterPath(QPointF(32 + sign * 5, 38))
        eye.cubicTo(32 + sign * 8, 30, 32 + sign * 18, 22, 32 + sign * 21, 24)
        eye.cubicTo(32 + sign * 22, 33, 32 + sign * 12, 40, 32 + sign * 5, 38)
        p.fillPath(eye, Qt.black)
    p.end()
    return QIcon(pixmap)


def swatch(color: str, color2: str | None = None) -> QIcon:
    pixmap = QPixmap(16, 16)
    pixmap.fill(Qt.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color2 or color))
    p.drawEllipse(1, 1, 14, 14)
    p.setBrush(QColor(color))
    p.drawChord(1, 1, 14, 14, 90 * 16, 180 * 16)
    p.end()
    return QIcon(pixmap)


class Worker(QObject):
    """Applies lighting off the UI thread; only the newest request is kept."""

    finished = pyqtSignal(list, bool)  # errors, and whether that request had the lights on

    def __init__(self) -> None:
        super().__init__()
        self._pending = None
        self._guard = threading.Lock()
        self._wake = threading.Event()
        threading.Thread(target=self._run, daemon=True).start()

    def submit(self, config: dict) -> None:
        snapshot = copy.deepcopy(config)
        with self._guard:
            self._pending = snapshot
        self._wake.set()

    def _run(self) -> None:
        while True:
            self._wake.wait()
            self._wake.clear()
            with self._guard:
                config, self._pending = self._pending, None
            if config is not None:
                try:
                    errors = lighting.apply(config)
                except Exception as error:  # never let the thread die
                    errors = [f"Lights: {error}"]
                self.finished.emit(errors, bool(config.get("lights_on")))


class ColorButton(QPushButton):
    """A colour swatch; the checked one is the colour the wheel edits."""

    def __init__(self, color: str, tip: str = "") -> None:
        super().__init__()
        self.setFixedSize(54, 28)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(tip)
        self.toggled.connect(lambda _: self.set(self.color))
        self.set(color)

    def set(self, color: str) -> None:
        self.color = color
        border = "2px solid #ffffff" if self.isChecked() else "1px solid #3a4450"
        self.setStyleSheet(f"background: {color}; border: {border}; border-radius: 6px;")


class ColorWheel(QWidget):
    """Hue around the circle, saturation towards the rim."""

    moved = pyqtSignal()

    def __init__(self) -> None:
        super().__init__()
        self.hue, self.saturation, self.value = 0.0, 0.0, 1.0
        self.setMinimumHeight(120)  # shrinks on small windows
        self.setMaximumHeight(190)
        self.setCursor(Qt.CrossCursor)
        self.setStyleSheet("background: transparent;")
        self._disc = None

    def _geometry(self) -> tuple[QPointF, float]:
        radius = min(self.width(), self.height()) / 2 - 8
        return QPointF(self.width() / 2, self.height() / 2), radius

    def paintEvent(self, _event) -> None:
        center, radius = self._geometry()
        side = int(radius * 2) + 2
        if self._disc is None or self._disc.width() != side:
            self._disc = QPixmap(side, side)
            self._disc.fill(Qt.transparent)
            d = QPainter(self._disc)
            d.setRenderHint(QPainter.Antialiasing)
            middle = QPointF(side / 2, side / 2)
            hues = QConicalGradient(middle, 0)
            for step in range(13):
                hues.setColorAt(step / 12, QColor.fromHsvF((step / 12) % 1.0, 1, 1))
            white = QRadialGradient(middle, radius)
            white.setColorAt(0, QColor(255, 255, 255, 255))
            white.setColorAt(1, QColor(255, 255, 255, 0))
            d.setPen(Qt.NoPen)
            for brush in (hues, white):
                d.setBrush(brush)
                d.drawEllipse(middle, radius, radius)
            d.end()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.drawPixmap(QPointF(center.x() - side / 2, center.y() - side / 2), self._disc)
        p.setPen(QPen(QColor("#2b3440"), 1.5))
        p.setBrush(QColor(0, 0, 0, round(215 * (1 - self.value))))
        p.drawEllipse(center, radius, radius)
        angle = self.hue * 2 * math.pi
        spot = QPointF(center.x() + math.cos(angle) * radius * self.saturation,
                       center.y() - math.sin(angle) * radius * self.saturation)
        p.setPen(QPen(QColor("#0b0e13"), 4))
        p.setBrush(QColor.fromHsvF(self.hue, self.saturation, self.value))
        p.drawEllipse(spot, 8, 8)
        p.setPen(QPen(QColor("#ffffff"), 2))
        p.drawEllipse(spot, 8, 8)

    def _pick(self, event) -> None:
        center, radius = self._geometry()
        dx, dy = event.x() - center.x(), event.y() - center.y()
        self.hue = (math.atan2(-dy, dx) / (2 * math.pi)) % 1.0
        self.saturation = min(1.0, math.hypot(dx, dy) / radius)
        self.update()
        self.moved.emit()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._pick(event)

    def mouseMoveEvent(self, event) -> None:
        if event.buttons() & Qt.LeftButton:
            self._pick(event)


class ColorPicker(QWidget):
    """Colour wheel, a brightness slider and a hex field, shown in the side panel."""

    changed = pyqtSignal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setStyleSheet("background: transparent;")
        self.wheel = ColorWheel()
        self.shade = QSlider(Qt.Horizontal)
        self.shade.setRange(0, 100)
        self.shade.setToolTip("Brightness of this colour")
        self.hex = QLineEdit()
        self.hex.setMaxLength(7)
        self.hex.setFixedWidth(96)
        self.hex.setAlignment(Qt.AlignCenter)
        row = QHBoxLayout()
        row.addWidget(self.shade, 1)
        row.addWidget(self.hex)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(6)
        box.addWidget(self.wheel)
        box.addLayout(row)
        self.wheel.moved.connect(self._moved)
        self.shade.valueChanged.connect(self._moved)
        self.hex.editingFinished.connect(self._typed)

    def color(self) -> str:
        w = self.wheel
        return QColor.fromHsvF(w.hue, w.saturation, w.value).name()

    def set(self, color: str) -> None:
        if color.lower() == self.color() and self.hex.text():
            return  # keep the hue of greys and blacks where it was
        r, g, b, _ = QColor(color).getRgbF()
        hue, saturation, value = colorsys.rgb_to_hsv(r, g, b)
        w = self.wheel
        if saturation and value:
            w.hue = hue
        if value:
            w.saturation = saturation
        w.value = value
        self.shade.blockSignals(True)
        self.shade.setValue(round(value * 100))
        self.shade.blockSignals(False)
        self.hex.setText(self.color().upper())
        w.update()

    def _moved(self, *_) -> None:
        self.wheel.value = self.shade.value() / 100
        self.wheel.update()
        self.hex.setText(self.color().upper())
        self.changed.emit(self.color())

    def _typed(self) -> None:
        text = self.hex.text().strip()
        chosen = QColor(text if text.startswith("#") else "#" + text)
        if chosen.isValid():
            if chosen.name() != self.color():  # leaving the field unchanged is not an edit
                self.set(chosen.name())
                self.changed.emit(self.color())
        else:
            self.hex.setText(self.color().upper())


class CaptionButton(QPushButton):
    """Minimise / maximise / close, drawn to match the theme."""

    def __init__(self, kind: str) -> None:
        super().__init__()
        self.kind = kind
        self.setFixedSize(46, 38)
        self.setFocusPolicy(Qt.NoFocus)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        hover = self.underMouse()
        if hover:
            p.fillRect(self.rect(), QColor("#e5484d" if self.kind == "close" else "#16202a"))
        p.setPen(QPen(QColor("#ffffff" if hover else "#8b95a3"), 1.4))
        p.setBrush(Qt.NoBrush)
        c = QPointF(self.width() / 2, self.height() / 2)
        if self.kind == "minimise":
            p.drawLine(QPointF(c.x() - 5, c.y() + 4), QPointF(c.x() + 5, c.y() + 4))
        elif self.kind == "maximise":
            if self.window().isMaximized():
                p.drawRect(QRectF(c.x() - 5, c.y() - 2.5, 7.5, 7.5))
                p.drawPolyline(QPointF(c.x() - 2.5, c.y() - 2.5), QPointF(c.x() - 2.5, c.y() - 5),
                               QPointF(c.x() + 5, c.y() - 5), QPointF(c.x() + 5, c.y() + 2.5),
                               QPointF(c.x() + 2.5, c.y() + 2.5))
            else:
                p.drawRect(QRectF(c.x() - 5, c.y() - 5, 10, 10))
        else:
            p.drawLine(QPointF(c.x() - 5, c.y() - 5), QPointF(c.x() + 5, c.y() + 5))
            p.drawLine(QPointF(c.x() - 5, c.y() + 5), QPointF(c.x() + 5, c.y() - 5))

    def enterEvent(self, event) -> None:
        self.update()

    def leaveEvent(self, event) -> None:
        self.update()


class TitleBar(QWidget):
    """The window's own title bar: drag to move, double-click to maximise."""

    def __init__(self, title: str) -> None:
        super().__init__()
        self.setFixedHeight(38)
        logo = QLabel()
        logo.setPixmap(alien_icon(size=80).pixmap(80, 80))
        logo.setScaledContents(True)
        logo.setFixedSize(20, 20)
        name = QLabel(title.upper())
        name.setStyleSheet("color: #c5ced9; font-size: 8.5pt; font-weight: 600; letter-spacing: 3px;")
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 0, 0, 0)
        row.setSpacing(10)
        row.addWidget(logo)
        row.addWidget(name)
        row.addStretch()
        for widget in (logo, name):
            widget.setAttribute(Qt.WA_TransparentForMouseEvents)
            widget.setAttribute(Qt.WA_TranslucentBackground)
        for kind, slot in (("minimise", lambda: self.window().showMinimized()),
                           ("maximise", self.toggle), ("close", lambda: self.window().close())):
            button = CaptionButton(kind)
            button.clicked.connect(slot)
            row.addWidget(button)

    def toggle(self) -> None:
        window = self.window()
        window.showNormal() if window.isMaximized() else window.showMaximized()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#06080b"))
        line = QLinearGradient(0, 0, self.width(), 0)
        line.setColorAt(0.0, QColor(ACCENT))
        line.setColorAt(0.45, QColor(0, 200, 255, 40))
        line.setColorAt(1.0, QColor(0, 200, 255, 0))
        p.fillRect(QRectF(0, self.height() - 1, self.width(), 1), line)

    def mousePressEvent(self, event) -> None:
        self._pressed = event.pos() if event.button() == Qt.LeftButton else None

    def mouseMoveEvent(self, event) -> None:
        pressed = getattr(self, "_pressed", None)
        if pressed is not None and (event.pos() - pressed).manhattanLength() > 4:
            self._pressed = None
            self.window().windowHandle().startSystemMove()

    def mouseReleaseEvent(self, event) -> None:
        self._pressed = None

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.toggle()


class Grip(QWidget):
    """An invisible strip along a window edge that resizes the window."""

    CURSORS = (
        (Qt.LeftEdge, Qt.SizeHorCursor), (Qt.RightEdge, Qt.SizeHorCursor),
        (Qt.TopEdge, Qt.SizeVerCursor), (Qt.BottomEdge, Qt.SizeVerCursor),
        (Qt.LeftEdge | Qt.TopEdge, Qt.SizeFDiagCursor), (Qt.RightEdge | Qt.BottomEdge, Qt.SizeFDiagCursor),
        (Qt.RightEdge | Qt.TopEdge, Qt.SizeBDiagCursor), (Qt.LeftEdge | Qt.BottomEdge, Qt.SizeBDiagCursor),
    )

    def __init__(self, parent: QWidget, edges, cursor) -> None:
        super().__init__(parent)
        self.edges = Qt.Edges(edges)
        self.setCursor(cursor)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setStyleSheet("background: transparent;")

    def place(self, width: int, height: int, size: int = 5) -> None:
        left, right = bool(self.edges & Qt.LeftEdge), bool(self.edges & Qt.RightEdge)
        top, bottom = bool(self.edges & Qt.TopEdge), bool(self.edges & Qt.BottomEdge)
        corner = (left or right) and (top or bottom)
        reach = size * 3 if corner else size
        x = 0 if left else width - reach if right else reach * 3
        y = 0 if top else height - reach if bottom else reach * 3
        w = reach if left or right else width - reach * 6
        h = reach if top or bottom else height - reach * 6
        if top and not left and not right:
            w -= 150  # the minimise / maximise / close buttons
        elif top and right:
            x, w, h = width - 4, 4, 4
        self.setGeometry(x, y, w, h)
        self.raise_()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.window().windowHandle().startSystemResize(self.edges)


class Switch(QCheckBox):
    """A sliding on/off switch."""

    def __init__(self, text: str = "") -> None:
        super().__init__(text)
        self.setCursor(Qt.PointingHandCursor)

    def sizeHint(self):
        hint = super().sizeHint()
        hint.setWidth(hint.width() + 30)
        hint.setHeight(max(hint.height(), 24))
        return hint

    def hitButton(self, pos) -> bool:
        return self.rect().contains(pos)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        track = QRectF(0, (self.height() - 20) / 2, 38, 20)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(ACCENT if self.isChecked() else "#2b3440"))
        p.drawRoundedRect(track, 10, 10)
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(QPointF(track.left() + (28 if self.isChecked() else 10), track.center().y()), 7, 7)
        p.setPen(QColor("#d7dde5"))
        p.drawText(self.rect().adjusted(48, 0, 0, 0), Qt.AlignVCenter | Qt.AlignLeft, self.text())


class Gauge(QWidget):
    """An arc gauge with a value in the middle."""

    def __init__(self, label: str, maximum: float, unit: str) -> None:
        super().__init__()
        self.label, self.maximum, self.unit, self.value = label, maximum, unit, 0.0
        self.setMinimumSize(150, 150)

    def set_value(self, value: float) -> None:
        self.value = value
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        side = min(self.width(), self.height()) - 18
        rect = QRectF((self.width() - side) / 2, (self.height() - side) / 2, side, side)
        fraction = max(0.0, min(1.0, self.value / self.maximum))
        color = QColor(ACCENT) if fraction < 0.7 else QColor("#ffb000") if fraction < 0.88 else QColor("#ff4d4d")
        p.setPen(QPen(QColor("#1d2530"), 9, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(rect, 225 * 16, -270 * 16)
        p.setPen(QPen(color, 9, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(rect, 225 * 16, int(-270 * 16 * fraction))
        font = QFont(self.font())
        font.setPointSizeF(side / 6.5)
        font.setBold(True)
        p.setFont(font)
        p.setPen(QColor("#ffffff"))
        p.drawText(rect.adjusted(0, -side * 0.08, 0, -side * 0.08), Qt.AlignCenter, f"{self.value:.0f}{self.unit}")
        font.setPointSizeF(max(7.5, side / 15))
        font.setBold(False)
        p.setFont(font)
        p.setPen(QColor("#8b95a3"))
        p.drawText(rect.adjusted(0, side * 0.62, 0, 0), Qt.AlignHCenter | Qt.AlignTop, self.label)


class CurveEditor(QWidget):
    """Fan boost against temperature: drag the points."""

    changed = pyqtSignal()
    T_MIN, T_MAX = 40.0, 95.0

    def __init__(self, points: list) -> None:
        super().__init__()
        self.points = points  # the config's own list: [[temperature, percent], ...]
        self.temperature: float | None = None
        self._drag: int | None = None
        self.setMinimumHeight(170)
        self.setMouseTracking(True)
        self.setStyleSheet("background: transparent;")

    def _area(self) -> QRectF:
        return QRectF(34, 10, self.width() - 48, self.height() - 34)

    def _spot(self, temperature: float, percent: float) -> QPointF:
        area = self._area()
        return QPointF(area.left() + (temperature - self.T_MIN) / (self.T_MAX - self.T_MIN) * area.width(),
                       area.bottom() - percent / 100 * area.height())

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        area = self._area()
        on = self.isEnabled()
        accent = QColor(ACCENT if on else "#4a5462")
        small = QFont(self.font())
        small.setPointSizeF(8)
        p.setFont(small)
        for percent in (0, 50, 100):
            y = self._spot(self.T_MIN, percent).y()
            p.setPen(QPen(QColor("#1d2530"), 1))
            p.drawLine(QPointF(area.left(), y), QPointF(area.right(), y))
            p.setPen(QColor("#8b95a3"))
            p.drawText(QRectF(0, y - 8, 28, 16), Qt.AlignRight | Qt.AlignVCenter, f"{percent}%")
        for temperature in range(40, 96, 10):
            x = self._spot(temperature, 0).x()
            p.setPen(QPen(QColor("#1d2530"), 1))
            p.drawLine(QPointF(x, area.top()), QPointF(x, area.bottom()))
            p.setPen(QColor("#8b95a3"))
            p.drawText(QRectF(x - 20, area.bottom() + 4, 40, 16), Qt.AlignCenter, f"{temperature}°")
        points = sorted(self.points)
        spots = [self._spot(t, b) for t, b in points]
        line = [QPointF(area.left(), spots[0].y()), *spots, QPointF(area.right(), spots[-1].y())]
        fill = QPainterPath(QPointF(area.left(), area.bottom()))
        for spot in line:
            fill.lineTo(spot)
        fill.lineTo(area.right(), area.bottom())
        tint = QColor(accent)
        tint.setAlpha(34)
        p.fillPath(fill, tint)
        p.setPen(QPen(accent, 2))
        p.drawPolyline(*line)
        hot = QRectF(self._spot(92, 0).x(), area.top(), area.right() - self._spot(92, 0).x(), area.height())
        p.fillRect(hot, QColor(255, 77, 77, 46))  # from 92 degrees the fans always run at full
        p.setPen(QColor("#ff8a8a"))
        p.drawText(hot.adjusted(-60, 2, -3, 0), Qt.AlignRight | Qt.AlignTop, "full")
        if self.temperature is not None:
            x = self._spot(max(self.T_MIN, min(self.T_MAX, self.temperature)), 0).x()
            p.setPen(QPen(QColor("#ffb000"), 1.2, Qt.DashLine))
            p.drawLine(QPointF(x, area.top()), QPointF(x, area.bottom()))
            p.setPen(QColor("#ffb000"))
            p.drawText(QRectF(x - 30, area.top() - 10, 60, 14), Qt.AlignCenter, f"{self.temperature:.0f}°")
        for index, spot in enumerate(spots):
            p.setPen(QPen(QColor("#0b0e13"), 2))
            p.setBrush(QColor("#ffffff") if on else QColor("#4a5462"))
            p.drawEllipse(spot, 6, 6)
            if index == self._drag:
                p.setPen(QColor("#ffffff"))
                t, b = points[index]
                p.drawText(QRectF(spot.x() - 40, spot.y() - 24, 80, 14), Qt.AlignCenter, f"{t:.0f}° · {b:.0f}%")

    def _nearest(self, pos) -> int | None:
        points = sorted(self.points)
        best = min(range(len(points)), key=lambda i: (self._spot(*points[i]) - QPointF(pos)).manhattanLength())
        return best if (self._spot(*points[best]) - QPointF(pos)).manhattanLength() < 24 else None

    def mousePressEvent(self, event) -> None:
        self.points.sort()
        self._drag = self._nearest(event.pos())
        self.update()

    def mouseMoveEvent(self, event) -> None:
        if self._drag is None or not event.buttons() & Qt.LeftButton:
            self.setCursor(Qt.PointingHandCursor if self._nearest(event.pos()) is not None else Qt.ArrowCursor)
            return
        area = self._area()
        temperature = self.T_MIN + (event.x() - area.left()) / area.width() * (self.T_MAX - self.T_MIN)
        percent = (area.bottom() - event.y()) / area.height() * 100
        low = self.points[self._drag - 1][0] + 2 if self._drag else self.T_MIN
        high = self.points[self._drag + 1][0] - 2 if self._drag + 1 < len(self.points) else self.T_MAX
        self.points[self._drag] = [round(max(low, min(high, temperature))), round(max(0, min(100, percent)) / 5) * 5]
        self.update()

    def mouseReleaseEvent(self, event) -> None:
        if self._drag is not None:
            self._drag = None
            self.update()
            self.changed.emit()


def card(object_name: str = "card") -> tuple[QWidget, QVBoxLayout]:
    widget = QWidget()
    widget.setObjectName(object_name)
    widget.setAttribute(Qt.WA_StyledBackground, True)
    box = QVBoxLayout(widget)
    box.setContentsMargins(18, 16, 18, 16)
    box.setSpacing(10)
    return widget, box


def caption(text: str) -> QLabel:
    label = QLabel(text.upper())
    label.setObjectName("caption")
    return label


class Inspector(QWidget):
    """Controls for the selected zone: effect, colours, speed; key painting for the keyboard."""

    changed = pyqtSignal()
    paint_toggled = pyqtSignal(bool)

    def __init__(self, app: "CommandCenter") -> None:
        super().__init__()
        self.app = app
        self.setObjectName("inspector")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedWidth(304)
        self.zone = stage.KEYBOARD
        self.settings: dict = app.config["keyboard"]
        self.describe = lambda mode: (1, False)

        self.title = QLabel()
        self.title.setObjectName("heading")
        self.mode = QComboBox()
        self.color = ColorButton("#00c8ff", "Colour")
        self.color2 = ColorButton("#ff2bd6", "Second colour")
        self.brush = ColorButton("#ff2bd6", "Brush colour for painting keys")
        self.picker = ColorPicker()
        self.targets = QButtonGroup(self)
        for button in (self.color, self.color2, self.brush):
            self.targets.addButton(button)
        self.color.setChecked(True)
        self.speed = QComboBox()
        for speed in lighting.SPEEDS:
            self.speed.addItem(speed.title(), speed)
        self.color_row = QWidget()
        self.color_row.setStyleSheet("background: transparent;")
        colors = QHBoxLayout(self.color_row)
        colors.setContentsMargins(0, 0, 0, 0)
        colors.addWidget(self.color)
        colors.addWidget(self.color2)
        colors.addStretch()

        themes = QGridLayout()
        themes.setSpacing(8)
        for index, (name, (c1, c2)) in enumerate(cfg.PRESETS.items()):
            button = QPushButton()
            button.setIcon(swatch(c1, c2))
            button.setToolTip(f"{name} (all lights)")
            button.setFixedHeight(32)
            button.clicked.connect(lambda _, n=name: self.app.set_preset(n))
            themes.addWidget(button, index // 4, index % 4)

        self.paint_box = QWidget()
        self.paint_box.setStyleSheet("background: transparent;")
        paint = QVBoxLayout(self.paint_box)
        paint.setContentsMargins(0, 0, 0, 0)
        paint.addWidget(caption("Per-key colours"))
        self.paint = QPushButton("Paint keys")
        self.paint.setCheckable(True)
        self.paint.toggled.connect(self.paint_toggled)
        fill = QPushButton("Fill all")
        fill.clicked.connect(self._fill)
        row = QHBoxLayout()
        row.addWidget(self.paint, 1)
        row.addWidget(self.brush)
        row.addWidget(fill)
        paint.addLayout(row)
        self.paint_hint = QLabel()
        self.paint_hint.setObjectName("muted")
        self.paint_hint.setWordWrap(True)
        paint.addWidget(self.paint_hint)

        box = QVBoxLayout(self)
        box.setContentsMargins(18, 16, 18, 16)
        box.setSpacing(8)
        box.addWidget(self.title)
        box.addSpacing(4)
        box.addWidget(caption("Effect"))
        box.addWidget(self.mode)
        self.color_caption = caption("Colours")
        box.addWidget(self.color_caption)
        box.addWidget(self.color_row)
        box.addWidget(self.picker)
        self.speed_caption = caption("Speed")
        box.addWidget(self.speed_caption)
        box.addWidget(self.speed)
        box.addSpacing(8)
        box.addWidget(self.paint_box)
        box.addStretch()
        box.addWidget(caption("Colour themes"))
        box.addLayout(themes)

        self.mode.activated.connect(self._edited)
        self.speed.activated.connect(self._edited)
        self.picker.changed.connect(self._picked)
        self.targets.buttonClicked.connect(lambda button: self.picker.set(button.color))
        self.show_zone(stage.KEYBOARD)

    def show_zone(self, zone: str) -> None:
        self.zone = zone
        chassis = self.app.chassis
        if zone == stage.KEYBOARD:
            self.settings = self.app.config["keyboard"]
            modes = list(lighting.KEYBOARD_MODES)

            def describe(mode):
                if mode in lighting.kb_mod.EFFECTS:
                    return lighting.kb_mod.EFFECTS[mode][2], True
                return (2 if mode == "gradient" else 1), False
        else:
            self.settings = lighting.part_settings(self.app.config, zone)
            modes = chassis.effects_for(zone)

            def describe(mode):
                effect = chassis.effects[mode]
                return effect.colors, bool(effect.durations)
        self.describe = describe
        self.title.setText({"Stadium": "Stadium ring"}.get(zone, zone))
        self.mode.blockSignals(True)
        self.mode.clear()
        for mode in modes:
            self.mode.addItem(mode.title() if mode.islower() else mode, mode)
        self.mode.blockSignals(False)
        self.paint_box.setVisible(zone == stage.KEYBOARD)
        if zone != stage.KEYBOARD:
            self.paint.setChecked(False)
        self.refresh()

    def refresh(self) -> None:
        s = self.settings
        if self.mode.findData(s["mode"]) < 0:
            s["mode"] = self.mode.itemData(0)
        self.mode.setCurrentIndex(self.mode.findData(s["mode"]))
        self.speed.setCurrentIndex(max(0, self.speed.findData(s["speed"])))
        self.color.set(s["color"])
        self.color2.set(s["color2"])
        colors, has_speed = self.describe(s["mode"])
        self.color.setVisible(colors >= 1)
        self.color2.setVisible(colors >= 2)
        self.color_caption.setVisible(colors >= 1)
        self.color_row.setVisible(colors >= 1)
        self.speed.setVisible(has_speed)
        self.speed_caption.setVisible(has_speed)
        shown = [b for b, on in ((self.color, colors >= 1), (self.color2, colors >= 2),
                                 (self.brush, self.zone == stage.KEYBOARD and bool(self.app.keymap))) if on]
        if shown and self.targets.checkedButton() not in shown:
            shown[0].setChecked(True)
        self.picker.setVisible(bool(shown))
        if shown:
            self.picker.set(self.targets.checkedButton().color)
        if not self.app.keymap:
            self.paint.setEnabled(False)
            self.paint_hint.setText("Import this model's data under Settings to colour keys individually.")
        elif self.paint.isChecked():
            self.paint_hint.setText("Click or drag across keys on the laptop.")
        else:
            self.paint_hint.setText("Turn on Paint keys, pick a brush colour, then click keys.")

    def _edited(self, *_):
        s = self.settings
        s["mode"], s["speed"] = self.mode.currentData(), self.speed.currentData()
        s["color"], s["color2"] = self.color.color, self.color2.color
        self.refresh()
        self.changed.emit()

    def _picked(self, color: str) -> None:
        target = self.targets.checkedButton()
        target.set(color)
        if target is not self.brush:
            self._edited()

    def _fill(self) -> None:
        self.app.config["keyboard"].update(mode="custom", color=self.brush.color, keys={})
        self.app.changed()

    def paint_key(self, name: str) -> None:
        settings = self.app.config["keyboard"]
        if settings["mode"] != "custom" or settings["keys"].get(name) != self.brush.color:
            if settings["mode"] != "custom":
                settings.update(mode="custom", keys={})
            settings["keys"][name] = self.brush.color
            self.app.changed()


class Window(QWidget):
    def __init__(self, app: "CommandCenter") -> None:
        super().__init__()
        self.app = app
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(alien_icon())
        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint)
        screen = QApplication.primaryScreen()
        room = screen.availableGeometry().size() if screen else None
        fit = (lambda w, h: (min(w, room.width()), min(h, room.height()))) if room else (lambda w, h: (w, h))
        self.setMinimumSize(*fit(1240, 740))  # never larger than the screen
        self.resize(*fit(1440, 900))

        self.pages = QStackedWidget()
        self.pages.addWidget(self._lighting_page())
        self.pages.addWidget(self._performance_page())
        self.pages.addWidget(self._settings_page())

        side = QWidget()
        side.setObjectName("sidebar")
        side.setAttribute(Qt.WA_StyledBackground, True)
        side.setFixedWidth(196)
        nav = QVBoxLayout(side)
        nav.setContentsMargins(14, 20, 14, 16)
        nav.setSpacing(6)
        logo = QLabel()
        logo.setPixmap(alien_icon(size=132).pixmap(132, 132))
        logo.setScaledContents(True)
        logo.setFixedSize(44, 44)
        logo.setStyleSheet("background: transparent;")
        brand = QLabel("COMMAND CENTER")
        brand.setObjectName("brand")
        brand.setStyleSheet("background: transparent;")
        model = QLabel(system.model())
        model.setObjectName("muted")
        model.setStyleSheet("background: transparent;")
        nav.addWidget(logo)
        nav.addWidget(brand)
        nav.addWidget(model)
        nav.addSpacing(22)
        self.nav_group = QButtonGroup(self)
        for index, text in enumerate(("Lighting", "Performance", "Settings")):
            button = QPushButton(text)
            button.setObjectName("nav")
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            self.nav_group.addButton(button, index)
            nav.addWidget(button)
        self.nav_group.button(0).setChecked(True)
        self.nav_group.idClicked.connect(self.pages.setCurrentIndex)
        nav.addStretch()
        self.side_info = QLabel("")
        self.side_info.setObjectName("muted")
        self.side_info.setStyleSheet("background: transparent; font-size: 9pt;")
        self.side_info.setWordWrap(True)
        nav.addWidget(self.side_info)

        self.status = QLabel("")
        self.status.setObjectName("muted")
        self.status.setWordWrap(True)
        content = QVBoxLayout()
        content.setContentsMargins(18, 18, 18, 12)
        content.addWidget(self.pages, 1)
        content.addWidget(self.status)

        body = QHBoxLayout()
        body.setSpacing(0)
        body.addWidget(side)
        body.addLayout(content, 1)
        root = QVBoxLayout(self)
        root.setContentsMargins(1, 1, 1, 1)
        root.setSpacing(0)
        root.addWidget(TitleBar(f"Alienware  {brand.text().title()}"))
        root.addLayout(body, 1)
        self.grips = [Grip(self, edges, cursor) for edges, cursor in Grip.CURSORS]

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        for grip in self.grips:
            grip.setVisible(not self.isMaximized())
            grip.place(self.width(), self.height())

    def paintEvent(self, _event) -> None:  # a thin frame, since the desktop draws none
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#0b0e13"))
        p.setPen(QColor("#1d2a36"))
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))

    def _segments(self, labels: list[tuple[str, str]], slot) -> tuple[QHBoxLayout, QButtonGroup]:
        row, group = QHBoxLayout(), QButtonGroup(self)
        row.setSpacing(0)
        for index, (text, data) in enumerate(labels):
            button = QPushButton(text)
            button.setObjectName("segment")
            button.setCheckable(True)
            button.setProperty("first", index == 0)
            button.setProperty("last", index == len(labels) - 1)
            button.setProperty("data", data)
            button.setMinimumWidth(button.fontMetrics().horizontalAdvance(text) + 18)
            group.addButton(button, index)
            row.addWidget(button)
        group.buttonClicked.connect(lambda b: slot(b.property("data")))
        return row, group

    # --- lighting ---------------------------------------------------------
    def _lighting_page(self) -> QWidget:
        page = QWidget()
        title = QLabel("Lighting")
        title.setObjectName("title")
        self.lights_on = Switch("Lights")
        self.lights_on.toggled.connect(self.app.set_lights_on)
        self.brightness = QSlider(Qt.Horizontal)
        self.brightness.setRange(5, 100)
        self.brightness.setFixedWidth(220)
        self.brightness.valueChanged.connect(self.app.set_brightness)
        top = QHBoxLayout()
        top.addWidget(title)
        top.addStretch()
        top.addWidget(self.lights_on)
        top.addSpacing(18)
        bright = QLabel("Brightness")
        bright.setObjectName("muted")
        top.addWidget(bright)
        top.addWidget(self.brightness)

        self.stage = stage.Stage(self.app.config, self.app.keymap, self.app.chassis)
        self.inspector = Inspector(self.app)
        self.stage.selected.connect(self._zone_selected)
        self.stage.painted.connect(self.inspector.paint_key)
        self.inspector.changed.connect(self.app.changed)
        self.inspector.paint_toggled.connect(self._paint_toggled)

        zones = [(stage.KEYBOARD, stage.KEYBOARD)] + [
            ({"Stadium": "Stadium ring"}.get(part, part), part) for part in self.app.chassis.parts]
        zone_row, self.zone_group = self._segments(zones, self._zone_selected)
        self.zone_group.button(0).setChecked(True)
        view_row, self.view_group = self._segments(self.stage.views(), self._view_selected)
        for button in self.view_group.buttons():
            button.setChecked(button.property("data") == self.stage.view)

        stage_card, box = card("stagecard")
        bar = QHBoxLayout()
        bar.addLayout(zone_row)
        bar.addStretch()
        bar.addSpacing(16)
        bar.addLayout(view_row)
        box.addLayout(bar)
        box.addWidget(self.stage, 1)
        hint = QLabel("Drag to rotate, scroll to zoom, click a part to edit its lighting.")
        hint.setObjectName("muted")
        hint.setStyleSheet("background: transparent;")
        hint.setAlignment(Qt.AlignCenter)
        box.addWidget(hint)

        body = QHBoxLayout()
        body.setSpacing(16)
        body.addWidget(stage_card, 1)
        body.addWidget(self.inspector)
        layout_ = QVBoxLayout(page)
        layout_.setContentsMargins(0, 0, 0, 0)
        layout_.setSpacing(14)
        layout_.addLayout(top)
        layout_.addLayout(body, 1)
        return page

    def _zone_selected(self, zone: str) -> None:
        self.stage.set_zone(zone)
        self.inspector.show_zone(zone)
        for button in self.zone_group.buttons():
            button.setChecked(button.property("data") == zone)
        for button in self.view_group.buttons():
            button.setChecked(button.property("data") == self.stage.view)

    def _view_selected(self, view: str) -> None:
        self.stage.set_view(view)

    def _paint_toggled(self, on: bool) -> None:
        if on and self.stage.view in ("3d", "rear") and self.stage.model.ok:
            self._view_selected("keyboard")  # keys are painted on the flat keyboard
            for button in self.view_group.buttons():
                button.setChecked(button.property("data") == "keyboard")
        self.stage.paint_mode = on
        self.stage.setCursor(Qt.CrossCursor if on else Qt.ArrowCursor)
        self.inspector.refresh()

    # --- performance ------------------------------------------------------
    def _performance_page(self) -> QWidget:
        page = QWidget()
        title = QLabel("Performance")
        title.setObjectName("title")
        layout_ = QVBoxLayout(page)
        layout_.setContentsMargins(0, 0, 0, 0)
        layout_.setSpacing(14)
        layout_.addWidget(title)

        self.policy_combos: dict[str, QComboBox] = {}
        thermal, box = card()
        box.addWidget(caption("Thermal profile"))
        row = QHBoxLayout()
        row.setSpacing(10)
        self.profile_group = QButtonGroup(self)
        for name in system.profiles():
            button = QPushButton(system.PROFILE_LABELS.get(name, name.title()).replace(" (manual fans)", ""))
            button.setObjectName("profile")
            button.setCheckable(True)
            button.setProperty("data", name)
            button.setEnabled(system.profile_writable())
            self.profile_group.addButton(button)
            row.addWidget(button, 1)
        self.profile_group.buttonClicked.connect(lambda b: self.app.set_profile(b.property("data")))
        box.addLayout(row)
        self.keep_profile = QCheckBox("Restore this profile and fan boost at login")
        self.keep_profile.setChecked(self.app.config["thermal_profile"] is not None)
        self.keep_profile.toggled.connect(self.app.set_keep_profile)
        box.addWidget(self.keep_profile)
        auto_row = QHBoxLayout()
        for text, key in (("When plugged in, switch to", "profile_ac"), ("On battery, switch to", "profile_battery")):
            combo = QComboBox()
            combo.addItem("Don't change", None)
            for name in system.profiles():
                combo.addItem(system.PROFILE_LABELS.get(name, name.title()), name)
            combo.setCurrentIndex(max(0, combo.findData(self.app.config["policy"][key])))
            combo.setEnabled(system.profile_writable())
            combo.activated.connect(lambda _, k=key, c=combo: self.app.set_policy(k, c.currentData()))
            self.policy_combos[key] = combo
            auto_row.addWidget(QLabel(text))
            auto_row.addWidget(combo)
            auto_row.addSpacing(18)
        auto_row.addStretch()
        box.addLayout(auto_row)
        layout_.addWidget(thermal)

        lower = QHBoxLayout()
        lower.setSpacing(16)
        temps, box = card()
        box.addWidget(caption("Temperatures"))
        gauges = QHBoxLayout()
        self.gauges = {}
        for label in system.temperatures():
            gauge = Gauge(label, 100, "°")
            self.gauges[label] = gauge
            gauges.addWidget(gauge)
        box.addLayout(gauges, 1)
        lower.addWidget(temps, 2)

        fans, box = card()
        box.addWidget(caption("Fans"))
        grid = QGridLayout()
        grid.setColumnStretch(2, 1)
        grid.setVerticalSpacing(8)
        self.fan_rows = {}
        line = 0
        for fan in system.fans():
            rpm, bar = QLabel("-"), QProgressBar()
            rpm.setMinimumWidth(80)
            bar.setTextVisible(False)
            bar.setRange(0, fan["max"] or 6000)
            grid.addWidget(QLabel(fan["label"]), line, 0)
            grid.addWidget(rpm, line, 1)
            grid.addWidget(bar, line, 2)
            line += 1
            boost = None
            if fan["boost"] is not None:
                boost = QSlider(Qt.Horizontal)
                boost.setRange(0, 255)
                boost.setValue(fan["boost"])
                boost.setEnabled(fan["boost_writable"])
                pause = QTimer(boost, singleShot=True, interval=300)  # also for clicks, wheel and keys
                pause.timeout.connect(lambda i=fan["index"], s=boost: self.app.set_fan_boost(i, s.value()))
                boost.valueChanged.connect(lambda _, t=pause: t.start())
                boost.setProperty("pause", pause)
                hint = QLabel("boost")
                hint.setObjectName("muted")
                grid.addWidget(hint, line, 0)
                grid.addWidget(boost, line, 1, 1, 2)
                line += 1
            self.fan_rows[fan["index"]] = (rpm, bar, boost)
        box.addLayout(grid)
        curve = self.app.config["fan_curve"]
        self.curve_on = Switch("Automatic fan curve (boost follows the hottest sensor)")
        self.curve_on.setChecked(curve["enabled"])
        self.curve_on.setEnabled(any(row[2] is not None and row[2].isEnabled() for row in self.fan_rows.values()))
        self.curve = CurveEditor(curve["points"])
        self.curve.setEnabled(curve["enabled"])
        self.curve_on.toggled.connect(self.app.set_fan_curve)
        self.curve.changed.connect(self.app.fan_curve_edited)
        box.addSpacing(6)
        box.addWidget(self.curve_on)
        box.addWidget(self.curve, 1)
        lower.addWidget(fans, 3)
        layout_.addLayout(lower, 1)

        if not system.profile_writable():
            note = QLabel("Read-only: run 'sudo ./install.sh' once to allow changing profiles and fans.")
            note.setObjectName("error")
            layout_.addWidget(note)
        return page

    # --- settings ---------------------------------------------------------
    def _settings_page(self) -> QWidget:
        page = QScrollArea()
        page.setWidgetResizable(True)
        page.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget()
        inner.setObjectName("scrolled")
        page.setWidget(inner)
        title = QLabel("Settings")
        title.setObjectName("title")
        layout_ = QVBoxLayout(inner)
        layout_.setContentsMargins(0, 0, 6, 0)
        layout_.setSpacing(14)
        layout_.addWidget(title)

        general, box = card()
        box.addWidget(caption("General"))
        self.autostart = Switch("Start in the tray when I log in")
        self.autostart.setChecked(os.path.exists(AUTOSTART))
        self.autostart.toggled.connect(set_autostart)
        box.addWidget(self.autostart)
        layout_.addWidget(general)

        policy = self.app.config["policy"]
        auto, box = card()
        box.addWidget(caption("Automatic lighting"))
        self.lock_switch = lock = Switch("Turn the lights off while the screen is locked or the laptop sleeps")
        lock.setChecked(policy["off_on_lock"])
        lock.toggled.connect(lambda on: self.app.set_policy("off_on_lock", bool(on)))
        box.addWidget(lock)
        for text, key, choices in (
                ("Turn the lights off when idle for", "idle_minutes",
                 [("Never", 0), ("1 minute", 1), ("2 minutes", 2), ("5 minutes", 5), ("10 minutes", 10), ("30 minutes", 30)]),
                ("On battery, set the lights to", "battery_brightness",
                 [("No change", 100), ("75% brightness", 75), ("50% brightness", 50), ("25% brightness", 25), ("Off", 0)])):
            combo = QComboBox()
            for label, value in choices:
                combo.addItem(label, value)
            combo.setCurrentIndex(max(0, combo.findData(policy[key])))
            combo.activated.connect(lambda _, k=key, c=combo: self.app.set_policy(k, c.currentData()))
            self.policy_combos[key] = combo
            combo.setMinimumWidth(180)
            row = QHBoxLayout()
            row.addWidget(QLabel(text))
            row.addWidget(combo)
            row.addStretch()
            box.addLayout(row)
        layout_.addWidget(auto)

        scenes, box = card()
        box.addWidget(caption("Scenes"))
        note = QLabel("A scene remembers the lighting and the thermal profile. Load one here, from the tray, "
                      "or with 'awcc scene NAME' (for example from GameMode when a game starts).")
        note.setObjectName("muted")
        note.setWordWrap(True)
        box.addWidget(note)
        self.scene_list = QComboBox()
        self.scene_list.setMinimumWidth(220)
        row = QHBoxLayout()
        row.addWidget(self.scene_list)
        for text, slot in (("Load", lambda: self.app.load_scene(self.scene_list.currentData())),
                           ("Save current as…", self._save_scene),
                           ("Delete", lambda: self.app.delete_scene(self.scene_list.currentData()))):
            button = QPushButton(text)
            button.clicked.connect(slot)
            row.addWidget(button)
        row.addStretch()
        box.addLayout(row)
        layout_.addWidget(scenes)
        self.refresh_scenes()

        remembered = self.app.config["firmware"]
        self.firmware_combos: dict[str, QComboBox] = {}
        rows = []
        charge = system.firmware_choices("PrimaryBattChargeCfg")
        if charge:
            options = [(system.FIRMWARE_LABELS.get(v, v), v) for v in charge if v != "Custom"]
            if "Custom" in charge:
                options += [(f"Stop charging at {limit}%", f"limit:{limit}") for limit in system.CHARGE_LIMITS]
            rows.append(("Battery charging", "PrimaryBattChargeCfg", options))
        for text, attribute in (("Keyboard light timeout when plugged in", "KbdBacklightTimeoutAc"),
                                ("Keyboard light timeout on battery", "KbdBacklightTimeoutBatt"),
                                ("Touchpad light", "TouchpadBacklight")):
            values = system.firmware_choices(attribute)
            if values:
                rows.append((text, attribute, [(system.FIRMWARE_LABELS.get(v, v), v) for v in values]))
        if rows:
            firmware, box = card()
            box.addWidget(caption("Firmware settings"))
            note = QLabel("Stored in the laptop's BIOS. Changing one asks for the administrator password; "
                          "the current values cannot be read without it, so this shows what was last chosen here.")
            note.setObjectName("muted")
            note.setWordWrap(True)
            box.addWidget(note)
            grid = QGridLayout()
            grid.setColumnStretch(2, 1)
            for line, (text, attribute, options) in enumerate(rows):
                combo = QComboBox()
                combo.addItem("Choose…", None)
                for label, value in options:
                    combo.addItem(label, value)
                combo.setCurrentIndex(max(0, combo.findData(remembered.get(attribute))))
                combo.setMinimumWidth(300)
                combo.activated.connect(lambda _, a=attribute, c=combo: c.currentData() and self.app.set_firmware(a, c.currentData()))
                self.firmware_combos[attribute] = combo
                grid.addWidget(QLabel(text), line, 0)
                grid.addWidget(combo, line, 1)
            box.addLayout(grid)
            layout_.addWidget(firmware)

        model, box = card()
        box.addWidget(caption("Model data"))
        names = [(devices.load(kind) or {}).get("DeviceInfo", {}).get("Name")
                 for kind in ("keyboard", "chassis")]
        text = ("Imported: " + ", ".join(n for n in names if n)) if any(names) else (
            "Not imported. The key map, chassis parts and Dell's effects for this model "
            "are read from the Windows AWCC full installer (.exe) from Dell's support site.")
        note = QLabel(text)
        note.setObjectName("muted")
        note.setWordWrap(True)
        button = QPushButton("Import from Windows installer…")
        button.clicked.connect(self.app.import_installer)
        visuals = QPushButton("Import laptop images from a Windows drive…")
        visuals.setToolTip("Reads Dell's renders and key outlines for this model from a mounted Windows AWCC install")
        visuals.clicked.connect(self.app.import_visuals)
        visuals.setEnabled(any(names))
        box.addWidget(note)
        row = QHBoxLayout()
        row.addWidget(button)
        row.addWidget(visuals)
        row.addStretch()
        box.addLayout(row)
        layout_.addWidget(model)

        about, box = card()
        box.addWidget(caption("About"))
        credit = QLabel(
            "Lighting protocol based on alienfx-tools (T-Troll), alienfx-linux (tr1xem) and "
            "alien-lights (JakeLaney). Thermal control via the kernel's alienware-wmi driver. "
            "Not affiliated with Dell or Alienware.")
        credit.setObjectName("muted")
        credit.setWordWrap(True)
        box.addWidget(credit)
        layout_.addWidget(about)
        layout_.addStretch()
        return page

    def refresh_firmware(self) -> None:
        """Show what was last saved (after a cancelled or failed change)."""
        for attribute, combo in self.firmware_combos.items():
            combo.setCurrentIndex(max(0, combo.findData(self.app.config["firmware"].get(attribute))))

    def refresh_scenes(self) -> None:
        self.scene_list.clear()
        for name in self.app.config["scenes"]:
            self.scene_list.addItem(name, name)
        if not self.app.config["scenes"]:
            self.scene_list.addItem("No scenes saved yet", None)

    def _save_scene(self) -> None:
        name, ok = QInputDialog.getText(self, "Save scene", "Name for the current lighting and thermal profile:",
                                        text=self.scene_list.currentData() or "")
        if ok and name.strip():
            self.app.save_scene(name.strip())

    # --- sync -------------------------------------------------------------
    def rebind(self) -> None:
        """The config dict was reloaded: point the widgets at the new settings."""
        self.stage.config = self.app.config
        self.refresh_scenes()
        self.refresh_firmware()
        policy = self.app.config["policy"]
        for key, combo in self.policy_combos.items():
            combo.setCurrentIndex(max(0, combo.findData(policy[key])))
        self.lock_switch.blockSignals(True)
        self.lock_switch.setChecked(policy["off_on_lock"])
        self.lock_switch.blockSignals(False)
        self.keep_profile.blockSignals(True)
        self.keep_profile.setChecked(self.app.config["thermal_profile"] is not None)
        self.keep_profile.blockSignals(False)
        self.curve.points = self.app.config["fan_curve"]["points"]
        self.curve_on.blockSignals(True)
        self.curve_on.setChecked(self.app.config["fan_curve"]["enabled"])
        self.curve_on.blockSignals(False)
        self.inspector.show_zone(self.inspector.zone)

    def refresh(self) -> None:
        config = self.app.config
        self.lights_on.blockSignals(True)
        self.lights_on.setChecked(config["lights_on"])
        self.lights_on.blockSignals(False)
        self.brightness.blockSignals(True)
        self.brightness.setValue(config["brightness"])
        self.brightness.blockSignals(False)
        self.inspector.refresh()
        self.stage.refresh()

    def refresh_sensors(self, temps: dict, fans: list, profile: str | None) -> None:
        for label, value in temps.items():
            if label in self.gauges:
                self.gauges[label].set_value(value)
        for fan in fans:
            row = self.fan_rows.get(fan["index"])
            if row:
                row[0].setText(f"{fan['rpm']} RPM")
                row[1].setValue(min(fan["rpm"], row[1].maximum()))
                slider = row[2]
                if (slider is not None and fan["boost"] is not None and not slider.isSliderDown()
                        and not slider.property("pause").isActive()):
                    slider.blockSignals(True)  # showing the real value is not an edit
                    slider.setValue(fan["boost"])
                    slider.blockSignals(False)
                if slider is not None:
                    slider.setEnabled(fan["boost_writable"] and not self.app.config["fan_curve"]["enabled"])
        self.curve.setEnabled(self.app.config["fan_curve"]["enabled"])
        self.curve.temperature = max(temps.values()) if temps else None
        self.curve.update()
        for button in self.profile_group.buttons():
            button.setChecked(button.property("data") == profile)
        self.side_info.setText("\n".join(f"{label}  {value:.0f} °C" for label, value in temps.items()))

    def closeEvent(self, event) -> None:  # closing just hides to the tray
        event.ignore()
        self.hide()


def set_autostart(enabled: bool) -> None:
    if not enabled:
        if os.path.exists(AUTOSTART):
            os.remove(AUTOSTART)
        return
    os.makedirs(os.path.dirname(AUTOSTART), exist_ok=True)
    with open(AUTOSTART, "w") as handle:
        handle.write(
            "[Desktop Entry]\nType=Application\nName=Alienware Command Center\n"
            f"Exec=\"{LAUNCHER}\" --hidden\nIcon=awcc\nTerminal=false\n"
            "X-GNOME-Autostart-enabled=true\nX-GNOME-Autostart-Delay=2\n")


class CommandCenter(QObject):
    _imported = pyqtSignal(object, str)

    def __init__(self, qt: QApplication, hidden: bool) -> None:
        super().__init__()
        self.qt = qt
        self.config = cfg.load()
        self._imported.connect(self._import_done)
        self._on_disk = copy.deepcopy(self.config)  # to tell what changed here since the last save
        self.keymap = layout.keymap()
        self.chassis = lighting.Chassis()
        self.worker = Worker()
        self.worker.finished.connect(self._applied)
        self.window = Window(self)
        self.window.refresh()

        self._save_timer = QTimer(singleShot=True, interval=150, timeout=self._commit)
        self.tray = QSystemTrayIcon(alien_icon(), self)
        self.tray.setToolTip(APP_NAME)
        self.tray.activated.connect(self._tray_clicked)
        self._build_menu()
        self._show_tray()

        self.server = QLocalServer(self)
        QLocalServer.removeServer(SOCKET)
        if not self.server.listen(SOCKET):
            print(f"awcc: cannot listen on {SOCKET}: {self.server.errorString()}", file=sys.stderr)
        self.server.newConnection.connect(self._message)

        self._away = self._asleep = self._on_battery = False
        self._inhibitor = None
        self._curve_boost, self._curve_temp, self._curve_retry = None, 0.0, 0.0
        self._light_error = False
        self._sleep_timer = QTimer(self, singleShot=True, interval=1500, timeout=self._release_sleep)
        self._curve_temp_now = 0.0
        self._watch_resume()
        self.sensor_timer = QTimer(self, interval=2000, timeout=self._sensors)
        self.sensor_timer.start()
        self.menu.aboutToShow.connect(lambda: self._sensors(force=True))
        self._sensors(force=True)
        self.policy_timer = QTimer(self, interval=5000, timeout=self._policy)
        self.policy_timer.start()
        self.qt.aboutToQuit.connect(self._leaving)

        self._restore_thermal()
        self._on_battery = system.on_battery()
        self._apply()
        if not hidden:
            self.show()

    # --- tray -------------------------------------------------------------
    def _show_tray(self) -> None:
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()
        else:  # the shell's tray may not be up yet right after login
            QTimer.singleShot(2000, self._show_tray)

    def _build_menu(self) -> None:
        menu = QMenu()
        menu.setStyleSheet(STYLE)
        self.act_lights = menu.addAction("Lights on")
        self.act_lights.setCheckable(True)
        self.act_lights.toggled.connect(self.set_lights_on)

        bright = menu.addMenu("Brightness")
        self.bright_group = QActionGroup(bright)
        for value in (100, 75, 50, 25, 10):
            action = bright.addAction(f"{value}%")
            action.setCheckable(True)
            action.setData(value)
            self.bright_group.addAction(action)
        self.bright_group.triggered.connect(lambda a: self.set_brightness(a.data()))

        colors = menu.addMenu("Colour theme")
        for name, (c1, c2) in cfg.PRESETS.items():
            colors.addAction(swatch(c1, c2), name).triggered.connect(
                lambda _, n=name: self.set_preset(n))

        self.scene_menu = menu.addMenu("Scenes")
        self.scene_menu.aboutToShow.connect(self._fill_scene_menu)

        menu.addSeparator()
        thermal = menu.addMenu("Thermal profile")
        self.profile_group = QActionGroup(thermal)
        for name in system.profiles():
            action = thermal.addAction(system.PROFILE_LABELS.get(name, name.title()))
            action.setCheckable(True)
            action.setData(name)
            self.profile_group.addAction(action)
        self.profile_group.triggered.connect(lambda a: self.set_profile(a.data()))
        self.act_info = menu.addAction("")
        self.act_info.setEnabled(False)

        menu.addSeparator()
        menu.addAction("Open Command Center").triggered.connect(self.show)
        menu.addAction("Quit").triggered.connect(self.qt.quit)
        self.menu = menu
        self.tray.setContextMenu(menu)
        self._sync_menu()

    def _sync_menu(self) -> None:
        self.act_lights.blockSignals(True)
        self.act_lights.setChecked(self.config["lights_on"])
        self.act_lights.blockSignals(False)
        for action in self.bright_group.actions():
            action.setChecked(action.data() == self.config["brightness"])
        if getattr(self, "_icon_on", None) != self.config["lights_on"]:
            self._icon_on = self.config["lights_on"]
            self.tray.setIcon(alien_icon(ACCENT if self._icon_on else "#8b95a3"))

    def _tray_clicked(self, reason) -> None:
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.show()

    def show(self) -> None:
        if self.window.isVisible() and not self.window.isActiveWindow():
            self.window.hide()  # Wayland ignores "raise"; mapping it again brings it forward
        self.window.showNormal() if self.window.isMinimized() else self.window.show()
        self._sensors(force=True)
        self.window.raise_()
        self.window.activateWindow()

    # --- state changes ----------------------------------------------------
    def changed(self) -> None:
        """Settings were edited: refresh the UI, then save and apply shortly."""
        self.window.refresh()
        self._sync_menu()
        self._save_timer.start()

    def _commit(self) -> None:
        self._save()
        self._apply()

    def _save(self) -> None:
        try:
            cfg.save(self.config)
            self._on_disk = copy.deepcopy(self.config)
        except OSError as error:
            self._status(f"Could not save settings: {error}", error=True)

    def _apply(self) -> None:
        """Send the lights what the settings say, adjusted for lock, idle, sleep and battery."""
        policy = self.config["policy"]
        effective = dict(self.config)
        if self._away or self._asleep:
            effective["lights_on"] = False
        elif self._on_battery and policy["battery_brightness"] < 100:
            if policy["battery_brightness"] <= 0:
                effective["lights_on"] = False
            else:
                effective["brightness"] = max(1, self.config["brightness"] * policy["battery_brightness"] // 100)
        self.worker.submit(effective)

    # --- automatic lighting -----------------------------------------------
    def set_policy(self, key: str, value) -> None:
        self.config["policy"][key] = value
        self._save()
        self._policy()
        self._apply()  # e.g. a new battery brightness while already on battery

    def set_firmware(self, attribute: str, value: str) -> None:
        """Write a BIOS setting as root (the desktop asks for the password)."""
        try:
            writes = system.firmware_writes(attribute, value)
        except ValueError as error:
            self._status(str(error), error=True)
            return
        process = QProcess(self)
        self._status("Waiting for the administrator password…")

        def done(code, _status) -> None:
            if code == 0:
                self.config["firmware"][attribute] = value  # root alone could read it back
                self._save()
                self._status("Saved in the firmware.")
            else:
                self._status("The firmware setting was not changed.", error=True)
                self.window.refresh_firmware()
            process.deleteLater()

        def failed(_error) -> None:  # pkexec missing
            self._status("Cannot ask for the administrator password (pkexec not found).", error=True)
            self.window.refresh_firmware()

        process.finished.connect(done)
        process.errorOccurred.connect(failed)
        # Two passes: the charge start/stop values only go in in the right order.
        script = ('for pass in 1 2; do fail=0; for kv; do printf %s "${kv#*=}" > "${kv%%=*}" 2>/dev/null || fail=1; done; '
                  '[ $fail = 0 ] && exit 0; done; exit 1')
        process.start("pkexec", ["/bin/sh", "-c", script, "awcc", *(f"{path}={text}" for path, text in writes)])

    # --- scenes -------------------------------------------------------------
    def _fill_scene_menu(self) -> None:
        self.scene_menu.clear()
        for name in self.config["scenes"]:
            self.scene_menu.addAction(name).triggered.connect(lambda _, n=name: self.load_scene(n))
        if not self.config["scenes"]:
            self.scene_menu.addAction("Save one under Settings").setEnabled(False)

    def save_scene(self, name: str) -> None:
        cfg.scene_save(self.config, name, system.profile())
        self._save()
        self.window.refresh_scenes()
        self.window.scene_list.setCurrentIndex(max(0, self.window.scene_list.findData(name)))
        self._status(f"Scene '{name}' saved.")

    def load_scene(self, name: str | None) -> None:
        if name not in self.config["scenes"]:
            return
        thermal = cfg.scene_load(self.config, name)
        self.window.rebind()
        self.window.scene_list.setCurrentIndex(max(0, self.window.scene_list.findData(name)))
        if thermal:
            self.set_profile(thermal)
        self.changed()

    def delete_scene(self, name: str | None) -> None:
        if self.config["scenes"].pop(name, None) is not None:
            self._save()
            self.window.refresh_scenes()

    def _session_call(self, service: str, path: str, interface: str, method: str):
        try:
            from PyQt5.QtDBus import QDBus, QDBusConnection, QDBusMessage
            # A plain call with a short deadline: a hung shell must not freeze the window.
            request = QDBusMessage.createMethodCall(service, path, interface, method)
            reply = QDBusConnection.sessionBus().call(request, QDBus.Block, 400)
            if reply.type() == QDBusMessage.ReplyMessage and reply.arguments():
                return reply.arguments()[0]
        except ImportError:
            pass
        return None

    def _policy(self) -> None:
        policy = self.config["policy"]
        away = False
        if policy["off_on_lock"]:
            away = bool(self._session_call("org.gnome.ScreenSaver", "/org/gnome/ScreenSaver",
                                           "org.gnome.ScreenSaver", "GetActive"))
        if not away and policy["idle_minutes"]:
            idle = self._session_call("org.gnome.Mutter.IdleMonitor", "/org/gnome/Mutter/IdleMonitor/Core",
                                      "org.gnome.Mutter.IdleMonitor", "GetIdletime")
            away = idle is not None and int(idle) >= policy["idle_minutes"] * 60000
        battery = system.on_battery()
        self.policy_timer.setInterval(1000 if away else 5000)  # come back quickly on the first key press
        if (away, battery) != (self._away, self._on_battery):
            switched = battery != self._on_battery
            self._away, self._on_battery = away, battery
            self._apply()
            wanted = policy["profile_battery" if battery else "profile_ac"]
            if switched and wanted:  # only on the change, so a manual choice sticks afterwards
                self.set_profile(wanted)

    # --- fan curve ----------------------------------------------------------
    def set_fan_curve(self, on: bool) -> None:
        self.config["fan_curve"]["enabled"] = bool(on)
        self._curve_boost, self._curve_retry = None, 0.0
        self._save()
        if not on:
            self._manual_boost()
        self._sensors(force=True)

    def fan_curve_edited(self) -> None:
        self._curve_boost = None  # re-evaluate against the new curve
        self._save()

    def _manual_boost(self) -> None:
        """Give the fans back the boost chosen by hand (none unless saved)."""
        try:
            for fan in system.fans():
                if fan["boost_writable"]:
                    system.set_fan_boost(fan["index"], int(self.config["fan_boost"].get(str(fan["index"]), 0)))
        except (OSError, RuntimeError, ValueError) as error:
            self._status(str(error), error=True)

    def _run_curve(self, temps: dict, fans: list) -> None:
        if not temps or time.monotonic() < self._curve_retry:
            return
        raw = hottest = max(temps.values())
        if self._curve_boost is not None:  # smooth out the short spikes these CPUs produce
            hottest = self._curve_temp_now + (hottest - self._curve_temp_now) * 0.4
        self._curve_temp_now = hottest
        target = system.fan_curve_boost(self.config["fan_curve"]["points"], hottest)
        if raw >= 92:
            target = 255  # really hot right now: do not wait for the average to catch up
        current = self._curve_boost
        actual = [fan["boost"] for fan in fans if fan["boost_writable"]]
        if current is not None and any(value != current for value in actual):
            current = None  # something else changed the boost (firmware, resume): set it again
        if target == current:
            return
        if current is not None and target != 255:
            if target < current and hottest > self._curve_temp - 4:
                return  # cooling down: wait for 4 degrees before slowing the fans
            if abs(target - current) < 8 and target != 0:
                return
        try:
            for fan in fans:
                if fan["boost_writable"]:
                    system.set_fan_boost(fan["index"], target)
        except (OSError, RuntimeError) as error:
            self._curve_retry = time.monotonic() + 10  # e.g. just after resume: try again shortly
            self._curve_boost = None
            self._status(f"Fan curve: {error} (retrying)", error=True)
            return
        self._curve_boost, self._curve_temp = target, hottest

    def _leaving(self) -> None:
        if self.config["fan_curve"]["enabled"]:
            self._manual_boost()  # nobody will be steering the fans any more

    def import_installer(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self.window, "Windows AWCC installer", os.path.expanduser("~/Downloads"),
            "Installer (*.exe *.EXE)")
        if path:
            self._import(devices.import_for_this_machine, path, "That installer has no data for this model.")

    def import_visuals(self) -> None:
        drives = devices.windows_drives()
        root = QFileDialog.getExistingDirectory(
            self.window, "Mounted Windows drive", drives[0] if drives else "/run/media")
        if root:
            self._import(devices.import_visuals_for_this_machine, root, "No model files for this laptop found there.")

    def _import(self, function, source: str, nothing: str) -> None:
        """Run an import in the background (unpacking the installer takes a while)."""
        self._status("Importing… this can take a minute.")
        self.window.setEnabled(False)

        def work() -> None:
            try:
                self._imported.emit(function(source), nothing)
            except Exception as error:
                self._imported.emit(None, f"Import failed: {error}")

        threading.Thread(target=work, daemon=True).start()

    def _import_done(self, found, message: str) -> None:
        self.window.setEnabled(True)
        if not found:
            self._status(message, error=True)
            return
        self._save()
        os.execv(LAUNCHER, [LAUNCHER])  # restart to rebuild the UI for the new data

    def set_lights_on(self, on: bool) -> None:
        self.config["lights_on"] = bool(on)
        self.changed()

    def set_brightness(self, value: int) -> None:
        self.config["brightness"] = int(value)
        self.changed()

    def set_preset(self, name: str) -> None:
        c1, c2 = cfg.PRESETS[name]
        sections = [self.config["keyboard"], self.config["chassis"],
                    *self.config["chassis"]["parts"].values()]
        for section in sections:
            section["color"], section["color2"] = c1, c2
        self.config["keyboard"]["keys"] = {}
        self.config["lights_on"] = True
        self.changed()

    def set_profile(self, name: str) -> None:
        try:
            system.set_profile(name)
        except (OSError, ValueError) as error:
            self._status(str(error), error=True)
        else:
            if self.config["thermal_profile"] is not None:
                self.config["thermal_profile"] = name
                cfg.save(self.config)
        self._sensors()

    def set_fan_boost(self, index: int, value: int) -> None:
        try:
            system.set_fan_boost(index, value)
        except (OSError, RuntimeError) as error:
            self._status(str(error), error=True)
        else:
            if self.config["thermal_profile"] is not None and not self.config["fan_curve"]["enabled"]:
                self.config["fan_boost"][str(index)] = value
                cfg.save(self.config)

    def set_keep_profile(self, keep: bool) -> None:
        self.config["thermal_profile"] = system.profile() if keep else None
        manual = keep and not self.config["fan_curve"]["enabled"]  # the curve's boost is not a manual choice
        self.config["fan_boost"] = (
            {str(f["index"]): f["boost"] for f in system.fans() if f["boost"]} if manual else {})
        cfg.save(self.config)

    def _restore_thermal(self) -> None:
        try:
            if self.config["thermal_profile"]:
                system.set_profile(self.config["thermal_profile"])
            for index, value in self.config["fan_boost"].items():
                if not self.config["fan_curve"]["enabled"]:
                    system.set_fan_boost(int(index), value)
        except (OSError, ValueError, RuntimeError, TypeError) as error:
            self._status(str(error), error=True)

    # --- feedback ---------------------------------------------------------
    def _status(self, text: str, error: bool = False) -> None:
        self.window.status.setObjectName("error" if error else "muted")
        self.window.status.setStyleSheet("")  # re-evaluate the object name rule
        self.window.status.setText(text)

    def _applied(self, errors: list, lights_on: bool) -> None:
        if self._asleep and not lights_on:
            self._release_sleep()  # the lights-off request is through: sleep may go ahead
        if errors:
            self._light_error = True
            self._status("\n".join(errors), error=True)
        elif self._light_error:  # clear only our own earlier complaint, not other messages
            self._light_error = False
            self._status("")

    def _sensors(self, force: bool = False) -> None:
        curve = self.config["fan_curve"]["enabled"]
        if not (force or curve or self.window.isVisible() or self.menu.isVisible()):
            return  # nobody is looking: leave the firmware alone
        temps, fans, profile = system.temperatures(), system.fans(), system.profile()
        if curve:
            self._run_curve(temps, fans)
        for action in self.profile_group.actions():
            action.setChecked(action.data() == profile)
        parts = [f"{label} {value:.0f}°C" for label, value in temps.items()]
        spinning = [fan["rpm"] for fan in fans if fan["rpm"]]
        if spinning:
            parts.append(f"fans {max(spinning)} RPM")
        self.act_info.setText("  ·  ".join(parts) or "No sensors")
        self.act_info.setVisible(bool(parts))
        if self.window.isVisible():
            self.window.refresh_sensors(temps, fans, profile)

    # --- external events --------------------------------------------------
    def _message(self) -> None:
        socket = self.server.nextPendingConnection()
        socket.readyRead.connect(lambda: self._command(socket))  # never wait on a silent client
        socket.disconnected.connect(socket.deleteLater)
        if socket.bytesAvailable():
            self._command(socket)

    def _command(self, socket) -> None:
        command = bytes(socket.readAll()).decode(errors="replace").strip()
        socket.disconnectFromServer()
        if command == "reload":
            # The CLI changed the file. Edits made here in the last instant that
            # are not saved yet go on top of it instead of being lost.
            unsaved = _changes(self._on_disk, self.config) if self._save_timer.isActive() else {}
            self.config.clear()
            self.config.update(cfg.load())
            cfg._merge(self.config, unsaved)
            self._on_disk = copy.deepcopy(self.config) if not unsaved else self._on_disk
            self.window.rebind()
            self.window.refresh()
            self._sync_menu()
            self._apply()
        elif command == "show":
            self.show()
        elif command == "quit":
            self.qt.quit()

    def _watch_resume(self) -> None:
        try:
            from PyQt5.QtDBus import QDBusConnection
            QDBusConnection.systemBus().connect(
                "org.freedesktop.login1", "/org/freedesktop/login1",
                "org.freedesktop.login1.Manager", "PrepareForSleep", self._sleep)
        except ImportError:
            return
        self._hold_sleep()

    def _hold_sleep(self) -> None:
        """Ask logind to wait a moment before sleeping, so the lights can be turned off."""
        try:
            from PyQt5.QtDBus import QDBusConnection, QDBusInterface, QDBusMessage
            manager = QDBusInterface("org.freedesktop.login1", "/org/freedesktop/login1",
                                     "org.freedesktop.login1.Manager", QDBusConnection.systemBus())
            reply = manager.call("Inhibit", "sleep", APP_NAME, "Turn the lights off", "delay")
            if reply.type() == QDBusMessage.ReplyMessage and reply.arguments():
                self._inhibitor = reply.arguments()[0]  # sleep proceeds when this is dropped
        except Exception:
            self._inhibitor = None

    @pyqtSlot(bool)
    def _sleep(self, going_down: bool) -> None:
        if going_down:
            if self.config["policy"]["off_on_lock"]:
                self._asleep = True
                self._apply()
                self._sleep_timer.start()  # release at the latest after 1.5 s
            else:
                self._release_sleep()
            return
        # Woke up: the controllers forget their state and the firmware resets the fans.
        self._sleep_timer.stop()  # or it would drop the inhibitor taken just below
        self._asleep = False
        self._curve_boost, self._curve_retry = None, 0.0
        self._hold_sleep()
        for delay in (2500, 7000):  # the USB devices can take a while to come back
            QTimer.singleShot(delay, self._after_resume)

    def _release_sleep(self) -> None:
        self._sleep_timer.stop()
        self._inhibitor = None

    def _after_resume(self) -> None:
        self._restore_thermal()
        self._policy()  # the screen is probably locked now: do not light up over the lock screen
        self._apply()


def _changes(old, new) -> dict:
    """Entries of new that differ from old (nested)."""
    result = {}
    for key, value in new.items():
        before = old.get(key) if isinstance(old, dict) else None
        if isinstance(value, dict) and isinstance(before, dict):
            inner = _changes(before, value)
            if inner:
                result[key] = inner
        elif value != before:
            result[key] = copy.deepcopy(value)
    return result


def send(command: str) -> bool:
    """Send a command to a running instance; False when there is none."""
    socket = QLocalSocket()
    socket.connectToServer(SOCKET)
    if not socket.waitForConnected(300):
        return False
    socket.write(command.encode())
    socket.waitForBytesWritten(500)
    socket.disconnectFromServer()
    return True


def run(hidden: bool = False) -> int:
    qt = QApplication(sys.argv[:1])
    qt.setApplicationName(APP_NAME)
    qt.setDesktopFileName("awcc")
    qt.setQuitOnLastWindowClosed(False)
    qt.setStyleSheet(STYLE)
    # One instance only. The lock is released when the process ends or restarts itself after an import.
    instance = open(INSTANCE_LOCK, "w")
    try:
        fcntl.flock(instance, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        if not hidden:
            for _ in range(20):  # the other one may still be starting up
                if send("show"):
                    break
                time.sleep(0.25)
        return 0
    holder: list = []

    def report(kind, error, trace) -> None:  # PyQt aborts on an unhandled error; show it instead
        traceback.print_exception(kind, error, trace)
        try:
            holder[0]._status(f"Unexpected error: {error}", error=True)
        except Exception:
            pass

    sys.excepthook = report
    try:
        install_logo()
    except Exception:
        traceback.print_exc()
    holder.append(CommandCenter(qt, hidden))
    # Leave cleanly on logout or kill too, so the fans are handed back (see _leaving).
    for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(number, lambda *_: qt.quit())
    wake = QTimer(interval=400, timeout=lambda: None)  # lets Python notice signals while Qt waits
    wake.start()
    return qt.exec_()
