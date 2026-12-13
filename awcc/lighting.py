# SPDX-License-Identifier: GPL-3.0-or-later
"""Turn the saved settings into commands for the two light controllers."""

from __future__ import annotations

from . import devices, layout
from . import elc as elc_mod
from . import keyboard as kb_mod
from .config import rgb
from .elc import MODE_COLOR, MODE_MORPH, MODE_PULSE, Action
from .hidraw import DeviceNotFound, device_lock

SPEEDS = ("slow", "medium", "fast")
KEYBOARD_MODES = ("static", "gradient", "custom", *kb_mod.EFFECTS)

SPECTRUM = [0xFF0000, 0xFFA500, 0xFFFF00, 0x008000, 0x00BFFF, 0x0000FF, 0x800080]
BLACK = 0x000000

# Dell's action "Effect" codes -> controller modes.
_MODES = {1: MODE_MORPH, 2: MODE_PULSE, 4: MODE_COLOR}


def _lerp(a, b, t):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _split(color: int) -> tuple[int, int, int]:
    return (color >> 16) & 0xFF, (color >> 8) & 0xFF, color & 0xFF


# --- keyboard ---------------------------------------------------------------

def keyboard_colors(settings: dict, keymap: dict[str, list[int]] | None = None) -> dict[int, tuple[int, int, int]]:
    """Per-LED colours for the software modes (static, gradient, custom)."""
    keymap = layout.keymap() if keymap is None else keymap
    c1, c2 = rgb(settings["color"]), rgb(settings["color2"])
    known = sorted({led for leds in keymap.values() for led in leds})
    colors = {led: c1 for led in (known or range(kb_mod.MAX_KEY_ID + 1))}
    if settings["mode"] == "gradient":
        for led in colors:  # without a key map: LED ids run in rows of 20 columns
            colors[led] = _lerp(c1, c2, min(kb_mod.COLUMNS - 1, led % kb_mod.COLUMNS) / (kb_mod.COLUMNS - 1))
        positions = layout.positions()
        for name, leds in keymap.items():
            for led in leds:
                colors[led] = _lerp(c1, c2, positions[name])
    elif settings["mode"] == "custom":
        for name, color in settings.get("keys", {}).items():
            for led in keymap.get(name, []):
                colors[led] = rgb(color)
    return colors


def apply_keyboard(config: dict) -> None:
    settings = config["keyboard"]
    brightness = config["brightness"] if config["lights_on"] else 0
    mode = settings["mode"] if settings["mode"] in KEYBOARD_MODES else "static"
    board = kb_mod.Keyboard()
    try:
        if mode in kb_mod.EFFECTS or mode == "static":
            board.set_effect(mode, settings["speed"], rgb(settings["color"]), brightness)
        else:
            board.set_colors(keyboard_colors(settings), brightness)
    finally:
        board.close()


# --- chassis ----------------------------------------------------------------

class Effect:
    """One chassis effect: a set of (LEDs, actions) sequences in Dell's format."""

    def __init__(self, name: str, colors: int, durations: list[int] | None, sequences: list[dict]) -> None:
        self.name, self.colors, self.durations, self.sequences = name, colors, durations, sequences

    def groups(self, leds: list[int], color: int, color2: int, speed: str):
        """[(LED ids, actions)] for the given part, colours and speed."""
        scale = 1.0
        if self.durations:  # ascending: fast, medium, slow
            scale = self.durations[2 - SPEEDS.index(speed)] / self.durations[1]
        fixed = {a["Colors"][0] & 0xFFFFFF for s in self.sequences for a in s["Actions"]
                 if isinstance(a["Colors"][0], int)} - {BLACK}
        result = []
        for sequence in self.sequences:
            members = [led for led in (sequence["LEDs"] or leds) if led in leds]
            if not members:
                continue
            actions = []
            for action in sequence["Actions"]:
                value = action["Colors"][0]
                if value == "color":
                    value = color
                elif value == "color2":
                    value = color2
                elif self.colors == 1 and len(fixed) == 1 and value & 0xFFFFFF != BLACK:
                    value = color  # recipe drawn in one placeholder colour
                tempo = action["Tempo"]
                if action["Effect"] == 2:  # pulse: one blink takes two tempos (measured), so speed scales it
                    tempo = max(1, round(tempo * scale))
                actions.append(Action(_MODES[action["Effect"]], max(1, round(action["Duration"] * scale)),
                                      tempo, _split(value & 0xFFFFFF)))
            result.append((members, tuple(actions)))
        return result


