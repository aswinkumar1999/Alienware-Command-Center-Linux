# SPDX-License-Identifier: GPL-3.0-or-later
"""Per-model lighting metadata, imported from the Windows AWCC installer.

Dell ships one description per model (LED ids and names, groups, effect
recipes). It is read from the user's own copy of the installer and kept in
~/.config/awcc/devices; none of it is part of this project.
"""

from __future__ import annotations

import base64
import glob
import json
import os
import re
import subprocess
import tempfile
import zipfile

from . import config as cfg

DIR = os.path.join(os.path.dirname(cfg.PATH), "devices")
_VERSION = re.compile(r"_(\d+(?:\.\d+)*)\.json$")


def load(kind: str) -> dict | None:
    """Imported metadata for 'keyboard' or 'chassis', or None."""
    try:
        with open(os.path.join(DIR, kind + ".json")) as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def _metadata(directory: str):
    """Yield (version, decoded metadata) for every model file under directory."""
    for path in glob.glob(os.path.join(directory, "*")):
        if not zipfile.is_zipfile(path):
            continue
        with zipfile.ZipFile(path) as archive:
            for name in archive.namelist():
                version = _VERSION.search(name)
                if not version or not name.startswith("0x"):
                    continue
                try:
                    outer = json.loads(archive.read(name).decode("utf-8-sig"))
                    inner = json.loads(base64.b64decode(outer["JsonData"]))
                    inner["DeviceInfo"]["VID"]
                except (ValueError, KeyError, TypeError):
                    continue
                yield tuple(int(part) for part in version.group(1).split(".")), inner


def import_installer(installer: str, platform: int | None, keyboard_pid: int | None) -> list[str]:
    """Extract metadata for this machine from the AWCC installer .exe.

    platform is the id the chassis controller reports; keyboard_pid the USB
    product id of the keyboard. Returns the names of the devices imported.
    """
    best: dict[str, tuple[tuple, dict]] = {}
    with tempfile.TemporaryDirectory() as work:
        for command in (
            ["7z", "e", "-y", f"-o{work}", installer, "FXELCInstaller.msi"],
            ["7z", "e", "-y", f"-o{work}/msi", f"{work}/FXELCInstaller.msi"],
        ):
            try:
                subprocess.run(command, check=True, capture_output=True)
            except FileNotFoundError as error:
                raise RuntimeError("7z is needed to read the installer (apt install 7zip)") from error
            except subprocess.CalledProcessError as error:
                raise RuntimeError("could not unpack the installer - is this the AWCC full installer?") from error
        for version, meta in _metadata(f"{work}/msi"):
            info = meta["DeviceInfo"]
            vid, pid = int(info["VID"], 16), int(info["PID"], 16)
            if vid == 0x187C and platform is not None and info.get("Model") == f"0x{platform:04X}":
                kind = "chassis"
            elif vid == 0x0D62 and pid == keyboard_pid:
                kind = "keyboard"
            else:
                continue
            if kind not in best or version > best[kind][0]:
                best[kind] = (version, meta)
    os.makedirs(DIR, exist_ok=True)
    for kind, (_, meta) in best.items():
        with open(os.path.join(DIR, kind + ".json"), "w") as handle:
            json.dump(meta, handle)
    return [f"{kind}: {meta['DeviceInfo'].get('Name', '?')}" for kind, (_, meta) in best.items()]


def import_for_this_machine(installer: str) -> list[str]:
    from . import elc, keyboard
    from .hidraw import DeviceNotFound
    from .hidraw import device_lock
    platform = keyboard_pid = None
    with device_lock():
        platform, keyboard_pid = _identify(elc, keyboard, DeviceNotFound)
    return import_installer(installer, platform, keyboard_pid)


