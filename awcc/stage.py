# SPDX-License-Identifier: GPL-3.0-or-later
"""The laptop visualisation: a drawn, clickable model with live effect previews."""

from __future__ import annotations

import json
import math
import os
import re
import time

from PyQt5.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import (QColor, QConicalGradient, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
                         QPolygonF, QRadialGradient, QTransform)
from PyQt5.QtWidgets import QWidget

from . import devices, layout, lighting

KEYBOARD = "Keyboard"
ACCENT = QColor("#00c8ff")
PERIOD = {"fast": 1.6, "medium": 3.2, "slow": 5.5}

# Deck coordinates: the keyboard deck is drawn on a 1000 x 620 plane that is
# then projected into perspective.
DECK_W, DECK_H = 1000.0, 620.0
KEYS = QRectF(60, 28, 880, 330)
PAD = QRectF(360, 392, 280, 190)


# Where the keyboard sits on the top-down laptop render: (left, top, scale)
# of the keyboard drawing within the chassis drawing.
UNLIT_KEYS = {"space"}  # the x16 R2 space bar has no backlight of its own
KEYBOARD_ON_LAPTOP = (238.0, 384.0, 0.6245)

_TOKEN = re.compile(r"[MLCHVZz]|-?\d*\.?\d+(?:[eE][-+]?\d+)?")


def parse_path(data: str, rect: list[float] | None = None) -> QPainterPath:
    """A XAML path string as a QPainterPath, stretched to rect [left, top, w, h] if given."""
    tokens = _TOKEN.findall(re.sub(r"^\s*F[01]", "", data))
    path, i, command = QPainterPath(), 0, "M"

    def number() -> float:
        nonlocal i
        i += 1
        return float(tokens[i - 1])

    while i < len(tokens):
        if tokens[i] in "MLCHVZz":
            command = tokens[i]
            i += 1
            if command in "Zz":
                path.closeSubpath()
            continue
        if command == "M":
            path.moveTo(number(), number())
            command = "L"
        elif command == "L":
            path.lineTo(number(), number())
        elif command == "C":
            path.cubicTo(number(), number(), number(), number(), number(), number())
        elif command == "H":
            path.lineTo(number(), path.currentPosition().y())
        elif command == "V":
            path.lineTo(path.currentPosition().x(), number())
        else:
            i += 1
    bounds = path.boundingRect()
    if rect and bounds.width() > 0 and bounds.height() > 0:
        fit = QTransform()
        fit.translate(rect[0], rect[1])
        fit.scale(rect[2] / bounds.width(), rect[3] / bounds.height())
        fit.translate(-bounds.left(), -bounds.top())
        path = fit.map(path)
    return path


class Model:
    """Dell's laptop renders and light outlines, when imported from a Windows install."""

    def __init__(self, keymap: dict[str, list[int]]) -> None:
        self.ok = False
        try:
            with open(os.path.join(devices.DIR, "model.json")) as handle:
                data = json.load(handle)
            chassis, keyboard = data["chassis"], data["keyboard"]
        except (OSError, ValueError, KeyError):
            return
        names = {led: name for name, leds in keymap.items() for led in leds}
        self.size = (chassis["width"], chassis["height"])
        self.images = {}
        for view, info in chassis["views"].items():
            self.images[view] = (QPixmap(os.path.join(devices.DIR, info["image"])), QRectF(*info["rect"]))
        self.shapes = []
        for shape in chassis["shapes"]:
            try:
                self.shapes.append((shape["view"], shape["leds"], parse_path(shape["path"], shape["rect"])))
            except (ValueError, IndexError):
                continue
        self.keyboard_size = (keyboard["width"], keyboard["height"])
        image = keyboard.get("image")
        self.keyboard_image = (QPixmap(os.path.join(devices.DIR, image["image"])), QRectF(*image["rect"])) if image else None
        self.keys = []  # (key name, rect, legend path or None)
        for led, key in keyboard["keys"].items():
            name = names.get(int(led))
            if not name:
                continue
            rect = QRectF(*key["rect"])
            glyph = None
            try:
                if key.get("glyph"):
                    glyph = parse_path(key["glyph"], key.get("glyph_rect"))
                    if not key.get("glyph_rect"):  # placed at run time on Windows: centre it
                        glyph.translate(rect.center() - glyph.boundingRect().center())
            except (ValueError, IndexError):
                glyph = None  # legend not given as a plain outline
            self.keys.append((name, rect, glyph))
        self.ok = bool(self.images and self.keys)


def kind_of(mode: str) -> str:
    """Preview style for an effect name."""
    name = mode.lower()
    for key in ("rainbow", "spectrum", "breath", "pulse", "morph", "scanner", "loop"):
        if key in name:
            return key
    return "static"


def preview(kind: str, c1: QColor, c2: QColor, position: float, phase: float) -> QColor:
    """Colour of a light at 0..1 position along its part, at 0..1 animation phase."""
    if kind == "rainbow":
        return QColor.fromHsvF((phase + position) % 1.0, 1.0, 1.0)
    if kind == "spectrum":
        return QColor.fromHsvF(phase % 1.0, 1.0, 1.0)
    if kind == "breath":
        return _mix(QColor(0, 0, 0), c1, 0.5 - 0.5 * math.cos(2 * math.pi * phase))
    if kind == "pulse":
        return c1 if (phase * 2) % 1.0 < 0.5 else QColor(0, 0, 0)
    if kind == "morph":
        return _mix(c1, c2, 0.5 - 0.5 * math.cos(2 * math.pi * phase))
    if kind in ("scanner", "loop"):
        head = phase if kind == "loop" else 1 - abs(2 * phase - 1)  # scanner bounces
        distance = abs(position - head)
        if kind == "loop":
            distance = min(distance, 1 - distance)
        return _mix(c1, QColor(0, 0, 0), min(1.0, distance * 5))
    return c1


def _rect_path(rect: QRectF, radius: float = 0) -> QPainterPath:
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    return path


def _mix(a: QColor, b: QColor, t: float) -> QColor:
    return QColor(round(a.red() + (b.red() - a.red()) * t),
                  round(a.green() + (b.green() - a.green()) * t),
                  round(a.blue() + (b.blue() - a.blue()) * t))


