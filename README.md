# Alienware Command Center for Linux

The lights, fans and thermal profiles of your Alienware laptop, on Linux.
Unofficial, open source, built and tested on an Alienware x16 R2.

![Lighting page with a rotatable 3D model of the laptop](docs/lighting.png)

## Features

- **Per-key keyboard lighting**: paint single keys, or run Breathing,
  Spectrum, Rainbow Wave and Scanner.
- **Chassis lights**: lid logo, rear ring and touchpad, each with its own
  colour and effect.
- **A 3D model of your laptop**: rotate it, click a part, change its light.
- **Thermal profiles and fans**: Quiet to Performance, manual fan boost, and a
  fan curve you drag into shape.
- **Automatic rules**: lights off when locked, idle or asleep, dimmer on
  battery, a different thermal profile on battery.
- **Scenes**: save a lighting and thermal setup, load it from the tray, a
  keyboard shortcut or when a game starts.
- **BIOS settings**: battery charge limit, keyboard light timeout, touchpad light.
- **Tray icon and `awcc` command** for everything above.

| Rear lights | Performance | Settings |
| --- | --- | --- |
| ![Rear view with the light ring](docs/rear.png) | ![Thermal profiles, fans and fan curve](docs/performance.png) | ![Automatic lighting, scenes and firmware settings](docs/settings.png) |

## Install

    sudo apt install git python3-pyqt5 p7zip-full
    git clone https://github.com/aswinkumar1999/Alienware-Command-Center-Linux.git
    cd Alienware-Command-Center-Linux
    ./install.sh
    sudo ./install.sh

The first `install.sh` adds the `awcc` command, the app menu entry and start
at login. The second gives your user access to the lights and fans. Keep the
folder: the app runs from it.

Then open **Alienware Command Center** from the app menu, or run `awcc`.

### One more step for per-key colours and the full laptop model

Which light sits under which key differs per model. Dell ships that inside its
Windows installer, so the app reads it from your own copy:

1. Download "Alienware Command Center Full Installer" for your laptop from
   Dell's support site.
2. Run `awcc import-windows ~/Downloads/Alienware-Command-Center-*.EXE`
   (or use Settings > Import from Windows installer).

Without it you still get whole-keyboard colours, basic chassis effects and a
simpler laptop drawing. The [guide](docs/GUIDE.md) has the details.

## Will it work on my laptop?

Run:

    lsusb | grep -E "187c:055|0d62:"

If that prints a line, the lights should work. Thermal profiles and fans need
the kernel's `alienware-wmi` driver (roughly Linux 6.15 or newer). Only the
x16 R2 has been tested; other recent m16, m18, x14 and x16 models use the same
parts. If you try one, please open an issue with the output of `awcc probe`
and `awcc status`, whether it worked or not.

## Commands

    awcc                      open the window
    awcc color ff2bd6         one colour everywhere
    awcc brightness 40        awcc on / off / toggle / dim
    awcc profile performance  thermal profile
    awcc scene Gaming         load a saved scene
    awcc status               temperatures, fans, profile
    awcc probe                which light controllers were found

## Troubleshooting

- **"No light controller found"**: run `sudo ./install.sh`, then `awcc probe`.
- **Thermal profile or fans greyed out**: add yourself to the `plugdev` group
  (`sudo usermod -aG plugdev $USER`) and log in again. If that does not help,
  your kernel lacks the `alienware-wmi` driver.
- **Touchpad light goes dark after a few seconds**: that is the BIOS default.
  Change it under Settings > Firmware settings.
- **No tray icon on GNOME**: enable the AppIndicator extension. `awcc` still
  opens the window.

To remove the app: `./uninstall.sh`, then `sudo ./uninstall.sh`.

## More

- [Guide](docs/GUIDE.md): automatic rules, scenes and game shortcuts, BIOS
  settings, known limits.
- [Hardware notes](docs/HARDWARE.md): the protocols, for people with other models.

## Credits

Lighting protocol ported from [alienfx-tools](https://github.com/T-Troll/alienfx-tools)
(T-Troll), its Linux port [alienfx-linux](https://github.com/tr1xem/alienfx-linux)
(tr1xem) and [alien-lights](https://github.com/JakeLaney/alien-lights) (JakeLaney).
GPL-3.0-or-later.

This is an independent project, not affiliated with or endorsed by Dell.
Alienware and Alienware Command Center are trademarks of Dell Inc. No Dell
software, artwork or data is included; model data is read from your own copy
of Dell's installer.
