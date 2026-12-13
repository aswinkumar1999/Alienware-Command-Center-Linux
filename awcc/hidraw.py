# SPDX-License-Identifier: GPL-3.0-or-later
"""Minimal hidraw access: device lookup plus the report ioctls.

hidraw is used instead of libusb so the kernel HID driver stays attached.
That matters for the keyboard: detaching its driver would stop it typing.
"""

from __future__ import annotations

import contextlib
import fcntl
import glob
import os
import select

_IOC_RW = 3


def _ioc(nr: int, size: int) -> int:
    return (_IOC_RW << 30) | (size << 16) | (ord("H") << 8) | nr


def HIDIOCSFEATURE(size: int) -> int:
    return _ioc(0x06, size)


def HIDIOCGFEATURE(size: int) -> int:
    return _ioc(0x07, size)


def HIDIOCGINPUT(size: int) -> int:
    return _ioc(0x0A, size)


def HIDIOCSOUTPUT(size: int) -> int:
    return _ioc(0x0B, size)


class DeviceNotFound(RuntimeError):
    pass


class DeviceAccessError(RuntimeError):
    pass


def find_hidraw(vendor: int, products: tuple[int, ...] | None = None) -> tuple[str, int]:
    """Return (/dev/hidrawN, product id) of the first matching USB HID device."""
    for uevent in sorted(glob.glob("/sys/class/hidraw/hidraw*/device/uevent")):
        try:
            with open(uevent) as handle:
                fields = dict(
                    line.strip().split("=", 1) for line in handle if "=" in line
                )
            bus, vid, pid = (int(part, 16) for part in fields["HID_ID"].split(":"))
        except (OSError, KeyError, ValueError):
            continue
        if bus == 0x03 and vid == vendor and (products is None or pid in products):
            return "/dev/" + uevent.split("/")[4], pid
    raise DeviceNotFound(f"no HID device {vendor:04x}:*")


class HidRaw:
    def __init__(self, path: str) -> None:
        self.path = path
        try:
            self.fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
        except PermissionError as error:
            raise DeviceAccessError(
                f"no permission for {path} - run 'sudo ./install.sh' once"
            ) from error

    def close(self) -> None:
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1

    def set_feature(self, data: bytes) -> None:
        fcntl.ioctl(self.fd, HIDIOCSFEATURE(len(data)), bytearray(data))

    def get_feature(self, report_id: int, size: int) -> bytes:
        buffer = bytearray(size)
        buffer[0] = report_id
        fcntl.ioctl(self.fd, HIDIOCGFEATURE(size), buffer)
        return bytes(buffer)

    def set_output(self, data: bytes) -> None:
        fcntl.ioctl(self.fd, HIDIOCSOUTPUT(len(data)), bytearray(data))

    def get_input(self, report_id: int, size: int) -> bytes:
        buffer = bytearray(size)
        buffer[0] = report_id
        fcntl.ioctl(self.fd, HIDIOCGINPUT(size), buffer)
        return bytes(buffer)

    def write(self, data: bytes) -> None:
        os.write(self.fd, data)

    def read(self, size: int, timeout: float) -> bytes:
        ready, _, _ = select.select([self.fd], [], [], timeout)
        return os.read(self.fd, size) if ready else b""

    def drain(self) -> None:
        while self.read(64, 0):
            pass


def runtime_dir() -> str:
    """Per-user runtime folder, also when the environment does not name it (cron, some services)."""
    fallback = f"/run/user/{os.getuid()}"
    return os.environ.get("XDG_RUNTIME_DIR") or (fallback if os.path.isdir(fallback) else "/tmp")


@contextlib.contextmanager
def device_lock():
    """Hold this while talking to the light controllers.

    A command sequence spans many packets; a second process (or thread) cutting
    in half-way leaves the controller with a broken effect definition.
    """
    runtime = runtime_dir()
    handle = open(os.path.join(runtime, f"awcc-devices-{os.getuid()}.lock"), "w")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield
    finally:
        handle.close()
