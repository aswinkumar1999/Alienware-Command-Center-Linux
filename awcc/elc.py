# SPDX-License-Identifier: GPL-3.0-or-later
"""Alienware AW-ELC chassis light controller (AlienFX "API v4", 187c:0550/0551).

Protocol ported from tr1xem/alienfx-linux (a port of T-Troll/alienfx-tools)
and JakeLaney/alien-lights, both GPL-3.0.

Only volatile animations (slot 0xffff) are used: nothing here writes the
controller's flash, so a reboot always returns to the firmware defaults.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from .hidraw import HidRaw, find_hidraw

VENDOR = 0x187C
PRODUCTS = (0x0550, 0x0551)
REPORT_SIZE = 33
INTER_COMMAND_DELAY = 0.01  # pause between a command and reading its reply

CMD_REPORT = 0x20
CMD_USER_ANIMATION = 0x21
CMD_SELECT_ZONES = 0x23
CMD_ADD_ACTION = 0x24
CMD_DIM = 0x26

ANIM_NEW = 0x0001
ANIM_FINISH_PLAY = 0x0003
SLOT_VOLATILE = 0xFFFF

MODE_COLOR = 0
MODE_PULSE = 1
MODE_MORPH = 2

ZONES_PER_PACKET = 28
RGB = tuple[int, int, int]


@dataclass(frozen=True)
class Action:
    mode: int
    duration: int  # ms
    tempo: int
    color: RGB


class ELC:
    def __init__(self) -> None:
        path, self.product = find_hidraw(VENDOR, PRODUCTS)
        self.dev = HidRaw(path)
        self._use_ioctl = True
        self.platform = 0
        self.zone_count = 0

    def close(self) -> None:
        self.dev.close()

    def transfer(self, payload: bytes, delay: float = INTER_COMMAND_DELAY) -> bytes:
        report = bytes([0]) + payload.ljust(REPORT_SIZE, b"\0")  # report id 0
        if self._use_ioctl:
            try:
                self.dev.set_output(report)
                time.sleep(delay)
                return self.dev.get_input(0, REPORT_SIZE + 1)[1:]
            except OSError:
                self._use_ioctl = False  # fall back to the interrupt endpoints
        self.dev.drain()
        self.dev.write(report)
        time.sleep(delay)
        return self.dev.read(REPORT_SIZE, 0.5)

    def firmware(self) -> str:
        r = self.transfer(bytes((0x03, CMD_REPORT, 0x00)))
        return f"{r[3]}.{r[4]}.{r[5]}" if len(r) > 5 else "?"

    def configuration(self) -> tuple[int, int]:
        """Return (platform id, zone count) as reported by the controller."""
        r = self.transfer(bytes((0x03, CMD_REPORT, 0x02)))
        if len(r) < 6 or r[1] != CMD_REPORT or not r[5]:
            raise RuntimeError(f"unexpected AW-ELC config reply: {r[:8].hex()}")
        self.platform, self.zone_count = (r[3] << 8) | r[4], r[5]
        return self.platform, self.zone_count

    def _animation(self, sub: int, delay: float = INTER_COMMAND_DELAY) -> None:
        self.transfer(
            bytes((0x03, CMD_USER_ANIMATION, sub >> 8, sub & 0xFF,
                   SLOT_VOLATILE >> 8, SLOT_VOLATILE & 0xFF)),
            delay,
        )

    def _series(self, zones: list[int]) -> None:
        """Start a looped series; long zone lists continue on further pages."""
        for page, start in enumerate(range(0, len(zones), ZONES_PER_PACKET)):
            chunk = zones[start:start + ZONES_PER_PACKET]
            self.transfer(bytes((0x03, CMD_SELECT_ZONES, 0x01, page, len(chunk))) + bytes(chunk))

    def _add_actions(self, actions: tuple[Action, ...]) -> None:
        for start in range(0, len(actions), 3):
            payload = bytearray((0x03, CMD_ADD_ACTION))
            for a in actions[start:start + 3]:
                payload += bytes((a.mode, a.duration >> 8, a.duration & 0xFF,
                                  a.tempo >> 8, a.tempo & 0xFF, *a.color))
            self.transfer(bytes(payload))

    def play(self, groups: list[tuple[list[int], tuple[Action, ...]]]) -> None:
        """Play an animation: each group is (zone ids, action sequence)."""
        self._animation(ANIM_NEW)
        for zones, actions in groups:
            self._series(zones)
            self._add_actions(actions)
        self._animation(ANIM_FINISH_PLAY, delay=0.05)

    def set_brightness(self, percent: int, zones: list[int]) -> None:
        dim = 100 - max(0, min(100, percent))
        for page, start in enumerate(range(0, len(zones), ZONES_PER_PACKET)):
            chunk = zones[start:start + ZONES_PER_PACKET]
            self.transfer(bytes((0x03, CMD_DIM, dim, page, len(chunk))) + bytes(chunk))