def _identify(elc, keyboard, DeviceNotFound):
    platform = keyboard_pid = None
    try:
        controller = elc.ELC()
        try:
            platform, _ = controller.configuration()
        finally:
            controller.close()
    except DeviceNotFound:
        pass
    try:
        board = keyboard.Keyboard()
        keyboard_pid = board.product
        board.close()
    except DeviceNotFound:
        pass
    return platform, keyboard_pid


# --- visual model (laptop renders and light outlines) from a Windows install ---

_ELEMENT = re.compile(r"<(Canvas|Path|Image)\b([^>]*)>", re.S)
_ATTRIBUTE = re.compile(r"""([\w:.]+)\s*=\s*(?:"([^"]*)"|'([^']*)')""")
_LED_NAME = re.compile(r"^led(\d+)_(Top|Back)$")
_MASK_NAME = re.compile(r"^maskLed(\d+)_Top$")
PLUGINS = "Program Files/Alienware/Alienware Command Center/Subsystems/FX/FXPlugins"


def _elements(text: str):
    for match in _ELEMENT.finditer(text):
        yield match.group(1), {m.group(1): m.group(2) if m.group(2) is not None else m.group(3)
                               for m in _ATTRIBUTE.finditer(match.group(2))}


def _rect(a: dict, scale: float = 1.0, offset=(0.0, 0.0)) -> list[float] | None:
    """Placement of an element, or None when it is computed at run time by Windows."""
    try:
        return [float(a.get("Canvas.Left", 0)) + offset[0], float(a.get("Canvas.Top", 0)) + offset[1],
                float(a.get("Width", 0)) * scale, float(a.get("Height", 0)) * scale]
    except ValueError:
        return None


def _find(directory: str, relative: str) -> str | None:
    """Resolve a relative path under directory ignoring case (NTFS paths vary)."""
    current = directory
    for part in relative.replace("\\", "/").split("/"):
        try:
            names = os.listdir(current)
        except OSError:
            return None
        match = next((n for n in names if n.lower() == part.lower()), None)
        if match is None:
            return None
        current = os.path.join(current, match)
    return current


def _image(attributes: dict, text_after: str, group_dir: str) -> tuple[str | None, float]:
    source = re.search(r"ms-appx:///([^}\"']+\.png)", attributes.get("Source", ""))
    scale = re.search(r'MatrixTransform Matrix="([\d.]+)', text_after)
    path = _find(group_dir, source.group(1)) if source else None
    return path, float(scale.group(1)) if scale else 1.0


