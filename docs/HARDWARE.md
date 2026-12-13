# Hardware notes

What the app talks to, and what was learned on an Alienware x16 R2 (firmware
of the light controller 2.1.23, platform id `0x1302`, 70 zones). Items marked
*measured* were checked with a camera pointed at the laptop.

## Chassis lights: AW-ELC, USB `187c:0550` / `187c:0551`

hidraw, 33-byte reports with report id 0 ("AlienFX API v4"). Code: `awcc/elc.py`.

| Command | Bytes | Purpose |
| --- | --- | --- |
| Report | `03 20 00` / `03 20 02` | firmware version / platform id and zone count |
| Animation | `03 21 <sub hi lo> <slot hi lo>` | sub `0001` new, `0003` finish and play |
| Select zones | `03 23 01 <page> <count> <ids...>` | up to 28 zone ids per packet |
| Add actions | `03 24` + up to 3 × `<mode> <duration hi lo> <tempo hi lo> <r g b>` | mode 0 colour, 1 pulse, 2 morph |
| Dim | `03 26 <100 - percent> <page> <count> <ids...>` | brightness |

- Only the volatile slot `ffff` is used, so nothing is written to the
  controller's flash and a reboot returns to the firmware's defaults.
- Pulse (*measured*): the blink period is twice the tempo. A tempo equal to or
  above the duration gives a steady light; the duration alone does not set the rate.
- On the x16 R2 the zones are the lid logo, the rear "stadium" ring and the
  touchpad. The touchpad lights as one surface, and its light times out after a
  few seconds unless the BIOS setting `TouchpadBacklight` is `AlwaysOn`.

## Keyboard: Darfon per-key RGB, USB `0d62:*`

hidraw, 64-byte feature reports with report id `0xCC`. Code: `awcc/keyboard.py`.

- Built-in effects are started with command `80`. Effect codes: `01` fixed
  colour, `02` breathing, `03` rainbow wave, `0A` scanner, `0E` spectrum.
- A fixed colour must use effect `01` (speed 1, parameter 1). Effect `00` is
  ignored, and the previous animation keeps running (*measured*).
- Per-key colours use the `8C` command family: an enable table of 140 LEDs in
  three packets (`05`, `06`, `07`), then blocks of 15 × `<LED id + 1> <r g b>`
  (`02`), then `13` to commit.
- LED ids run in rows of 20. The space bar has no LED on the x16 R2.
- Which LED sits under which key comes from Dell's per-model metadata (see the
  README on importing it).

## Thermal profiles, fans, sensors: kernel `alienware-wmi`

- Profiles: `/sys/firmware/acpi/platform_profile`. Writing `custom` there fails
  with EINVAL; it has to go to `/sys/class/platform-profile/platform-profile-*/profile`.
- power-profiles-daemon does not notice a profile written behind its back and
  may later restore its own, so the app sets it first with `powerprofilesctl`.
- Fans: `fanN_boost` (0 to 255) in the `alienware_wmi` hwmon device. Boost also
  works in the Balanced profile, not only in Custom. On the x16 R2 a boost of
  150 took the fans from about 2300 to 4200 RPM.

## Firmware settings: kernel `dell-wmi-sysman`

Under `/sys/class/firmware-attributes/dell-wmi-sysman/attributes`; only root can
read or write `current_value`. Used here: `TouchpadBacklight`,
`KbdBacklightTimeoutAc`, `KbdBacklightTimeoutBatt`, `PrimaryBattChargeCfg`,
`CustomChargeStart`, `CustomChargeStop`. `TouchpadBacklight` takes effect
immediately, without a reboot (*measured*).
