# Guide

Everything beyond the quick start in the [README](../README.md).

## Model data (per-key lighting, chassis parts, Dell's effects)

Which LED sits under which key, how the chassis lights are grouped, and the
recipes for effects such as Scanner or Rainbow Wave differ per model. Dell
ships that as data inside the Windows installer, so it is read from your own
copy rather than bundled here:

    awcc import-windows ~/Downloads/Alienware-Command-Center-...-Full-Installer-....EXE

(or Settings > Import from Windows installer). Needs `7z`. The result is kept
in `~/.config/awcc/devices`. Without it you still get whole-keyboard colours
and basic chassis effects.

If Windows with AWCC is installed on another drive, mount it and import the
laptop renders and key outlines that the Windows app shows:

    awcc import-windows /run/media/$USER/OS

Without them the app draws its own simplified laptop.

## Automatic behaviour

- **Lights** (Settings): off while the screen is locked or the laptop sleeps (on by
  default), off after a chosen idle time, and dimmed or off on battery. They come
  back on their own, and are re-applied after resume.
- **Fan curve** (Performance): off by default. When on, the boost of all fans
  follows the hottest sensor along a curve you drag; it holds a higher boost until
  the temperature has dropped 4 °C, goes to full at 92 °C, and hands the fans back
  when switched off or when the app quits. It only runs while the app is running.

## Scenes, shortcuts and games

A scene stores the lighting and the thermal profile under a name (Settings →
Scenes, or the tray menu). From a terminal or a keyboard shortcut:

    awcc scenes           # list saved scenes
    awcc scene Gaming     # load a scene
    awcc toggle           # lights on/off
    awcc dim              # 100% → 60% → 30% → 100%
    awcc theme-next       # next colour theme

Bind these under GNOME Settings → Keyboard → Custom Shortcuts. To switch when a
game starts and ends, add to `~/.config/gamemode.ini`:

    [custom]
    start=awcc scene Gaming
    end=awcc scene Desktop

## Firmware settings

Settings → Firmware settings changes BIOS options through the kernel's
dell-wmi-sysman driver: battery charging mode or a charge limit (stop at
60/70/80/90%), the keyboard light timeout on AC and on battery, and whether the
touchpad light stays on. Each change asks for the administrator password.

## How it works

| Part | Device | Access |
| --- | --- | --- |
| Chassis lights | AW-ELC `187c:0550/0551` | hidraw, 33-byte reports |
| Keyboard | Darfon `0d62:*` per-key RGB | hidraw, feature report `0xCC` |
| Thermal, fans, sensors | kernel `alienware-wmi` | sysfs |

The udev rules give the logged-in user access to those two hidraw nodes.
That includes the internal keyboard's raw HID node, so programs running as
you could read keystrokes from it.

Protocol details, including what was measured on real hardware, are in
[HARDWARE.md](HARDWARE.md).

## Known limits

- The fan curve and the automatic lighting rules only run while the app runs.
- GNOME's power-mode switch only knows Balanced and Performance; other
  thermal profiles show there as Balanced.
- Not implemented: G-Mode key, status lights (battery, caps lock),
  audio- or screen-reactive effects, overclocking, graphics switching.
- Lights off on lock, idle and sleep, dimming on battery, the charge limit and
  the keyboard timeout settings are implemented but have had little testing on
  real hardware.
