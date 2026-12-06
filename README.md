<p align="center"><img src="assets/avava_icon.svg" width="96" alt="Avava"></p>

<h1 align="center">DP832 Control</h1>

<p align="center">A modern desktop app for <b>RIGOL DP832A</b> and <b>DP832</b> bench power supplies<br>(both models, including DP832 units with options unlocked) · Windows · macOS · Linux<br>
English · <a href="README.ru.md">Русский</a> · <a href="README.uk.md">Українська</a></p>

<p align="center"><a href="https://send.monobank.ua/jar/2zZwypswRh"><img src="https://img.shields.io/badge/%F0%9F%8D%BA_Buy_me_a_beer-Monobank-ffc52b?style=for-the-badge" alt="Buy me a beer"></a></p>

![DP832 Control](assets/screenshot_en_chart.png)

## Why

RIGOL's own Ultra Sigma / Ultra Power software dates from 2016, has a fixed-size window that does not fit
many screens, and uses only a part of what the supply can do. DP832 Control is a free replacement with a large,
readable display and access to the built-in timer, delayer and protection features.

## Features

- **Big display (F11)** — huge V / A / W of all channels full-screen; **↗** on a channel opens it in its own always-on-top window that you can stretch over a second monitor; drag a channel by its name to reorder
- **Three channel cards** — big V / A / W readouts, CV/CC indicator, output on/off, setpoints with mouse-wheel
  adjustment (Ctrl = ×10), quick voltage buttons, OVP/OCP with trip indicator and reset, CH1→CH2 tracking.
- **Charge and energy counters** — mAh and Wh per channel (handy for charging batteries or measuring a device's consumption).
- **Live chart** — voltage, current or power of all channels, 30 s … 6 h window, hover for exact values,
  min/max/average table, full logging to CSV.
- **Timer (output program)** — up to 2048 steps of V / A / time, built-in templates of the app and of the supply itself
  (sine, pulse, ramp, rise, fall, exponential…), read the program back from the supply. The supply runs it on its own.
- **Delayer** — switch an output on and off by a step pattern, with a stop condition (e.g. stop when U > 4.2 V).
- **I-V sweep** — step the voltage, measure the current, plot the curve of a diode, LED or load; export to CSV.
- **SCPI console** and **supply settings** — beeper, over-temperature protection, on/off sync, track mode,
  display mode, brightness, front-panel lock, memory slots 1–10.
- **F12** turns all outputs off.
- **Demo mode** — try everything without a power supply.
- Languages: English, Русский, Українська.

![Timer](assets/screenshot_en_timer.png)

## Download

Get **DP832-Control-win64.zip** from [Releases](../../releases), unzip and run `DP832 Control.exe`.
No Python needed. Windows may show a SmartScreen warning because the app is not code-signed:
click **More info → Run anyway**.

**macOS (Apple Silicon, M1 and newer):** get **DP832-Control-macOS-arm64.zip**, unzip and drag *DP832 Control* to Applications.
The app is not signed by Apple, so on first launch macOS blocks it: open *System Settings → Privacy & Security*,
scroll down and click **Open Anyway** (or run `xattr -dr com.apple.quarantine "/Applications/DP832 Control.app"` in Terminal).
Tested on macOS with a real DP832 over LAN.

**Intel Mac / Linux:** run from source (Python 3.9+): `pip3 install -r requirements.txt`, then `python3 dp_gui.py`. Use LAN — no drivers needed.

## Connecting the supply

- **LAN (recommended, no drivers):** on the supply open *Utility → I/O → LAN*, enable it (DHCP).
  In the app choose *Network (LAN)*, press **Find** — the supply is connected automatically —
  or type its IP address. The app talks to TCP port 5555 and falls back to VISA (`TCPIP0::IP::INSTR`) if needed.
- **USB:** needs a VISA driver (NI-VISA or Keysight IO Libraries; NI-VISA is installed together with RIGOL Ultra Sigma).
  Choose *USB*, press **Find**, then **Connect**.
- Close Ultra Sigma / Ultra Power while using this app.

## Run from source

```
pip install -r requirements.txt
python dp_gui.py            # or: python dp_gui.py --demo
```
Build the EXE yourself with `build_exe.bat` (PyInstaller).

## Status

Tested on a DP832 reporting DP832A, firmware 00.01.16, over LAN: readouts, setpoints, protections,
system settings, reading the timer program and powering a real load. USB and uploading timer/delayer programs to the
supply are implemented following the RIGOL *DP800 Programming Guide* but have so far been tested in demo mode only.
Other DP800 models (DP831, DP821, DP811) may work but are untested.

## Reporting a problem

Open an [issue](../../issues) and include: supply model and firmware (*Utility → System info*),
connection type (LAN/USB), what you did and what happened, and the text from the *SCPI console* tab
or the status bar if there was an error.

## Safety

The app sends commands to real hardware that can damage connected devices. Check voltage and current limits before
turning an output on. Provided without warranty — see the license.

## Support

If DP832 Control saves you time, you can [buy the author a beer 🍺](https://send.monobank.ua/jar/2zZwypswRh). Thank you!

## License

GPL-3.0-or-later. Copyright © 2026 Avava (AvavaLab).

Developed by Avava with AI assistance.
Not affiliated with or endorsed by RIGOL Technologies. RIGOL, DP832 and Ultra Sigma are trademarks of their owners.
