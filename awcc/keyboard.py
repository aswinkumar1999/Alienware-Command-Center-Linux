# SPDX-License-Identifier: GPL-3.0-or-later
"""Alienware notebook per-key RGB keyboard (Darfon 0d62:*).

64-byte feature reports with report id 0xCC. The command sequences follow
what Dell's Windows software sends to this keyboard family.
"""

from __future__ import annotations

import time

from .hidraw import HidRaw, find_hidraw

VENDOR = 0x0D62
REPORT_ID = 0xCC
REPORT_SIZE = 64

COLUMNS = 20  # LED ids run in rows of 20
MAX_KEY_ID = 139  # the firmware's per-LED table has 140 entries

MODE_CUSTOM = 0x8C  # status byte while per-key colours are active

# Built-in animations: name -> (effect, colour flag, colours used,
# (speed, parameter) for fast / medium / slow).
EFFECTS = {
    "breathing": (0x02, 0, 1, ((1, 2), (7, 5), (9, 6))),
    "spectrum": (0x0E, 1, 0, ((2, 4), (6, 1), (7, 2))),
    "rainbow wave": (0x03, 1, 0, ((2, 2), (5, 5), (9, 6))),
    "scanner": (0x0A, 0, 1, ((4, 5), (7, 6), (0x0F, 7))),
}
SPEEDS = ("fast", "medium", "slow")

RGB = tuple[int, int, int]


class Keyboard:
    def __init__(self) -> None:
        path, self.product = find_hidraw(VENDOR)
        self.dev = HidRaw(path)

    def close(self) -> None:
        self.dev.close()

    def _write(self, *command: int, at: dict[int, bytes] | None = None) -> None:
        report = bytearray(REPORT_SIZE)
        report[0] = REPORT_ID
        report[1:1 + len(command)] = bytes(command)
        for position, data in (at or {}).items():
            report[position:position + len(data)] = data
        self.dev.set_feature(bytes(report))

    def _query(self, command: int) -> bytes:
        self._write(command)
        time.sleep(0.02)
        return self.dev.get_feature(REPORT_ID, REPORT_SIZE)

    def status(self) -> int:
        return self._query(0x94)[2]

    def _prepare(self) -> None:
        """Stop a running per-key animation so a new one can be defined."""
        if self.status() == MODE_CUSTOM:
            self._write(0x8C, 0x10)
            for slot in (1, 2, 5, 8, 9, 0x0E):
                self._write(0x8C, 0x01, slot)

    def _brightness(self, percent: int, color: RGB = (0, 0, 0)) -> None:
        percent = max(0, min(100, percent))
        level = percent * 255 // 100
        self._write(0x8B, 0x01, level, 0x00, *color)
        self._write(0x83, 0x38, 0x9C, min(level, 0xFE))

    def set_effect(self, name: str, speed: str, color: RGB, brightness: int) -> None:
        """Play a built-in animation ('static' shows one colour on every key)."""
        self._prepare()
        if name == "static":
            effect, flag, pace = 0x01, 0, (1, 1)  # Dell: effect 1 = fixed colour
        else:
            effect, flag, _, paces = EFFECTS[name]
            pace = paces[SPEEDS.index(speed)]
        report = bytearray(21)
        report[0:8] = bytes((effect, pace[0], 0, 0, 1, 1, 1, flag))  # bytes 2..9
        report[8:14] = bytes((*color, *color))  # bytes 10..15
        report[14] = pace[1]  # byte 16
        self._write(0x80, at={2: bytes(report)})
        self._brightness(brightness)

    def set_colors(self, colors: dict[int, RGB], brightness: int) -> None:
        """Static per-key colours: {LED id: (r, g, b)}."""
        self._prepare()
        self._query(0x93)
        colors = {led: rgb for led, rgb in colors.items() if 0 <= led <= MAX_KEY_ID}
        enabled = bytearray(MAX_KEY_ID + 1)
        for led in colors:
            enabled[led] = 1
        for command, start in ((0x05, 0), (0x06, 60), (0x07, 120)):
            self._write(0x8C, command, 0x00, at={4: bytes(enabled[start:start + 60])})
        first = next(iter(colors.values()), (0, 0, 0))
        self._write(0x8C, 0x01, 0x01, 0x01, 0x00, 0x00, 0x01, 0x01, 0x01,  # looped
                    at={11: bytes((*first, *first, 1))})
        items = list(colors.items())
        for start in range(0, len(items), 15):
            blocks = b"".join(bytes((led + 1, *rgb)) for led, rgb in items[start:start + 15])
            self._write(0x8C, 0x02, 0x00, at={4: blocks})
        self._write(0x8C, 0x13)
        self._brightness(brightness, first)
