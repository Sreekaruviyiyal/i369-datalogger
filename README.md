# SreeKa i369 Datalogger

<img src="i369/assets/i369_512.png" width="96" align="right" alt="i369 icon">

Windows desktop software for the **SreeKa i369** multi-channel bridge datalogger (3, 6 and 9 channel variants), connected over **USB-RS485**. It works with any full-bridge sensor: load cells, torque sensors, bridge-type displacement sensors and pressure transducers.

![Indicators](docs/screen_indicators.png)

## Features

| Area | What it does |
| --- | --- |
| Connection | USB-RS485, 2400 to 115200 baud, 8N1/8N2, address 1 to 128, auto-reconnect, 3/6/9 channel detection. Standard (Modbus polling) and high-speed (streaming) modes. Built-in simulator for demos without hardware. |
| Sensors and units | Sensor library (type, make, model, serial, capacity, rated output). Units per type: N, kN, kgf, tf, lbf, gf · N·m, kN·m, N·cm, kgf·m, lbf·ft, lbf·in · µm, mm, cm, in · kPa, bar, MPa, psi · mV/V, raw. Custom units. |
| Calibration | Wizard with live capture (averaged), up to 10 points per direction, **10-point linearisation** or **polynomial (order 1 to 5)**, fit table, R², max error % FS, hysteresis, history with an active calibration, due dates, import/export, PDF report. |
| Indicators | One tile per channel; font, sizes, value (FG) and background (BG) colours, border, peak/valley/peak-to-peak, alarm limits, columns, full-screen view. |
| Charts | Any number of charts; X = time (s, min, clock) or any channel; Y left and right; auto or fixed scale; time window; zoom, pan, cursor; PNG export; review saved logs. |
| Logging | Rate entered as samples/s **or** as a time interval; capped to the link maximum; start triggers (manual, value, clock time) and stop triggers (manual, duration, value); CSV written continuously. |
| CSV export | Header with project, logger, channels, sensors and calibration IDs; calibrated values and optional raw values; comma or semicolon, point or comma decimal. |
| Projects | `.i369proj` files save and recall every setting, including window layout, and embed the sensors used. |

### Maximum sampling rate (all channels)

| Link | Mode | Max |
| --- | --- | --- |
| 19200 baud (factory default) | Standard | 25 samples/s |
| 115200 baud | Standard | 100 samples/s |
| 115200 baud | High-speed | 311 samples/s (logger limit 320) |

These are calculated from the frame sizes and will be confirmed on hardware.

## Running from source

```
pip install -r requirements.txt
python run.py
```

Tick **Use built-in simulator** in the Connection panel to try everything without a logger.

## Tests

```
pip install -r requirements-dev.txt
python -m pytest
```

The Modbus tests use the example frames from the i369 hardware manual.

## Windows installer

Every push builds `SreeKa-i369-Datalogger-Setup-<version>.exe` in GitHub Actions (artifact on the workflow run). Pushing a tag such as `v0.1.0` also attaches the installer to a GitHub release. The installer adds Start menu and desktop shortcuts and opens `.i369proj` files with the app.

To build locally on Windows: `python packaging/make_version_info.py`, then `pyinstaller packaging/i369.spec`, then compile `packaging/installer.iss` with Inno Setup 6.

## Project layout

```
i369/core   device driver, simulator, calibration, units, sensors, project, CSV, triggers (no Qt)
i369/ui     PySide6 user interface
i369/assets icon and splash banner (regenerate with tools/make_assets.py)
packaging   PyInstaller spec and Inno Setup script
tests       pytest suite (core + offscreen UI)
```
