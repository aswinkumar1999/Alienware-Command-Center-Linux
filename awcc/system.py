# SPDX-License-Identifier: GPL-3.0-or-later
"""Thermal profiles, fans and sensors via the kernel's alienware-wmi driver."""

from __future__ import annotations

import glob
import os
import shutil
import subprocess

PROFILE = "/sys/firmware/acpi/platform_profile"
PROFILE_CHOICES = "/sys/firmware/acpi/platform_profile_choices"

PROFILE_LABELS = {
    "cool": "Cool",
    "quiet": "Quiet",
    "balanced": "Balanced",
    "balanced-performance": "Balanced Performance",
    "performance": "Performance",
    "low-power": "Battery Saver",
    "custom": "Custom (manual fans)",
}


def _read(path: str) -> str | None:
    try:
        with open(path) as handle:
            return handle.read().strip()
    except OSError:
        return None


def _write(path: str, value: str) -> None:
    try:
        with open(path, "w") as handle:
            handle.write(value)
    except PermissionError as error:
        raise PermissionError(
            f"cannot write {path} - run 'sudo ./install.sh' once"
        ) from error


def profiles() -> list[str]:
    return (_read(PROFILE_CHOICES) or "").split()


def profile() -> str | None:
    return _read(PROFILE)


def set_profile(name: str) -> None:
    if name not in profiles():
        raise ValueError(f"unknown thermal profile: {name}")
    if shutil.which("powerprofilesctl"):
        # Keep the desktop's own power-mode switch in step: it does not notice a
        # change made behind its back, and would later put its own idea back.
        # Profiles it has no name for count as "balanced" there. This has to
        # finish before our write, because it writes the profile file itself.
        mode = name if name in ("balanced", "performance") else "balanced"
        try:
            subprocess.run(["powerprofilesctl", "set", mode], timeout=2, capture_output=True)
        except (OSError, subprocess.TimeoutExpired):
            pass
    try:
        _write(PROFILE, name)
    except OSError as error:
        if isinstance(error, PermissionError):
            raise
        # The kernel's older file refuses some profiles ("custom"); the driver's own file takes them.
        targets = [path for path in glob.glob("/sys/class/platform-profile/*/profile")
                   if name in (_read(os.path.dirname(path) + "/choices") or "").split()]
        if not targets:
            raise
        for path in targets:
            _write(path, name)


def profile_writable() -> bool:
    return os.access(PROFILE, os.W_OK)


def _hwmon() -> str | None:
    for name_file in glob.glob("/sys/class/hwmon/hwmon*/name"):
        if _read(name_file) == "alienware_wmi":
            return os.path.dirname(name_file)
    return None


def fans() -> list[dict]:
    """Fans that the firmware reports: label, rpm, max rpm, boost (0-255)."""
    base = _hwmon()
    result = []
    if not base:
        return result
    for path in sorted(glob.glob(f"{base}/fan*_input")):
        prefix = path[: -len("_input")]
        index = int(os.path.basename(prefix)[3:])
        boost = _read(prefix + "_boost")
        result.append({
            "index": index,
            "label": _read(prefix + "_label") or f"Fan {index}",
            "rpm": int(_read(path) or 0),
            "max": int(_read(prefix + "_max") or 0),
            "boost": int(boost) if boost is not None else None,
            "boost_writable": os.access(prefix + "_boost", os.W_OK),
        })
    # Models with two fans per cooler share a label; make the names unique.
    labels = [fan["label"] for fan in result]
    for position, fan in enumerate(result):
        if labels.count(fan["label"]) > 1:
            fan["label"] = f"{fan['label']} {labels[:position + 1].count(fan['label'])}"
    return result


def set_fan_boost(index: int, value: int) -> None:
    base = _hwmon()
    if not base:
        raise RuntimeError("alienware_wmi hwmon device not found")
    _write(f"{base}/fan{index}_boost", str(max(0, min(255, value))))


def temperatures() -> dict[str, float]:
    base = _hwmon()
    result = {}
    if base:
        for path in sorted(glob.glob(f"{base}/temp*_input")):
            label = _read(path.replace("_input", "_label")) or os.path.basename(path)
            value = _read(path)
            if value:
                result[label] = int(value) / 1000
    return result


def on_battery() -> bool:
    """True when no mains adapter is connected (False when that cannot be told)."""
    states = [_read(path) for path in glob.glob("/sys/class/power_supply/A[CD]*/online")]
    return bool(states) and all(state == "0" for state in states)


def fan_curve_boost(points: list, temperature: float) -> int:
    """Boost (0-255) for a temperature, interpolated along [[temperature, percent], ...]."""
    if temperature >= 92:  # never hold back when it is this hot
        return 255
    points = sorted((float(t), float(b)) for t, b in points)
    if not points:
        return 0
    percent = points[0][1] if temperature <= points[0][0] else points[-1][1]
    for (t0, b0), (t1, b1) in zip(points, points[1:]):
        if t0 <= temperature <= t1:
            percent = b0 if t1 == t0 else b0 + (b1 - b0) * (temperature - t0) / (t1 - t0)
            break
    return round(max(0.0, min(100.0, percent)) * 255 / 100)


# Firmware (BIOS) settings exposed by the kernel's dell-wmi-sysman driver.
# Only root can read or change their current value.
FIRMWARE = "/sys/class/firmware-attributes/dell-wmi-sysman/attributes"
FIRMWARE_LABELS = {
    "AlwaysOn": "Always on", "AutoOff": "Turn off when the touchpad is not in use",
    "Disabled": "Never light the touchpad",
    "5s": "5 seconds", "10s": "10 seconds", "15s": "15 seconds", "30s": "30 seconds",
    "1m": "1 minute", "5m": "5 minutes", "15m": "15 minutes", "Never": "Never",
    "Adaptive": "Adaptive (the firmware learns your habits)", "Standard": "Standard",
    "Express": "Express (fastest charging)", "PrimAcUse": "Mostly plugged in",
}
CHARGE_LIMITS = (60, 70, 80, 90)  # offered as "stop charging at"


def firmware_choices(attribute: str) -> list[str]:
    """Values the firmware accepts for a setting (empty when this model lacks it)."""
    return [v for v in (_read(f"{FIRMWARE}/{attribute}/possible_values") or "").split(";") if v]


def firmware_writes(attribute: str, value: str) -> list[tuple[str, str]]:
    """[(file, text)] that set a firmware setting; raises ValueError for anything not offered.

    For the battery, "limit:80" means: charge up to 80%, start again below 75%.
    """
    if attribute == "PrimaryBattChargeCfg" and value.startswith("limit:"):
        stop = int(value.split(":")[1])
        if stop not in CHARGE_LIMITS or "Custom" not in firmware_choices(attribute):
            raise ValueError(f"unsupported charge limit: {value}")
        # The mode goes last, so a refused threshold does not leave "Custom" half set.
        return [(f"{FIRMWARE}/CustomChargeStart/current_value", str(stop - 5)),
                (f"{FIRMWARE}/CustomChargeStop/current_value", str(stop)),
                (f"{FIRMWARE}/PrimaryBattChargeCfg/current_value", "Custom")]
    if value not in firmware_choices(attribute):
        raise ValueError(f"{attribute} cannot be set to {value}")
    return [(f"{FIRMWARE}/{attribute}/current_value", value)]


def battery() -> tuple[int, str] | None:
    for base in glob.glob("/sys/class/power_supply/BAT*"):
        capacity = _read(base + "/capacity")
        if capacity:
            return int(capacity), _read(base + "/status") or ""
    return None


def model() -> str:
    return _read("/sys/class/dmi/id/product_name") or "Alienware"
