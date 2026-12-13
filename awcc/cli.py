# SPDX-License-Identifier: GPL-3.0-or-later
"""Command line entry point: no arguments starts the tray app."""

from __future__ import annotations

import argparse
import sys

from . import config as cfg
from . import lighting, system


def _commit(config: dict) -> int:
    """Save, then let the running tray app apply it (or apply directly)."""
    cfg.save(config)
    try:
        from PyQt5.QtCore import QCoreApplication
        from .app import send
        _qt = QCoreApplication([])  # noqa: F841 - QLocalSocket needs one
        if send("reload"):
            return 0
    except ImportError:
        pass
    errors = lighting.apply(config)
    for error in errors:
        print(error, file=sys.stderr)
    return 1 if errors else 0


def _status() -> None:
    print(f"Model:    {system.model()}")
    print(f"Profile:  {system.profile()}  (available: {', '.join(system.profiles())})")
    for label, value in system.temperatures().items():
        print(f"{label + ' temp:':<10}{value:.0f} °C")
    for fan in system.fans():
        print(f"{fan['label'] + ':':<11}{fan['rpm']} RPM  boost {fan['boost']}")
    battery = system.battery()
    if battery:
        print(f"Battery:  {battery[0]}% {battery[1]}")


def _probe() -> int:
    """Report what the light controllers say about themselves (read-only)."""
    from . import elc, keyboard
    from .hidraw import device_lock
    with device_lock():
        return _probe_devices(elc, keyboard)


def _probe_devices(elc, keyboard) -> int:
    status = 0
    for name, factory in (("Chassis (AW-ELC)", elc.ELC), ("Keyboard", keyboard.Keyboard)):
        try:
            device = factory()
        except Exception as error:
            print(f"{name}: {error}")
            status = 1
            continue
        try:
            if isinstance(device, elc.ELC):
                firmware = device.firmware()
                platform, zones = device.configuration()
                print(f"{name}: {device.dev.path} pid {device.product:04x} firmware {firmware} "
                      f"platform {platform:#06x} zones {zones}")
            else:
                print(f"{name}: {device.dev.path} pid {device.product:04x} "
                      f"mode {device.status():#04x}")
        except Exception as error:
            print(f"{name}: {type(error).__name__}: {error}")
            status = 1
        finally:
            device.close()
    return status


def main() -> int:
    parser = argparse.ArgumentParser(prog="awcc", description="Alienware Command Center for Linux")
    from . import __version__
    parser.add_argument("--version", action="version", version=f"awcc {__version__}")
    parser.add_argument("--hidden", action="store_true", help="start in the tray without a window")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("status", help="show thermal profile, temperatures and fans")
    sub.add_parser("probe", help="query the light controllers")
    sub.add_parser("apply", help="re-apply the saved lighting")
    sub.add_parser("on", help="lights on")
    sub.add_parser("off", help="lights off")
    p = sub.add_parser("brightness", help="set brightness 0-100")
    p.add_argument("percent", type=int, choices=range(0, 101), metavar="0-100")
    p = sub.add_parser("color", help="static colour everywhere, e.g. 00c8ff")
    p.add_argument("rgb")
    p = sub.add_parser("import-windows", help="read this model's data from the Windows AWCC installer (.exe), or its laptop images from a mounted Windows drive (folder)")
    p.add_argument("installer")
    sub.add_parser("toggle", help="lights on/off")
    sub.add_parser("dim", help="step the brightness down (100, 60, 30, then back to 100)")
    sub.add_parser("theme-next", help="switch to the next colour theme")
    sub.add_parser("scenes", help="list saved scenes")
    p = sub.add_parser("scene", help="load a saved scene (lighting and thermal profile)")
    p.add_argument("scene_name", metavar="name")
    p = sub.add_parser("profile", help="set the thermal profile")
    p.add_argument("name", choices=system.profiles() or None)
    args = parser.parse_args()

    if args.command is None:
        from .app import run
        return run(hidden=args.hidden)
    if args.command == "status":
        _status()
        return 0
    if args.command == "probe":
        return _probe()
    if args.command == "import-windows":
        import os
        from . import devices
        if os.path.isdir(args.installer):  # a mounted Windows drive: laptop renders and outlines
            found = devices.import_visuals_for_this_machine(args.installer)
        else:
            found = devices.import_for_this_machine(args.installer)
        print("\n".join(found) or "No data for this model in that installer.")
        return 0 if found else 1
    if args.command == "profile":
        try:
            system.set_profile(args.name)
        except (OSError, ValueError) as error:
            print(error, file=sys.stderr)
            return 1
        config = cfg.load()
        if config["thermal_profile"] is not None:  # "restore at login" follows the new choice
            config["thermal_profile"] = args.name
            return _commit(config)
        return 0

    config = cfg.load()
    if args.command == "on":
        config["lights_on"] = True
    elif args.command == "off":
        config["lights_on"] = False
    elif args.command == "toggle":
        config["lights_on"] = not config["lights_on"]
    elif args.command == "dim":
        steps = (100, 60, 30)
        lower = [step for step in steps if step < config["brightness"]]
        config["brightness"] = lower[0] if lower else steps[0]
        config["lights_on"] = True
    elif args.command == "theme-next":
        names = list(cfg.PRESETS)
        current = (config["keyboard"]["color"], config["keyboard"]["color2"])
        index = next((i for i, name in enumerate(names) if cfg.PRESETS[name] == current), -1)
        c1, c2 = cfg.PRESETS[names[(index + 1) % len(names)]]
        for section in (config["keyboard"], config["chassis"], *config["chassis"]["parts"].values()):
            section["color"], section["color2"] = c1, c2
        config["keyboard"]["keys"] = {}
        config["lights_on"] = True
    elif args.command == "scenes":
        print("\n".join(config["scenes"]) or "No scenes saved yet (save one in the app under Settings).")
        return 0
    elif args.command == "scene":
        if args.scene_name not in config["scenes"]:
            print(f"No scene named {args.scene_name!r}. Saved: {', '.join(config['scenes']) or 'none'}", file=sys.stderr)
            return 1
        thermal = cfg.scene_load(config, args.scene_name)
        if thermal:
            try:
                system.set_profile(thermal)
            except (OSError, ValueError) as error:
                print(error, file=sys.stderr)
            else:
                if config["thermal_profile"] is not None:
                    config["thermal_profile"] = thermal
    elif args.command == "brightness":
        if args.percent > 0:  # 0 means "off": keep the level to come back to
            config["brightness"] = max(5, min(100, args.percent))
        config["lights_on"] = args.percent > 0
    elif args.command == "color":
        value = "#" + args.rgb.lstrip("#").lower()
        import re
        if not re.fullmatch(r"#[0-9a-f]{6}", value):
            parser.error("colour must be six hex digits, e.g. 00c8ff")
        config["keyboard"].update(mode="static", color=value, keys={})
        config["chassis"]["color"] = value
        for part in config["chassis"]["parts"].values():
            part.update(mode="Color", color=value)
        config["lights_on"] = True
    return _commit(config)