class Stage(QWidget):
    """Front view: keyboard and touchpad. Rear view: lid logo and light ring."""

    selected = pyqtSignal(str)  # a zone was clicked
    painted = pyqtSignal(str)  # a key was painted (paint mode)

    def __init__(self, config: dict, keymap: dict, chassis: lighting.Chassis) -> None:
        super().__init__()
        self.config, self.keymap, self.chassis = config, keymap, chassis
        self.model = Model(keymap)
        self.view = "3d" if self.model.ok else "front"
        self._keys_hit: list[tuple[QPainterPath, str]] = []
        self.yaw, self.pitch, self.zoom = -28.0, 30.0, 1.0
        self._target: tuple[float, float] | None = None
        self._faces: list = []
        self._screen: QPixmap | None = None
        self._fins: QPixmap | None = None
        self._under: QPixmap | None = None
        self._revision, self._animated, self._cache = 0, False, {}
        self._lattice: QPainterPath | None = None
        self._press = None
        self.zone = KEYBOARD
        self.paint_mode = False
        self._static: dict[str, QColor] = {}
        self._key_rects: list[tuple[QRectF, str, str]] = []
        self._deck = QTransform()
        self._hit: list[tuple[QPainterPath, str]] = []
        self._start = time.monotonic()
        self.setMinimumSize(560, 360)
        self.setMouseTracking(True)
        self._timer = QTimer(self, interval=33, timeout=self.update)
        self._build_keys()
        self.refresh()

    # --- data ---------------------------------------------------------------
    def part(self, hint: str) -> str:
        """Chassis part whose name matches hint (or the only part there is)."""
        for name in self.chassis.parts:
            if hint.lower() in name.lower():
                return name
        return next(iter(self.chassis.parts))

    def _build_keys(self) -> None:
        unit = KEYS.width() / layout.UNITS
        row_height = KEYS.height() / len(layout.ROWS)
        for line, row in enumerate(layout.ROWS):
            x = 0.0
            for label, name, width in row:
                self._key_rects.append((
                    QRectF(KEYS.left() + x * unit, KEYS.top() + line * row_height,
                           width * unit, row_height).adjusted(3, 3, -3, -3), name, label))
                x += width

    def refresh(self) -> None:
        """Settings changed: recompute static colours and (re)start the animation."""
        settings = self.config["keyboard"]
        static = dict(settings, mode="static") if settings["mode"] in lighting.kb_mod.EFFECTS else settings
        leds = lighting.keyboard_colors(static, self.keymap)
        self._static = {name: QColor(*leds[ids[0]]) for name, ids in self.keymap.items()}
        animated = kind_of(settings["mode"]) != "static" or any(
            kind_of(lighting.part_settings(self.config, part)["mode"]) != "static"
            for part in self.chassis.parts)
        self._animated = bool(animated and self.config["lights_on"])
        self._revision += 1  # textures drawn for the old settings are stale
        if (self._animated or getattr(self, "_target", None) is not None) and self.isVisible():
            self._timer.start()
        else:
            self._timer.stop()
        self.update()

    def hideEvent(self, event) -> None:  # nothing to animate for while in the tray
        self._timer.stop()
        super().hideEvent(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh()

    def _cached(self, name: str, build):
        """Textures only change with the settings unless an effect is animating."""
        if self._animated:
            return build()
        key = (name, self._revision, self.zone, self.paint_mode)
        if key not in self._cache:
            self._cache = {k: v for k, v in self._cache.items() if k[1:] == key[1:]}
            self._cache[key] = build()
        return self._cache[key]

    def set_view(self, view: str) -> None:
        self.view = view
        if view != "3d":
            self._target = None  # a glide in progress would keep the timer running
        self.refresh()

    def views(self) -> list[tuple[str, str]]:
        if self.model.ok:
            return [("3D", "3d"), ("Top", "laptop"), ("Keyboard", "keyboard"), ("Rear", "rear")]
        return [("Front", "front"), ("Rear", "rear")]

    def set_zone(self, zone: str) -> None:
        self.zone = zone
        rear = zone != KEYBOARD and "touchpad" not in zone.lower() and len(self.chassis.parts) > 1
        if self.view == "3d":  # stay in 3D and turn the laptop to show the part
            self._target = (205.0, 14.0) if rear else (-28.0, 30.0 if zone != KEYBOARD else 42.0)
            self._timer.start()
        elif rear:
            self.view = "rear"
        elif not self.model.ok:
            self.view = "front"
        else:
            self.view = "keyboard" if zone == KEYBOARD else "laptop"
        self.update()

    # --- colours ------------------------------------------------------------
    def _level(self) -> float:
        return (0.25 + 0.75 * self.config["brightness"] / 100) if self.config["lights_on"] else 0.0

    def _phase(self, speed: str) -> float:
        return ((time.monotonic() - self._start) / PERIOD.get(speed, 3.2)) % 1.0

    def _part_color(self, part: str, position: float) -> QColor:
        s = lighting.part_settings(self.config, part)
        color = preview(kind_of(s["mode"]), QColor(s["color"]), QColor(s["color2"]),
                        position, self._phase(s["speed"]))
        return _mix(QColor(0, 0, 0), color, self._level())

    def _key_color(self, name: str, position: float) -> QColor:
        if name in UNLIT_KEYS:
            return QColor(0, 0, 0)
        s = self.config["keyboard"]
        kind = kind_of(s["mode"]) if s["mode"] in lighting.kb_mod.EFFECTS else "static"
        base = self._static.get(name, QColor("#10141a"))
        color = base if kind == "static" else preview(
            kind, QColor(s["color"]), QColor(s["color2"]), position, self._phase(s["speed"]))
        return _mix(QColor(0, 0, 0), color, self._level())

    # --- painting -----------------------------------------------------------
    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        self._hit, self._keys_hit = [], []
        if self.model.ok:
            self._paint_model(p)
        elif self.view == "front":
            self._paint_front(p)
        else:
            self._paint_rear(p)

    # --- Dell's renders -----------------------------------------------------
    def _fit(self, width: float, height: float, margin: float = 10) -> QTransform:
        scale = min((self.width() - 2 * margin) / width, (self.height() - 2 * margin) / height)
        fit = QTransform()
        fit.translate((self.width() - width * scale) / 2, (self.height() - height * scale) / 2)
        fit.scale(scale, scale)
        return fit

    def _paint_keys(self, p: QPainter, transform: QTransform, caps: bool) -> list[tuple[QPainterPath, str]]:
        """Draw the keys (keyboard-drawing coordinates mapped by transform); return their outlines."""
        positions = layout.positions()
        outlines = []
        p.save()
        p.setTransform(transform, True)
        for name, rect, glyph in self.model.keys:
            color = self._key_color(name, positions.get(name, 0.5))
            lit = color.lightness() > 8
            box = rect.adjusted(3.5, 3.5, -3.5, -3.5)
            if lit:
                tint = QColor(color)
                tint.setAlpha(70 if caps else 110)
                p.setPen(QPen(color, 1.6) if caps else Qt.NoPen)
                p.setBrush(tint)
                p.drawRoundedRect(box, 5, 5)
            if glyph is not None and caps:
                p.setPen(Qt.NoPen)
                p.setBrush(_mix(color, QColor("#ffffff"), 0.55) if lit else QColor("#5b6675"))
                p.drawPath(glyph)
            outlines.append((transform.map(_rect_path(rect)), name))
        p.restore()
        return outlines

    def _draw_canvas(self, p: QPainter, view: str, outline: bool = True):
        """Draw the 'Top' or 'Back' render with its lights; the painter is in drawing coordinates.

        Returns ({zone: bounding rect}, key outlines), both in drawing coordinates.
        """
        model = self.model
        zones: dict[str, QRectF] = {}
        keys: list[tuple[QPainterPath, str]] = []
        if view in model.images:
            pixmap, rect = model.images[view]
            p.drawPixmap(rect, pixmap, QRectF(pixmap.rect()))
        if view == "Top":
            left, top, scale = KEYBOARD_ON_LAPTOP
            keyboard = QTransform()
            keyboard.translate(left, top)
            keyboard.scale(scale, scale)
            keys = self._paint_keys(p, keyboard, caps=False)
            zones[KEYBOARD] = keyboard.mapRect(QRectF(0, 0, *model.keyboard_size))
        ring = QRectF()
        for shape_view, leds, path in model.shapes:
            if shape_view == "Back" and len(leds) > 1:
                ring = ring.united(path.boundingRect())
        for shape_view, leds, path in model.shapes:
            zone = self._zone_of(leds) if shape_view == view else None
            if zone is None:
                continue  # other view, or the power button (left to the firmware)
            bounds = path.boundingRect()
            p.save()
            if "touchpad" in zone.lower():
                self._pad_light(p, bounds, zone, 5)
            elif len(leds) == 1:
                color = self._part_color(zone, 0.5)
                # The lid is matte: the logo glows, but nothing reflects around it.
                for width, alpha in ((5.0, 22), (2.4, 48)):
                    edge = QColor(color)
                    edge.setAlpha(alpha if color.lightness() > 8 else 0)
                    p.setPen(QPen(edge, width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                    p.setBrush(Qt.NoBrush)
                    p.drawPath(path)
                p.setPen(Qt.NoPen)
                p.setBrush(color)
                p.drawPath(path)
            else:  # a strip of the light ring: colour it LED by LED
                p.setClipPath(path, Qt.IntersectClip)
                p.setPen(Qt.NoPen)
                slices = len(leds)
                upper = bounds.center().y() < ring.center().y()
                for index in range(slices):
                    x = bounds.left() + bounds.width() * index / slices
                    across = (x + bounds.width() / slices / 2 - ring.left()) / max(1.0, ring.width())
                    p.setBrush(self._part_color(zone, across / 2 if upper else 1 - across / 2))
                    p.drawRect(QRectF(x, bounds.top(), bounds.width() / slices + 0.6, bounds.height()))
            p.restore()
            zones[zone] = zones.get(zone, QRectF()).united(bounds.adjusted(-8, -8, 8, 8))
        if outline and self.zone in zones:
            p.setPen(QPen(ACCENT, 2.2, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(zones[self.zone], 8, 8)
        return zones, keys

    def _paint_model(self, p: QPainter) -> None:
        model = self.model
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        if self.view == "3d":
            self._paint_3d(p)
            return
        if self.view == "keyboard":
            fit = self._fit(*model.keyboard_size, margin=14)
            if model.keyboard_image:
                p.save()
                p.setTransform(fit, True)
                pixmap, rect = model.keyboard_image
                p.drawPixmap(rect, pixmap, QRectF(pixmap.rect()))
                p.restore()
            self._keys_hit = [(fit.map(path), name) for path, name in self._paint_keys(p, fit, caps=True)]
            return
        fit = self._fit(*model.size)
        p.save()
        p.setTransform(fit, True)
        zones, keys = self._draw_canvas(p, "Back" if self.view == "rear" else "Top")
        p.restore()
        self._hit = [(fit.map(_rect_path(rect)), zone) for zone, rect in zones.items()]
        self._keys_hit = [(fit.map(path), name) for path, name in keys]

    # --- 3D model -----------------------------------------------------------
    # Regions of Dell's renders (drawing coordinates) used as textures.
    DECK = QRectF(182, 273, 746, 511)
    LID = QRectF(133, 104, 828, 564)
    REAR = QRectF(121.5, 694.5, 851, 43)
    VENTS = (QRectF(129, 700.5, 190, 31.5), QRectF(775, 700.5, 190, 31.5))  # honeycomb grilles in REAR
    SCREEN = [(82, 44), (1030, 44), (934, 235), (180, 235)]  # tilted screen in the top render
    TEXTURE_SCALE = 1.4

    def _texture(self, view: str, crop: QRectF, background: QColor = QColor(0, 0, 0, 0)):
        """Render a region of a view (with live lights) to a pixmap.

        The renders are transparent outside the laptop, which gives the model
        its rounded corners.
        """
        scale = self.TEXTURE_SCALE
        pixmap = QPixmap(int(crop.width() * scale), int(crop.height() * scale))
        pixmap.fill(background)
        painter = QPainter(pixmap)
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        painter.scale(scale, scale)
        painter.translate(-crop.left(), -crop.top())
        zones, _ = self._draw_canvas(painter, view)
        painter.end()
        return pixmap, zones

    def _rear_texture(self):
        """The rear bar: Dell's render with the vent grilles replaced by an open honeycomb."""
        pixmap, zones = self._texture("Back", self.REAR)
        if self._lattice is None:  # two interleaved rows of flat-topped hexagons
            self._lattice = QPainterPath()
            for vent in self.VENTS:
                radius = vent.height() / (2 * math.sqrt(3))
                column = 0
                while vent.left() + column * 1.5 * radius < vent.right() + radius:
                    cx = vent.left() + column * 1.5 * radius
                    for row in range(-1, 3):
                        cy = vent.top() + (row + (0.5 if column % 2 else 0.0)) * math.sqrt(3) * radius + radius * 0.87
                        hexagon = QPolygonF([QPointF(cx + radius * math.cos(math.radians(60 * k)),
                                                     cy + radius * math.sin(math.radians(60 * k))) for k in range(6)])
                        self._lattice.addPolygon(hexagon)
                        self._lattice.closeSubpath()
                    column += 1
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.scale(self.TEXTURE_SCALE, self.TEXTURE_SCALE)
        painter.translate(-self.REAR.left(), -self.REAR.top())
        for vent in self.VENTS:
            opening = _rect_path(vent, 13)
            painter.setCompositionMode(QPainter.CompositionMode_Clear)
            painter.fillPath(opening, Qt.black)
            painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
            painter.setClipPath(opening)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor("#1b1d20"), 3.4))
            painter.drawPath(self._lattice)
            painter.setPen(QPen(QColor("#44484d"), 1.7))
            painter.drawPath(self._lattice)
            painter.setClipping(False)
            painter.setPen(QPen(QColor("#2a2d31"), 2.2))
            painter.drawPath(opening)
        painter.end()
        return pixmap, zones

    def _fins_texture(self) -> QPixmap:
        """Cooling fins seen through the vents (made once)."""
        if self._fins is None:
            self._fins = QPixmap(380, 64)
            self._fins.fill(QColor("#08090a"))
            painter = QPainter(self._fins)
            for x in range(4, 380, 9):
                painter.fillRect(x, 6, 3, 52, QColor("#3a3d41"))
                painter.fillRect(x + 3, 6, 1, 52, QColor("#191b1d"))
            painter.end()
        return self._fins

    def _underside_texture(self, wide: float, deep: float, shelf_deep: float, radius: float) -> QPixmap:
        """The bottom cover, drawn from photos of the laptop (sizes in mm, made once).

        Rear of the laptop at the top. A raised foot ring surrounds the intake:
        hexagons of slits over the fans at the rear, plain metal towards the front.
        """
        if self._under is not None:
            return self._under
        k = 3.0  # pixels per mm
        self._under = QPixmap(round(wide * k), round(deep * k))
        self._under.fill(QColor(0, 0, 0, 0))
        g = QPainter(self._under)
        g.setRenderHint(QPainter.Antialiasing)
        g.scale(k, k)
        body = QPainterPath()
        body.moveTo(0, 0)
        body.lineTo(wide, 0)
        body.lineTo(wide, deep - radius)
        body.quadTo(wide, deep, wide - radius, deep)
        body.lineTo(radius, deep)
        body.quadTo(0, deep, 0, deep - radius)
        body.closeSubpath()
        g.setClipPath(body)
        metal = QLinearGradient(0, 0, wide, deep)
        metal.setColorAt(0, QColor("#c3c7cc"))
        metal.setColorAt(1, QColor("#aeb3b9"))
        g.fillRect(QRectF(0, 0, wide, deep), metal)
        g.setPen(QPen(QColor("#9da2a8"), 0.4))
        g.drawLine(QPointF(0, shelf_deep), QPointF(wide, shelf_deep))  # seam of the rear block
        g.setPen(Qt.NoPen)
        g.setBrush(QColor("#d9dcdf"))  # regulatory label
        g.drawRoundedRect(QRectF(wide / 2 - 62, shelf_deep * 0.3, 124, shelf_deep * 0.42), 1.5, 1.5)
        g.setBrush(QColor("#8d9298"))
        for index in range(9):
            g.drawRect(QRectF(wide / 2 - 56 + index * 12.6, shelf_deep * 0.42, 9, 0.7))
            g.drawRect(QRectF(wide / 2 - 56 + index * 12.6, shelf_deep * 0.56, 7, 0.7))

        ring = QRectF(16, shelf_deep + 7, wide - 32, deep - shelf_deep - 42)
        inner = ring.adjusted(9, 9, -9, -9)
        vents = QRectF(inner.left() + 5, inner.top() + 5, inner.width() - 10, inner.height() * 0.56)
        slit = QColor("#1a1c1f")
        size = 11.5  # hexagon radius: cells of slits separated by plain bars
        g.save()
        g.setClipRect(vents)
        column = 0
        while vents.left() + column * 1.5 * size < vents.right() + size:
            cx = vents.left() + column * 1.5 * size
            for row in range(-1, int(vents.height() / (math.sqrt(3) * size)) + 2):
                cy = vents.top() + (row + (0.5 if column % 2 else 0.0)) * math.sqrt(3) * size
                cell = QPainterPath()
                cell.addPolygon(QPolygonF([QPointF(cx + (size - 1.3) * math.cos(math.radians(60 * n)),
                                                   cy + (size - 1.3) * math.sin(math.radians(60 * n))) for n in range(6)]))
                cell.closeSubpath()
                g.save()
                g.setClipPath(cell, Qt.IntersectClip)
                x = cx - size
                while x < cx + size:
                    g.fillRect(QRectF(x, cy - size, 0.9, 2 * size), slit)
                    x += 2.1
                g.restore()
            column += 1
        g.restore()
        g.setBrush(Qt.NoBrush)  # the raised foot ring, lighter than the cover
        for color, width in (("#8f949a", 10.2), ("#eceef0", 8.6), ("#f8f9fa", 5.0)):
            g.setPen(QPen(QColor(color), width))
            g.drawRoundedRect(ring.adjusted(4.5, 4.5, -4.5, -4.5), 26, 26)
        g.setPen(Qt.NoPen)
        for left in (26, wide - 26 - 62):  # speaker grilles at the front corners
            x = left
            while x < left + 62:
                g.fillRect(QRectF(x, deep - 27, 0.9, 13), slit)
                x += 2.1
        for side in (5.5, wide - 5.5 - 9):  # intake slits along both sides, rear half
            z = shelf_deep + 12
            while z < shelf_deep + 12 + (deep - shelf_deep) * 0.5:
                g.fillRect(QRectF(side, z, 9, 0.9), slit)
                z += 2.1
        for x, z in ((9, shelf_deep + 4), (wide - 9, shelf_deep + 4), (wide / 2, shelf_deep + 4),
                     (11, deep - 11), (wide - 11, deep - 11), (wide / 2, deep - 8),
                     (9, shelf_deep + (deep - shelf_deep) * 0.62), (wide - 9, shelf_deep + (deep - shelf_deep) * 0.62)):
            g.setBrush(QColor("#7b8086"))
            g.drawEllipse(QPointF(x, z), 1.5, 1.5)
            g.setBrush(QColor("#3c4045"))
            g.drawEllipse(QPointF(x, z), 0.7, 0.7)
        g.end()
        return self._under

    def _screen_texture(self) -> QPixmap:
        """The screen, straightened out of the top render (made once)."""
        if self._screen is None:
            pixmap, rect = self.model.images["Top"]
            target = QPixmap(828, 568)
            target.fill(QColor(0, 0, 0, 0))
            painter = QPainter(target)
            painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            shape = QPainterPath()  # rounded top corners, square at the hinge
            shape.addRoundedRect(QRectF(0, 0, 828, 620), 21, 21)
            painter.setClipPath(shape)
            painter.fillRect(target.rect(), QColor("#05070a"))
            unwarp = QTransform()
            source = QPolygonF([QPointF(x, y) for x, y in self.SCREEN])
            corners = QPolygonF([QPointF(0, 0), QPointF(828, 0), QPointF(828, 568), QPointF(0, 568)])
            if QTransform.quadToQuad(source, corners, unwarp):
                painter.setTransform(unwarp)
                painter.drawPixmap(rect, pixmap, QRectF(pixmap.rect()))
            painter.end()
            self._screen = target
        return self._screen

    @staticmethod
    def _rounded(left: float, right: float, top: float, bottom: float, radius_top: float,
                 radius_bottom: float, steps: int = 7) -> list[tuple[float, float]]:
        """Outline of a rectangle with rounded corners, clockwise from the top-left (y grows down)."""
        points = []
        for cx, cy, radius, start in (
                (right - radius_top, top + radius_top, radius_top, -90),
                (right - radius_bottom, bottom - radius_bottom, radius_bottom, 0),
                (left + radius_bottom, bottom - radius_bottom, radius_bottom, 90),
                (left + radius_top, top + radius_top, radius_top, 180)):
            count = steps if radius > 0 else 0
            for step in range(count + 1):
                angle = math.radians(start + 90 * step / max(1, count))
                points.append((cx + radius * math.cos(angle), cy + radius * math.sin(angle)))
        return points

    def _paint_3d(self, p: QPainter) -> None:
        if self._target is not None:  # glide towards the requested viewpoint
            yaw = (self._target[0] - self.yaw + 180) % 360 - 180
            pitch = self._target[1] - self.pitch
            if abs(yaw) < 0.6 and abs(pitch) < 0.6:
                self._target = None
                self.refresh()
            else:
                self.yaw += yaw * 0.18
                self.pitch += pitch * 0.18
        # Dell's published size, in mm. The split of the 18.57 mm height between
        # base and lid, and the corner radii, are estimates; the deck depth follows
        # from the render (which also gives a 113 x 66 mm touchpad against the
        # published 112 x 65).
        width, depth, tall, lid_thick = 364.81, 289.98, 18.57, 6.0
        unit = self.DECK.width() / width  # drawing units per mm
        deck_depth = self.DECK.height() / unit  # ~250 mm; the rest is the rear shelf
        half, height = width / 2 * unit, (tall - lid_thick) * unit
        front, back = deck_depth / 2 * unit, -deck_depth / 2 * unit
        shelf = back - (depth - deck_depth) * unit
        lean = math.radians(108)
        along = (0.0, math.sin(lean), math.cos(lean))  # up the lid from the hinge
        behind = (0.0, along[2], -along[1])  # out of the lid's back
        length, thick = deck_depth * unit, lid_thick * unit

        def lid_point(x: float, up: float, out: float):
            return (x, height + along[1] * up + behind[1] * out, back + along[2] * up + behind[2] * out)

        deck, deck_zones = self._cached("deck", lambda: self._texture("Top", self.DECK))
        lid, lid_zones = self._cached("lid", lambda: self._texture("Back", self.LID))
        rear, rear_zones = self._cached("rear", self._rear_texture)
        silver, dark = QColor("#c9cdd2"), QColor("#2a2e33")
        # Behind the hinge the chassis rises to the full height: the rear bar
        # with the ports and vents is 364.81 x 18.57 mm.
        full = tall * unit
        riser = back - 8 * unit  # the hinge sits in a gap in front of it
        faces = [  # corners as seen from outside: top-left, top-right, bottom-right, bottom-left
            ([(-half, height, back), (half, height, back), (half, height, front), (-half, height, front)], deck, (self.DECK, deck_zones)),
            ([(-half, height, riser), (half, height, riser), (half, height, back), (-half, height, back)], dark, None),
            ([(-half, full, shelf), (half, full, shelf), (half, full, riser), (-half, full, riser)], silver, None, "shelf"),
            ([(-half, full, riser), (half, full, riser), (half, height, riser), (-half, height, riser)], dark, None, "shelf"),
            ([(half, full, riser), (half, full, shelf), (half, height, shelf), (half, height, riser)], silver, None, "shelf"),
            ([(-half, full, shelf), (-half, full, riser), (-half, height, riser), (-half, height, shelf)], silver, None, "shelf"),
            ([(half, full, shelf), (-half, full, shelf), (-half, 0, shelf), (half, 0, shelf)], rear, (self.REAR, rear_zones), "near"),
            ([lid_point(-half, length, 0), lid_point(half, length, 0), lid_point(half, 0, 0), lid_point(-half, 0, 0)],
             self._screen_texture(), None),
            ([lid_point(half, length, thick), lid_point(-half, length, thick), lid_point(-half, 0, thick), lid_point(half, 0, thick)],
             lid, (self.LID, lid_zones)),
        ]
        # The vents are recessed: fins 7 mm inside, with walls around the opening.
        inside = shelf + 7 * unit
        for vent in self.VENTS if math.cos(math.radians(self.yaw)) < 0 else ():  # only seen from behind
            x_left = half - (vent.left() - self.REAR.left()) / self.REAR.width() * 2 * half
            x_right = half - (vent.right() - self.REAR.left()) / self.REAR.width() * 2 * half
            y_top = full - (vent.top() - self.REAR.top()) / self.REAR.height() * full
            y_low = full - (vent.bottom() - self.REAR.top()) / self.REAR.height() * full
            faces.append(([(x_left, y_top, inside), (x_right, y_top, inside), (x_right, y_low, inside), (x_left, y_low, inside)],
                          self._fins_texture(), None))
            wall = QColor("#26292d")
            for x1, y1, x2, y2 in ((x_left, y_top, x_right, y_top), (x_right, y_low, x_left, y_low),
                                   (x_left, y_low, x_left, y_top), (x_right, y_top, x_right, y_low)):
                faces.append(([(x1, y1, shelf), (x2, y2, shelf), (x2, y2, inside), (x1, y1, inside)], wall, None, "two"))
        # The base: walls follow the rounded outline and curve inwards towards
        # the underside (height fraction, inset in mm), like the real chassis.
        profile = ((1.0, 0.0), (0.55, 0.5), (0.28, 2.0), (0.10, 4.5), (0.0, 8.0))
        rings = [(height * level, self._rounded(-half + inset * unit, half - inset * unit, shelf,
                                                front - inset * unit, 0, max(2.0, 12 - inset) * unit))
                 for level, inset in profile]
        for (y_top, upper), (y_low, lower) in zip(rings, rings[1:]):
            for index in range(len(upper)):
                following = (index + 1) % len(upper)
                (x1, z1), (x2, z2) = upper[index], upper[following]
                if z1 == shelf and z2 == shelf:
                    continue  # the rear face carries the light-bar texture
                (x3, z3), (x4, z4) = lower[index], lower[following]
                faces.append(([(x2, y_top, z2), (x1, y_top, z1), (x3, y_low, z3), (x4, y_low, z4)], silver, None))
        edge = half - profile[-1][1] * unit  # the bottom cover, seen from below
        low_front = front - profile[-1][1] * unit
        cover = self._underside_texture((2 * edge) / unit, (low_front - shelf) / unit, (back - shelf) / unit,
                                        max(2.0, 12 - profile[-1][1]))
        faces.append(([(edge, 0.0, shelf), (-edge, 0.0, shelf), (-edge, 0.0, low_front), (edge, 0.0, low_front)],
                      cover, None))
        # Vent slits in the side walls, along the rear half (as on the real chassis).
        slit_top, slit_low = height * 0.86, height * 0.60
        for side in (-1, 1):
            if side * math.sin(math.radians(self.yaw)) >= 0.05:
                continue  # that wall faces away (cheap test; saves ~100 polygons)
            x = side * (half + 0.3)
            z = back + 10 * unit
            while z < back + 118 * unit:
                corners = [(x, slit_top, z), (x, slit_top, z + 1.1 * unit), (x, slit_low, z + 1.1 * unit), (x, slit_low, z)]
                faces.append((corners if side < 0 else corners[::-1], QColor("#17191c"), None, "decal"))
                z += 2.6 * unit
        lid_outline = self._rounded(-half, half, 0, length, 9 * unit, 0)
        for index, (x1, v1) in enumerate(lid_outline):
            x2, v2 = lid_outline[(index + 1) % len(lid_outline)]
            faces.append(([lid_point(x2, length - v2, 0), lid_point(x1, length - v1, 0),
                           lid_point(x1, length - v1, thick), lid_point(x2, length - v2, thick)], silver, None))

        yaw, pitch = math.radians(self.yaw), math.radians(self.pitch)
        size = min(self.width() / 1.25, self.height()) / 1020 * self.zoom
        centre = QPointF(self.width() / 2, self.height() / 2 + 20 * size)

        def turn(point):
            x, y, z = point[0], point[1] - 160, point[2] + 50
            x, z = x * math.cos(yaw) + z * math.sin(yaw), -x * math.sin(yaw) + z * math.cos(yaw)
            return x, y * math.cos(pitch) - z * math.sin(pitch), y * math.sin(pitch) + z * math.cos(pitch)

        def flat(x, y, z):
            return QPointF(centre.x() + 2200 * x / (2200 - z) * size, centre.y() - 2200 * y / (2200 - z) * size)

        light = (-0.33, 0.58, 0.74)
        drawn = []
        for corners, surface, zones, *flags in faces:
            turned = [turn(corner) for corner in corners]
            points = [flat(*corner) for corner in turned]
            count = len(points)
            area = sum(points[i].x() * points[(i + 1) % count].y() - points[(i + 1) % count].x() * points[i].y()
                       for i in range(count))
            if "decal" in flags:
                area = abs(area)  # visibility was decided when it was added
            if area <= 0 and "two" not in flags:
                continue  # facing away
            if area <= 0:
                points.reverse()
            u = [turned[1][i] - turned[0][i] for i in range(3)]
            v = [turned[count // 2 + 1][i] - turned[0][i] for i in range(3)]
            normal = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
            size_n = math.sqrt(sum(c * c for c in normal)) or 1.0
            if normal[2] < 0:
                size_n = -size_n
            lit = max(0.0, sum(normal[i] / size_n * light[i] for i in range(3)))
            depths = [c[2] for c in turned]
            if "decal" in flags:
                nearness = 1e6  # thin details drawn over the wall they sit on
            elif "near" in flags or ("shelf" in flags and math.cos(yaw) < 0):
                nearness = max(depths)  # seen from behind, the rear block is in front of the lid
            elif "shelf" in flags:
                nearness = min(depths)  # from the front it is hidden behind the lid
            else:
                nearness = sum(depths) / count
            drawn.append((nearness, QPolygonF(points), surface, zones, 0.38 + 0.62 * lit))
        self._faces = []
        for _, polygon, surface, zones, brightness in sorted(drawn, key=lambda face: face[0]):
            if isinstance(surface, QPixmap):
                mapping = QTransform()
                source = QPolygonF([QPointF(0, 0), QPointF(surface.width(), 0),
                                    QPointF(surface.width(), surface.height()), QPointF(0, surface.height())])
                if not QTransform.quadToQuad(source, polygon, mapping):
                    continue
                p.save()
                p.setTransform(mapping, True)
                p.drawPixmap(0, 0, surface)
                p.restore()
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(0, 0, 0, int((1 - brightness) * 150)))
                p.drawPolygon(polygon)
                self._faces.append((polygon, mapping, zones))
            else:
                color = _mix(QColor(0, 0, 0), surface, brightness)
                p.setPen(QPen(color, 0.8))
                p.setBrush(color)
                p.drawPolygon(polygon)
                self._faces.append((polygon, None, None))

    def _zone_at_3d(self, pos) -> str | None:
        for polygon, mapping, zones in reversed(self._faces):
            if not polygon.containsPoint(QPointF(pos), Qt.OddEvenFill):
                continue
            if mapping is None or zones is None:
                return None
            crop, rects = zones
            inverse, ok = mapping.inverted()
            if not ok:
                return None
            point = inverse.map(QPointF(pos)) / self.TEXTURE_SCALE + crop.topLeft()
            for zone, rect in rects.items():
                if rect.contains(point):
                    return zone
            return next(iter(rects), None) if crop != self.DECK else KEYBOARD
        return None

    def _zone_of(self, leds: list[int]) -> str | None:
        for name, members in self.chassis.parts.items():
            if set(leds) & set(members):
                return name
        return None

    def _glow(self, p: QPainter, path: QPainterPath, color: QColor, width: float) -> None:
        if color.lightness() < 8:
            return
        for scale, alpha in ((3.2, 26), (2.0, 50), (1.0, 235)):
            pen_color = QColor(color)
            pen_color.setAlpha(alpha)
            p.setPen(QPen(pen_color, width * scale, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)

    def _outline(self, p: QPainter, path: QPainterPath, zone: str) -> None:
        if zone == self.zone:
            p.setPen(QPen(ACCENT, 1.6, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)

    def _paint_front(self, p: QPainter) -> None:
        w, h = self.width(), self.height()
        scale = min(w / 1000, h / 640)
        ox, oy = (w - 1000 * scale) / 2, (h - 640 * scale) / 2

        def pt(x, y):
            return QPointF(ox + x * scale, oy + y * scale)

        # Screen, tilted back.
        screen = QPolygonF([pt(205, 14), pt(795, 14), pt(832, 250), pt(168, 250)])
        gradient = QLinearGradient(pt(0, 14), pt(0, 250))
        gradient.setColorAt(0, QColor("#141a22"))
        gradient.setColorAt(1, QColor("#0a0d12"))
        p.setPen(QPen(QColor("#2b3440"), 1.2))
        p.setBrush(gradient)
        p.drawPolygon(screen)
        inner = QPolygonF([pt(217, 26), pt(783, 26), pt(816, 238), pt(184, 238)])
        glass = QLinearGradient(pt(200, 26), pt(800, 238))
        glass.setColorAt(0, QColor("#0c1118"))
        glass.setColorAt(0.5, QColor("#111a26"))
        glass.setColorAt(1, QColor("#080b10"))
        p.setPen(Qt.NoPen)
        p.setBrush(glass)
        p.drawPolygon(inner)

        # Deck, receding towards the hinge.
        deck = QPolygonF([pt(168, 256), pt(832, 256), pt(985, 622), pt(15, 622)])
        source = QPolygonF([QPointF(0, 0), QPointF(DECK_W, 0), QPointF(DECK_W, DECK_H), QPointF(0, DECK_H)])
        transform = QTransform()
        QTransform.quadToQuad(source, deck, transform)
        self._deck = transform
        body = QLinearGradient(pt(0, 256), pt(0, 622))
        body.setColorAt(0, QColor("#10151c"))
        body.setColorAt(1, QColor("#1a212b"))
        p.setPen(QPen(QColor("#2b3440"), 1.2))
        p.setBrush(body)
        p.drawPolygon(deck)
        p.setPen(QPen(QColor("#05070a"), 3 * scale))
        p.drawLine(pt(168, 253), pt(832, 253))  # hinge shadow

        p.save()
        p.setTransform(transform, True)
        font = QFont(self.font())
        font.setPixelSize(14)
        font.setBold(True)
        p.setFont(font)
        positions = layout.positions()
        for rect, name, label in self._key_rects:
            lit = name in self.keymap
            color = self._key_color(name, positions[name]) if lit else QColor("#0c1015")
            halo = QColor(color)
            halo.setAlpha(60)
            p.setPen(Qt.NoPen)
            if lit and color.lightness() > 8:
                p.setBrush(halo)
                p.drawRoundedRect(rect.adjusted(-3, -3, 3, 3), 8, 8)
            p.setBrush(QColor("#0b0e13"))
            p.drawRoundedRect(rect, 6, 6)
            p.setPen(QPen(color if lit else QColor("#222a34"), 2.0))
            p.setBrush(_mix(QColor("#0b0e13"), color, 0.42))
            p.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 6, 6)
            p.setPen(QColor("#ffffff") if lit and color.lightness() > 8 else QColor("#4a5462"))
            p.drawText(rect, Qt.AlignCenter, label)

        # Touchpad with its light border.
        touchpad = self.part("Touchpad")
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#0d1117"))
        p.drawRoundedRect(PAD, 12, 12)
        self._pad_light(p, PAD, touchpad, 12)
        p.restore()

        keys_path, pad_path = QPainterPath(), QPainterPath()
        keys_path.addRoundedRect(KEYS.adjusted(-10, -10, 10, 10), 10, 10)
        pad_path.addRoundedRect(PAD.adjusted(-10, -10, 10, 10), 14, 14)
        for path, zone in ((transform.map(keys_path), KEYBOARD), (transform.map(pad_path), touchpad)):
            self._hit.append((path, zone))
            self._outline(p, path, zone)

    def _pad_light(self, p: QPainter, r: QRectF, zone: str, radius: float) -> None:
        """The whole touchpad surface glows; moving effects sweep it from left to right."""
        steps = 8
        colors = [self._part_color(zone, 1 - index / steps) for index in range(steps + 1)]
        if max(color.lightness() for color in colors) < 8:
            return
        light = QLinearGradient(r.topLeft(), r.topRight())
        for index, color in enumerate(colors):
            light.setColorAt(index / steps, color)
        shape = QPainterPath()
        shape.addRoundedRect(r, radius, radius)
        p.save()
        p.setPen(Qt.NoPen)
        p.setOpacity(0.25)  # soft spill onto the palm rest
        halo = QPainterPath()
        halo.addRoundedRect(r.adjusted(-4, -4, 4, 4), radius + 4, radius + 4)
        p.setBrush(light)
        p.drawPath(halo)
        p.setOpacity(0.92)
        p.drawPath(shape)
        p.setOpacity(1.0)
        sheen = QLinearGradient(r.topLeft(), r.bottomLeft())  # a little depth on the glass
        sheen.setColorAt(0, QColor(255, 255, 255, 34))
        sheen.setColorAt(0.5, QColor(255, 255, 255, 0))
        sheen.setColorAt(1, QColor(0, 0, 0, 46))
        p.setBrush(sheen)
        p.drawPath(shape)
        p.restore()

    def _paint_rear(self, p: QPainter) -> None:
        w, h = self.width(), self.height()
        scale = min(w / 1000, h / 640)
        ox, oy = (w - 1000 * scale) / 2, (h - 640 * scale) / 2

        def pt(x, y):
            return QPointF(ox + x * scale, oy + y * scale)

        # Lid seen from behind.
        lid = QPolygonF([pt(150, 40), pt(850, 40), pt(905, 420), pt(95, 420)])
        gradient = QLinearGradient(pt(0, 40), pt(0, 420))
        gradient.setColorAt(0, QColor("#1b222c"))
        gradient.setColorAt(1, QColor("#10151c"))
        p.setPen(QPen(QColor("#2b3440"), 1.2))
        p.setBrush(gradient)
        p.drawPolygon(lid)

        # Alien head logo.
        head_zone = self.part("Alien Head")
        color = self._part_color(head_zone, 0.5)
        centre = pt(500, 215)
        halo = QRadialGradient(centre, 95 * scale)
        tint = QColor(color)
        tint.setAlpha(90)
        halo.setColorAt(0, tint)
        halo.setColorAt(1, QColor(0, 0, 0, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(halo)
        p.drawEllipse(centre, 95 * scale, 95 * scale)
        head = self._head_path(centre, 1.25 * scale)
        p.setBrush(color if color.lightness() > 8 else QColor("#232b36"))
        p.drawPath(head)
        hit = QPainterPath()
        hit.addEllipse(centre, 62 * scale, 62 * scale)
        self._hit.append((hit, head_zone))
        self._outline(p, hit, head_zone)

        # Rear thermal shelf with the light ring ("stadium").
        shelf = QRectF(pt(70, 440), pt(930, 600))
        p.setPen(QPen(QColor("#2b3440"), 1.2))
        p.setBrush(QColor("#0d1117"))
        p.drawRoundedRect(shelf, 26 * scale, 26 * scale)
        ring = QRectF(pt(120, 468), pt(880, 572))
        stadium = self.part("Stadium")
        for index, (a, b) in enumerate(self._ring_segments(ring)):
            segment = QPainterPath(a)
            segment.lineTo(b)
            self._glow(p, segment, self._part_color(stadium, index / 50), 3.0 * scale)
        hit = QPainterPath()
        hit.addRoundedRect(shelf, 26 * scale, 26 * scale)
        self._hit.append((hit, stadium))
        self._outline(p, hit, stadium)
        p.setPen(QColor("#39424e"))
        for x in range(190, 820, 26):  # vent slats
            p.drawLine(pt(x, 500), pt(x + 10, 540))

    @staticmethod
    def _ring_segments(rect: QRectF, count: int = 50) -> list[tuple[QPointF, QPointF]]:
        """Split a pill-shaped outline into equal segments, clockwise from the top centre."""
        radius = rect.height() / 2
        straight = rect.width() - 2 * radius
        total = 2 * straight + 2 * math.pi * radius

        def at(distance: float) -> QPointF:
            d = (distance + straight / 2) % total
            if d < straight:
                return QPointF(rect.left() + radius + d, rect.top())
            d -= straight
            if d < math.pi * radius:
                angle = -math.pi / 2 + d / radius
                return QPointF(rect.right() - radius + radius * math.cos(angle),
                               rect.center().y() + radius * math.sin(angle))
            d -= math.pi * radius
            if d < straight:
                return QPointF(rect.right() - radius - d, rect.bottom())
            d -= straight
            angle = math.pi / 2 + d / radius
            return QPointF(rect.left() + radius + radius * math.cos(angle),
                           rect.center().y() + radius * math.sin(angle))

        step = total / count
        return [(at(i * step + step * 0.12), at((i + 1) * step - step * 0.12)) for i in range(count)]

    @staticmethod
    def _head_path(centre: QPointF, s: float) -> QPainterPath:
        def q(x, y):
            return QPointF(centre.x() + (x - 32) * s, centre.y() + (y - 32) * s)

        path = QPainterPath(q(32, 4))
        path.cubicTo(q(54, 4), q(60, 22), q(54, 36))
        path.cubicTo(q(49, 48), q(40, 60), q(32, 60))
        path.cubicTo(q(24, 60), q(15, 48), q(10, 36))
        path.cubicTo(q(4, 22), q(10, 4), q(32, 4))
        for sign in (-1, 1):
            eye = QPainterPath(q(32 + sign * 5, 38))
            eye.cubicTo(q(32 + sign * 8, 30), q(32 + sign * 18, 22), q(32 + sign * 21, 24))
            eye.cubicTo(q(32 + sign * 22, 33), q(32 + sign * 12, 40), q(32 + sign * 5, 38))
            path = path.subtracted(eye)
        return path

    # --- interaction --------------------------------------------------------
    def _key_at(self, pos) -> str | None:
        if self.model.ok:
            for path, name in self._keys_hit:
                if path.contains(QPointF(pos)):
                    return name
            return None
        inverse, ok = self._deck.inverted()
        if not ok:
            return None
        point = inverse.map(QPointF(pos))
        for rect, name, _ in self._key_rects:
            if rect.contains(point) and name in self.keymap:
                return name
        return None

    def mousePressEvent(self, event) -> None:
        self._press = (event.pos(), event.pos(), False)
        if self.view == "3d":
            return
        self._select(next((zone for path, zone in self._hit if path.contains(QPointF(event.pos()))), None))
        self.mouseMoveEvent(event)

    def _select(self, zone: str | None) -> None:
        if zone and zone != self.zone:
            self.zone = zone
            self.selected.emit(zone)
            self.update()

    def mouseMoveEvent(self, event) -> None:
        if not event.buttons() & Qt.LeftButton:
            return
        if self.view == "3d" and self._press:
            start, last, moved = self._press
            delta = event.pos() - last
            moved = moved or (event.pos() - start).manhattanLength() > 4
            if moved:
                self._target = None
                self.yaw = (self.yaw + delta.x() * 0.45) % 360
                self.pitch = max(-70.0, min(85.0, self.pitch + delta.y() * 0.35))
                self.update()
            self._press = (start, event.pos(), moved)
        elif self.view != "rear" and self.paint_mode and self.zone == KEYBOARD:
            name = self._key_at(event.pos())
            if name:
                self.painted.emit(name)

    def mouseReleaseEvent(self, event) -> None:
        if self.view == "3d" and self._press and not self._press[2]:
            self._select(self._zone_at_3d(event.pos()))
        self._press = None

    def wheelEvent(self, event) -> None:
        if self.view == "3d":
            notches = event.angleDelta().y() / 120  # touchpads send many small steps
            if notches:
                self.zoom = max(0.6, min(1.9, self.zoom * 1.1 ** notches))
                self.update()
