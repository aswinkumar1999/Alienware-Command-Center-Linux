#!/bin/sh
# Installs Alienware Command Center for the current user.
#   ./install.sh          user part: launcher, app menu entry, start at login
#   sudo ./install.sh     system part: udev rules for device access (run once)
set -e
here=$(cd "$(dirname "$0")" && pwd)

if [ "$(id -u)" -eq 0 ]; then
    install -m 644 "$here/data/70-awcc.rules" /etc/udev/rules.d/70-awcc.rules
    udevadm control --reload
    udevadm trigger --subsystem-match=hidraw --subsystem-match=hwmon --subsystem-match=platform-profile
    udevadm settle
    echo "udev rules installed."
    user=${SUDO_USER:-}
    if [ -n "$user" ] && ! id -nG "$user" | tr ' ' '\n' | grep -qx plugdev; then
        echo "Note: add $user to the plugdev group for thermal/fan control: usermod -aG plugdev $user"
    fi
    exit 0
fi

mkdir -p "$HOME/.local/bin" "$HOME/.local/share/applications" \
    "$HOME/.local/share/icons/hicolor/scalable/apps" "$HOME/.config/autostart"
reinstall=; [ -e "$HOME/.local/share/applications/awcc.desktop" ] && reinstall=1
ln -sf "$here/bin/awcc" "$HOME/.local/bin/awcc"
cp "$here/data/awcc.svg" "$HOME/.local/share/icons/hicolor/scalable/apps/awcc.svg"
entry="[Desktop Entry]
Type=Application
Name=Alienware Command Center
Comment=Lighting, thermal profiles and fans
Icon=awcc
Terminal=false
Categories=Settings;HardwareSettings;"
# Quoted, so a folder name with spaces still works. The app runs from this
# folder: run ./install.sh again if you move it.
printf '%s\nExec="%s"\n' "$entry" "$here/bin/awcc" > "$HOME/.local/share/applications/awcc.desktop"
# Start at login - unless this is a re-install and it was switched off in the app.
if [ -z "$reinstall" ] || [ -f "$HOME/.config/autostart/awcc.desktop" ]; then
    printf '%s\nExec="%s" --hidden\nX-GNOME-Autostart-enabled=true\nX-GNOME-Autostart-Delay=2\n' \
        "$entry" "$here/bin/awcc" > "$HOME/.config/autostart/awcc.desktop"
fi
python3 -c 'import PyQt5.QtWidgets' 2>/dev/null || echo "Note: PyQt5 is missing: sudo apt install python3-pyqt5"
echo "Installed for $USER: 'awcc' command, app menu entry, start at login."
[ -f /etc/udev/rules.d/70-awcc.rules ] || echo "Next: sudo $here/install.sh   (device permissions, once)"