def _simple(effect: int, colors: list, duration: int, tempo: int = 100) -> list[dict]:
    return [{"LEDs": None, "Actions": [
        {"Effect": effect, "Tempo": tempo, "Duration": duration, "Colors": [c]} for c in colors]}]


BUILTIN = [
    Effect("Color", 1, None, _simple(4, ["color"], 1000)),
    Effect("Morph", 2, [2000, 3000, 5000], _simple(1, ["color", "color2"], 1500)),
    Effect("Pulse", 1, [500, 1000, 2000], _simple(2, ["color"], 1000, 500)),  # on 0.5 s, off 0.5 s at medium
]
FALLBACK = [
    Effect("Breathing", 1, [1000, 3000, 5000], _simple(1, ["color", BLACK], 1500)),
    Effect("Spectrum", 0, [1500, 4500, 7500], _simple(1, SPECTRUM, 642, 15)),
]


class Chassis:
    """Parts (named LED groups) and effects of the chassis controller."""

    def __init__(self, zone_count: int = 0) -> None:
        info = (devices.load("chassis") or {}).get("LigthingInfo")
        self.effects = {effect.name: effect for effect in BUILTIN}
        if not info:  # nothing imported: treat every reported zone as one part
            self.parts = {"All lights": list(range(zone_count))}
            self.effects.update({effect.name: effect for effect in FALLBACK})
            return
        power = {led["ID"] for led in info["Leds"] if led.get("IsPowerStatusLED")}
        self.parts = {group["Description"]: [led for led in group["LEDs"] if led not in power]
                      for group in info["Groups"]}
        for animation in info["Animations"]:
            sequences = animation.get("Sequences")
            if not sequences or animation["Description"] == "Static Default Blue":
                continue
            if all(set(s["LEDs"]) <= power for s in sequences):
                continue  # power button states (AC/battery), left to the firmware
            caps = animation["Capabilities"]
            durations = caps.get("SupportedDurations")
            self.effects[animation["Description"]] = Effect(
                animation["Description"], caps.get("NumberOfColorSupported", 0),
                durations if durations and len(durations) == 3 else None, sequences)

    def leds(self) -> list[int]:
        return sorted({led for leds in self.parts.values() for led in leds})

    def effects_for(self, part: str) -> list[str]:
        members = set(self.parts[part])
        return [name for name, effect in self.effects.items()
                if any(s["LEDs"] is None or members & set(s["LEDs"]) for s in effect.sequences)]

    def groups(self, config: dict):
        result = []
        for part, leds in self.parts.items():
            settings = part_settings(config, part)
            effect = self.effects.get(settings["mode"]) or self.effects["Color"]
            colors = int(settings["color"][1:], 16), int(settings["color2"][1:], 16)
            result += (effect.groups(leds, *colors, settings["speed"])
                       or self.effects["Color"].groups(leds, *colors, "medium"))
        return result


def part_settings(config: dict, part: str) -> dict:
    """Settings of one chassis part, created from the defaults on first use."""
    chassis = config["chassis"]
    return chassis["parts"].setdefault(part, {
        "mode": "Color", "color": chassis["color"], "color2": chassis["color2"], "speed": "medium"})


def apply_chassis(config: dict) -> None:
    brightness = config["brightness"] if config["lights_on"] else 0
    controller = elc_mod.ELC()
    try:
        _, zone_count = controller.configuration()
        chassis = Chassis(zone_count)
        if brightness:
            controller.play(chassis.groups(config))
        controller.set_brightness(brightness, chassis.leds())
    finally:
        controller.close()


def apply(config: dict) -> list[str]:
    """Apply everything; return human-readable errors (empty when all is well)."""
    errors, missing = [], 0
    with device_lock():
        for name, function in (("Keyboard", apply_keyboard), ("Chassis lights", apply_chassis)):
            try:
                function(config)
            except DeviceNotFound:
                missing += 1  # this model may simply not have that controller
            except Exception as error:  # keep going: the other device may still work
                errors.append(f"{name}: {error}")
    if missing == 2:
        errors.append("No light controller found (not connected yet, or an unsupported model).")
    return errors
