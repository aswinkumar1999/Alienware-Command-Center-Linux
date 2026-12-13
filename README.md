# Alienware Command Center for Linux

Tray app for Alienware laptops: per-key keyboard and chassis lighting, thermal
profiles, fan boost and fan curves, live sensors, and the BIOS settings Dell's
Windows app exposes (charge limit, light timeouts). Unofficial; built and
tested on an Alienware x16 R2.

![The lighting page](docs/screenshot.png)

## Will it work on my laptop?

| | Needs | Tested on |
| --- | --- | --- |
| Chassis lights (logo, rear ring, touchpad) | AW-ELC controller, USB `187c:0550` or `187c:0551` | x16 R2 (`0551`) |
| Keyboard | Darfon per-key keyboard, USB vendor `0d62` | x16 R2 (`0d62:2abe`) |
| Thermal profiles, fans, sensors | kernel `alienware-wmi` driver with fan and sensor support (roughly Linux 6.15 or newer) | Ubuntu 26.04, kernel 7.0 |
| Firmware settings | kernel `dell-wmi-sysman` driver | x16 R2 |

Check with `lsusb | grep -E "187c|0d62"`. Other recent m16/m18/x14/x16 models
use the same controllers and will probably work, but only the x16 R2 has been
tried. Each part is optional: the app shows what it finds. After installing,
`awcc probe` and `awcc status` say what was detected; please include their
output when you report how another model behaves.

Developed on GNOME/Wayland with PyQt5. Lock and idle detection uses GNOME's
D-Bus services; on other desktops those two automatic rules do nothing.

## Install

    ./install.sh          # 'awcc' command, app menu entry, start at login
    sudo ./install.sh     # udev rules for device access (once)

    git clone https://github.com/aswinkumar1999/Alienware-Command-Center-Linux.git
    cd Alienware-Command-Center-Linux
    sudo apt install python3-pyqt5 p7zip-full

Run both install lines from the cloned folder. The app runs from that folder,
so keep it (and run `./install.sh` again if you move it). For thermal and fan
control your user must be in the `plugdev` group (`sudo usermod -aG plugdev
$USER`, then log in again). On GNOME the tray icon needs the AppIndicator
extension (enabled by default on Ubuntu).

To remove: `./uninstall.sh`, then `sudo ./uninstall.sh` for the udev rules.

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

## Use

`awcc` opens the window; closing it keeps the tray icon running.

    awcc color ff2bd6     awcc brightness 40     awcc off / on
    awcc profile performance      awcc status      awcc probe
    awcc import-windows <installer.exe>

Settings live in `~/.config/awcc/config.json` and are re-applied at login and
after resume. Nothing is written to the light controller's flash.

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
[docs/HARDWARE.md](docs/HARDWARE.md).

## Troubleshooting

- **"No light controller found"**: run `sudo ./install.sh`, then `awcc probe`.
  If `lsusb` shows neither `187c:055x` nor `0d62:`, this model uses a
  controller the app does not know.
- **Thermal profile or fans greyed out**: the `alienware-wmi` driver is not
  loaded (`ls /sys/class/hwmon/*/name | xargs grep -l alienware`), or you are
  not in `plugdev` yet.
- **Touchpad light goes dark after a few seconds**: that is the BIOS default.
  Change it under Settings > Firmware settings.
- **No per-key colours**: import the model data (above).
- **No tray icon**: enable the AppIndicator extension; `awcc` still opens the
  window.

## Known limits

- The fan curve and the automatic lighting rules only run while the app runs.
- GNOME's power-mode switch only knows Balanced and Performance; other
  thermal profiles show there as Balanced.
- Not implemented: G-Mode key, status lights (battery, caps lock),
  audio- or screen-reactive effects, overclocking, graphics switching.
- Lights off on lock, idle and sleep, dimming on battery, the charge limit and
  the keyboard timeout settings are implemented but have had little testing on
  real hardware.

## Credits

Lighting protocol ported from [alienfx-tools](https://github.com/T-Troll/alienfx-tools)
(T-Troll), its Linux port [alienfx-linux](https://github.com/tr1xem/alienfx-linux)
(tr1xem) and [alien-lights](https://github.com/JakeLaney/alien-lights) (JakeLaney).
GPL-3.0-or-later.

This is an independent project, not affiliated with or endorsed by Dell.
Alienware and Alienware Command Center are trademarks of Dell Inc. No Dell
software, artwork or data is included; model data is read from your own copy
of Dell's installer.
