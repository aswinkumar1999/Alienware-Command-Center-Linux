# SPDX-License-Identifier: GPL-3.0-or-later
"""On-screen keyboard layout and the key-name -> LED id map."""

from __future__ import annotations

from . import devices


def _row(spec: str) -> list[tuple[str, str, float]]:
    """Parse 'label:name:width' items into (label, name, width)."""
    return [(label, name, float(width))
            for label, name, width in (item.rsplit(":", 2) for item in spec.split())]


# Alienware laptop layout (no numpad, media keys in a column on the right).
ROWS = [
    _row("Esc:esc:1 F1:f1:1 F2:f2:1 F3:f3:1 F4:f4:1 F5:f5:1 F6:f6:1 F7:f7:1 F8:f8:1 F9:f9:1 "
         "F10:f10:1 F11:f11:1 F12:f12:1 Home:home:1 End:end:1 Del:delete:1"),
    _row("`:grave:1 1:1:1 2:2:1 3:3:1 4:4:1 5:5:1 6:6:1 7:7:1 8:8:1 9:9:1 0:0:1 -:minus:1 "
         "=:equal:1 Bksp:backspace:2 Mic:micmute:1"),
    _row("Tab:tab:1.5 Q:q:1 W:w:1 E:e:1 R:r:1 T:t:1 Y:y:1 U:u:1 I:i:1 O:o:1 P:p:1 "
         "[:lbracket:1 ]:rbracket:1 \\:backslash:1.5 Mute:mute:1"),
    _row("Caps:capslock:1.75 A:a:1 S:s:1 D:d:1 F:f:1 G:g:1 H:h:1 J:j:1 K:k:1 L:l:1 "
         ";:semicolon:1 ':quote:1 Enter:enter:2.25 Vol+:volup:1"),
    _row("Shift:lshift:2.25 Z:z:1 X:x:1 C:c:1 V:v:1 B:b:1 N:n:1 M:m:1 ,:comma:1 .:period:1 "
         "/:slash:1 Shift:rshift:1.75 ↑:up:1 Vol-:voldown:1"),
    _row("Ctrl:lctrl:1.25 Fn:fn:1 Win:lmeta:1 Alt:lalt:1.25 Space:space:5.5 Alt:ralt:1 "
         "Ctrl:rctrl:1 Win:rmeta:1 ←:left:1 ↓:down:1 →:right:1"),
]
UNITS = max(sum(key[2] for key in row) for row in ROWS)
NAMES = [name for row in ROWS for _, name, _ in row]

# LED description in Dell's metadata -> key name above. Keys that only exist
# on ISO/JIS boards (JP*, UK1, |) light the neighbouring ANSI key instead.
_DESCRIPTIONS = {
    "ESC": "esc", "Home": "home", "End": "end", "Delete": "delete", "`": "grave",
    "-": "minus", "=": "equal", "JP1": "backspace", "Backspace": "backspace",
    "Microphone Mute": "micmute", "Tab": "tab", "[": "lbracket", "]": "rbracket",
    "JP2": "backslash", "\\": "backslash", "Speaker Mute": "mute", "JP3": "capslock",
    "Caps Lock": "capslock", ";": "semicolon", "'": "quote", "UK1": "enter",
    "Enter": "enter", "Volume Up": "volup", "Left Shift": "lshift", "|": "lshift",
    ",": "comma", ".": "period", "/": "slash", "Right Shift": "rshift", "Page Up": "up",
    "Up Arrow": "up", "Volume Down": "voldown", "Left Ctrl": "lctrl", "Fn": "fn",
    "Left Windows": "lmeta", "Left Alt": "lalt", "JP4": "space", "JP6": "space",
    "JP5": "space", "Space": "space", "Rigth Alt": "ralt", "Right Alt": "ralt",
    "Rigth Ctrl": "rctrl", "Right Ctrl": "rctrl", "Right Windows": "rmeta",
    "Left Arrow": "left", "Page Down": "down", "Down Arrow": "down", "Right Arrow": "right",
}


def positions() -> dict[str, float]:
    """Horizontal centre of every key as a 0..1 fraction of the keyboard width."""
    result = {}
    for row in ROWS:
        x = 0.0
        for _, name, width in row:
            result[name] = (x + width / 2) / UNITS
            x += width
    return result


def keymap() -> dict[str, list[int]]:
    """{key name: [LED ids]} from the imported metadata; empty when not imported."""
    meta = devices.load("keyboard")
    result: dict[str, list[int]] = {}
    for led in (meta or {}).get("LigthingInfo", {}).get("Leds", []):
        text = led["Description"]
        name = _DESCRIPTIONS.get(text) or (text.lower() if text.lower() in NAMES else None)
        if name:
            result.setdefault(name, []).append(led["ID"])
    return result
