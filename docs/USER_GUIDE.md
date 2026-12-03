# SreeKa i369 Datalogger: quick guide

1. **Connect.** Plug in the USB-RS485 adapter, choose its COM port, baud rate (factory default 19200), format and address, then press **Connect** (F5). Press **Detect** first if you are not sure whether the logger has 3, 6 or 9 channels.
2. **Add sensors.** Open **Sensors › Sensor library** (Ctrl+L), press **New** and fill in the details.
3. **Calibrate.** In the library press **New calibration…**, or press **Calibrate…** on a channel. Pick the live channel, the method (10-point linearisation or polynomial) and the unit. For each point, type the applied value, apply the load and press **Capture**. Press **Fit and check**, review the errors, then **Save**. The new calibration becomes active.
4. **Assign.** On the **Channels** tab pick the sensor and unit for each channel. Use **Tare** for a software zero or **Zero logger** to zero inside the logger.
5. **Indicators.** Double-click a tile (or right-click › Style) to change fonts, colours and alarms. **Style all…** applies one style to every channel. **Full screen** (F11) shows the tiles on a whole monitor; Esc closes it.
6. **Charts.** **+ Add chart**, then pick X (time or a channel) and Y channels. The ⚙ button edits a chart, PNG saves it.
7. **Log.** Set the rate as samples/s or as an interval. The panel shows the maximum for the current link and caps higher values. Choose a folder and press **Start logging**. Files are named `<prefix>_<date>_<time>.csv`.
8. **Review.** **File › Open log for review** loads a CSV into the charts.
9. **Save the project.** **File › Save project** stores all settings in a `.i369proj` file; open it later to restore everything.

High-speed mode switches the logger to streaming (active upload) for rates above 100 samples/s. It needs 115200 baud. The software switches the logger back to Modbus when you disconnect.