def import_windows_install(root: str, platform: int, keyboard_model: str | None) -> list[str]:
    """Copy this model's laptop renders and light outlines from a Windows AWCC install.

    root is a mounted Windows drive (or any folder above the AWCC FXPlugins
    directory). Returns a description of what was imported.
    """
    import shutil
    plugins = _find(root, PLUGINS) or root
    device_dir = group_dir = None
    for base, directories, _ in os.walk(plugins):
        for name in directories:
            if name.lower().startswith(f"fx.dcf.plugin.dell.0x{platform:04x}.") and name.lower().endswith(".device"):
                device_dir, group_dir = os.path.join(base, name), base
        if device_dir:
            break
        if base.count(os.sep) - plugins.count(os.sep) >= 3:
            directories[:] = []  # deep enough on this branch; keep looking in the others
    if not device_dir:
        raise RuntimeError(f"no AWCC model files for platform 0x{platform:04X} under {root}")

    os.makedirs(DIR, exist_ok=True)
    model: dict = {}
    found = []

    chassis_dir = _find(device_dir, f"0x{platform:04X}")
    chassis_file = next(iter(glob.glob(os.path.join(chassis_dir or "", "*_ModelUserControl.xaml"))), None)
    if chassis_file:
        text = open(chassis_file, encoding="utf-8-sig").read()
        chassis = {"views": {}, "shapes": []}
        for kind, a in _elements(text):
            name = a.get("x:Name", "")
            if kind == "Canvas" and name == "layout":
                chassis["width"], chassis["height"] = float(a["Width"]), float(a["Height"])
            elif kind == "Image" and name.lower() in ("background_white_top", "background_white_back"):
                view = "Top" if name.lower().endswith("top") else "Back"
                path, scale = _image(a, text[text.index(name):][:1500], group_dir)
                if path:
                    target = f"chassis_{view.lower()}.png"
                    shutil.copyfile(path, os.path.join(DIR, target))
                    chassis["views"][view] = {"image": target, "rect": _rect(a, scale)}
            elif kind == "Path" and _LED_NAME.match(name) and a.get("Data"):
                led, view = _LED_NAME.match(name).groups()
                leds = [int(x) for x in a["Tag"].split(",")] if a.get("Tag") else [int(led)]
                chassis["shapes"].append({"view": view, "leds": leds, "path": a["Data"], "rect": _rect(a)})
        if chassis["views"]:
            model["chassis"] = chassis
            found.append(f"laptop renders: {', '.join(chassis['views'])} ({len(chassis['shapes'])} light outlines)")

    keyboard_dir = _find(device_dir, keyboard_model) if keyboard_model else None
    layouts = sorted(glob.glob(os.path.join(keyboard_dir or "", "*", "*_ModelUserControl.xaml")))
    keyboard_file = next((f for f in layouts if os.path.basename(f).startswith("US_US_")), layouts[0] if layouts else None)
    if keyboard_file:
        text = open(keyboard_file, encoding="utf-8-sig").read()
        keyboard = {"keys": {}}
        offset = (0.0, 0.0)
        for kind, a in _elements(text):
            name = a.get("x:Name", "")
            if kind == "Canvas" and name == "layout":
                keyboard["width"], keyboard["height"] = float(a["Width"]), float(a["Height"])
            elif kind == "Canvas" and name == "layoutLEDs":
                offset = (float(a.get("Canvas.Left", 0)), float(a.get("Canvas.Top", 0)))
            elif kind == "Image" and name.lower() == "background_black_top":
                path, scale = _image(a, text[text.index(name):][:1500], group_dir)
                if path:
                    shutil.copyfile(path, os.path.join(DIR, "keyboard_top.png"))
                    keyboard["image"] = {"image": "keyboard_top.png", "rect": _rect(a, scale)}
            elif kind == "Path" and _LED_NAME.match(name) and a.get("Data"):
                key = keyboard["keys"].setdefault(str(int(_LED_NAME.match(name).group(1))), {})
                key["glyph"], key["glyph_rect"] = a["Data"], _rect(a, offset=offset)
            elif kind == "Path" and _MASK_NAME.match(name):
                key = keyboard["keys"].setdefault(str(int(_MASK_NAME.match(name).group(1))), {})
                key["rect"] = _rect(a, offset=offset)
        keyboard["keys"] = {led: key for led, key in keyboard["keys"].items() if key.get("rect")}
        if keyboard["keys"]:
            model["keyboard"] = keyboard
            found.append(f"keyboard: {len(keyboard['keys'])} key outlines ({os.path.basename(os.path.dirname(keyboard_file))})")

    if model:
        with open(os.path.join(DIR, "model.json"), "w") as handle:
            json.dump(model, handle)
    return found


def windows_drives() -> list[str]:
    """Mounted drives that hold a Windows AWCC install."""
    roots = glob.glob(f"/run/media/{os.environ.get('USER', '*')}/*") + glob.glob("/media/*/*") + glob.glob("/mnt/*")
    return [root for root in roots if _find(root, PLUGINS)]


def import_visuals_for_this_machine(root: str) -> list[str]:
    chassis, keyboard = load("chassis"), load("keyboard")
    if not chassis:
        raise RuntimeError("import the Windows installer first (it identifies this model)")
    platform = int(chassis["DeviceInfo"]["Model"], 16)
    return import_windows_install(root, platform, (keyboard or {}).get("DeviceInfo", {}).get("Model"))
