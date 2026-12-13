# SPDX-License-Identifier: GPL-3.0-or-later
"""Settings, stored in ~/.config/awcc/config.json."""

from __future__ import annotations

import copy
import json
import os
import re

PATH = os.path.join(
    os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
    "awcc", "config.json",
)

DEFAULTS = {
    "lights_on": True,
    "brightness": 100,
    "keyboard": {
        "mode": "static",  # static | gradient | custom | one of keyboard.EFFECTS
        "color": "#00c8ff",
        "keys": {},  # custom mode: {key name: "#rrggbb"}; other keys use "color"
        "color2": "#ff2bd6",
        "speed": "medium",
    },
    "chassis": {
        "color": "#00c8ff",  # defaults for parts that have no settings yet
        "color2": "#ff2bd6",
        # {part name: {"mode": effect name, "color", "color2", "speed"}}
        "parts": {},
    },
    # Thermal profile / fan boost to restore at login; None leaves them alone.
    "thermal_profile": None,
    "fan_boost": {},
    # When the lights change on their own.
    "policy": {
        "off_on_lock": True,  # screen locked or laptop asleep
        "idle_minutes": 0,  # lights off after this long without input; 0 = never
        "battery_brightness": 100,  # percent of the normal brightness on battery
        "profile_ac": None,  # thermal profile to switch to when plugged in / unplugged
        "profile_battery": None,
    },
    # Saved setups: {name: {"lights_on", "brightness", "keyboard", "chassis", "thermal_profile"}}.
    "scenes": {},
    # Firmware settings last chosen here (only root can read them back): {attribute: value}.
    "firmware": {},
    # Fan boost that follows the hottest sensor: [temperature in C, boost in percent].
    "fan_curve": {
        "enabled": False,
        "points": [[50, 0], [65, 25], [78, 60], [88, 100]],
    },
}

PRESETS = {
    "Alien Cyan": ("#00c8ff", "#0044ff"),
    "Nebula": ("#7c3aed", "#ff2bd6"),
    "Lava": ("#ff1600", "#ffb000"),
    "Matrix": ("#00ff41", "#003b0f"),
    "Solar": ("#ffc145", "#ff6500"),
    "Ice": ("#e8ffff", "#00d9ff"),
    "Crimson": ("#ff0018", "#7a0010"),
    "White": ("#ffffff", "#8899aa"),
}


def _merge(base: dict, extra: dict) -> dict:
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _merge(base[key], value)
        else:
            base[key] = value
    return base


def load() -> dict:
    config = copy.deepcopy(DEFAULTS)
    try:
        with open(PATH) as handle:
            stored = json.load(handle)
        if not isinstance(stored, dict):
            raise ValueError("not a settings file")
        _merge(config, stored)
        _clean(config, DEFAULTS)
    except OSError:
        pass
    except Exception:  # unreadable or nonsense: start fresh, but keep a copy of the file
        config = copy.deepcopy(DEFAULTS)
        try:
            os.replace(PATH, PATH + ".bad")
        except OSError:
            pass
    if "touchpad_light" in config:  # older name for the same thing
        config["firmware"].setdefault("TouchpadBacklight", config.pop("touchpad_light"))
    return config


SCENE_KEYS = ("lights_on", "brightness", "keyboard", "chassis")
_COLOR = re.compile(r"#[0-9a-fA-F]{6}")


def _clean(section: dict, defaults: dict) -> None:
    """Replace values a hand edit broke, so one bad entry cannot stop the app."""
    for key, value in list(section.items()):
        default = defaults.get(key)
        if defaults is DEFAULTS and key == "scenes":  # names are the user's: never judge by key name
            scenes = value if isinstance(value, dict) else {}
            section[key] = scenes
            for name, scene in list(scenes.items()):
                if not isinstance(scene, dict):
                    del scenes[name]
                    continue
                for part in SCENE_KEYS:  # fill in anything an older or edited scene lacks
                    if isinstance(DEFAULTS[part], dict):
                        scene[part] = _merge(copy.deepcopy(DEFAULTS[part]), scene.get(part) if isinstance(scene.get(part), dict) else {})
                    else:
                        scene.setdefault(part, DEFAULTS[part])
                _clean(scene, {k: DEFAULTS[k] for k in SCENE_KEYS})
        elif key == "points":
            good = isinstance(value, list) and len(value) >= 2 and all(
                isinstance(p, list) and len(p) == 2 and all(isinstance(n, (int, float)) and n == n for n in p)
                for p in value)
            if not good:
                section[key] = copy.deepcopy(default)
        elif key == "fan_boost":
            section[key] = {k: int(v) for k, v in value.items() if isinstance(v, (int, float))} if isinstance(value, dict) else {}
        elif key in ("color", "color2"):
            if not (isinstance(value, str) and _COLOR.fullmatch(value)):
                section[key] = default if isinstance(default, str) else "#00c8ff"
        elif key == "keys" and isinstance(value, dict):
            for name in [n for n, c in value.items() if not (isinstance(c, str) and _COLOR.fullmatch(c))]:
                del value[name]
        elif isinstance(default, dict) and not isinstance(value, dict):
            section[key] = copy.deepcopy(default)
        elif isinstance(value, dict):
            _clean(value, default if isinstance(default, dict) else {})
        elif isinstance(default, bool) and not isinstance(value, bool):
            section[key] = default
        elif isinstance(default, int) and not isinstance(default, bool) and not isinstance(value, (int, float)):
            section[key] = default
    if "brightness" in section and "lights_on" in section:
        level = section["brightness"]
        section["brightness"] = max(5, min(100, int(level))) if level == level else 80  # NaN check



def scene_save(config: dict, name: str, thermal_profile: str | None) -> None:
    scene = {key: copy.deepcopy(config[key]) for key in SCENE_KEYS}
    scene["thermal_profile"] = thermal_profile
    config["scenes"][name] = scene


def scene_load(config: dict, name: str) -> str | None:
    """Put a saved scene's lighting into config; returns its thermal profile (or None)."""
    scene = config["scenes"][name]
    for key in SCENE_KEYS:
        if key in scene:
            config[key] = copy.deepcopy(scene[key])
    _clean(config, DEFAULTS)
    return scene.get("thermal_profile")


def save(config: dict) -> None:
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    temporary = f"{PATH}.{os.getpid()}.tmp"  # the app and the CLI may save at the same moment
    with open(temporary, "w") as handle:
        json.dump(config, handle, indent=2)
    os.replace(temporary, PATH)


def rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)
