#!/bin/sh
# Removes Alienware Command Center. Run with sudo as well to remove the udev rules.
if [ "$(id -u)" -eq 0 ]; then
    rm -f /etc/udev/rules.d/70-awcc.rules
    udevadm control --reload
    # Hand the devices back to their default permissions now, not at the next boot.
    udevadm trigger --subsystem-match=hidraw --subsystem-match=hwmon --subsystem-match=platform-profile
    for file in /sys/firmware/acpi/platform_profile /sys/class/platform-profile/*/profile /sys/class/hwmon/hwmon*/fan*_boost; do
        [ -e "$file" ] && chgrp root "$file" && chmod g-w "$file"
    done
    exit 0
fi
# Stop the tray app (it resets the fans on the way out). Only the app itself matches.
pkill -TERM -u "$(id -u)" -f '^/usr/bin/python3 (.*/)?bin/awcc( --hidden)?$' 2>/dev/null
rm -f "$HOME/.local/bin/awcc" "$HOME/.local/share/applications/awcc.desktop" \
    "$HOME/.config/autostart/awcc.desktop" "$HOME/.local/share/icons/hicolor/scalable/apps/awcc.svg"
echo "Removed. Settings remain in ~/.config/awcc; run 'sudo $0' to remove the udev rules."
