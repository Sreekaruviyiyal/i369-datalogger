import datetime as dt
import math
import os
import time

import numpy as np
import pytest

from i369.core import modbus as mb
from i369.core import registers as R
from i369.core.acquisition import Acquisition
from i369.core.calibration import CalPoint, Calibration, CalibrationError
from i369.core.csvlog import ColumnInfo, CsvLogger, read_log
from i369.core.device import ActiveUploadParser, ModbusDevice, StreamDevice
from i369.core.project import ChartConfig, Project
from i369.core.rates import clamp_rate, interval_to_rate, max_rate, rate_to_interval
from i369.core.sensors import Sensor, SensorLibrary, export_calibration, import_calibration
from i369.core.simulator import FakeI369Serial
from i369.core.triggers import TriggerState
from i369.core.units import Unit, UnitRegistry


# ---- Modbus frames from the hardware manual --------------------------------
@pytest.mark.parametrize("hexframe", [
    "01 03 03 00 00 02 C4 4F",
    "01 03 01 00 00 02 C5 F7",
    "01 03 03 00 00 12 C5 83",
    "01 10 03 20 00 02 04 00 00 00 01 24 87",
    "01 10 03 1E 00 02 04 00 00 01 F4 67 C8",
    "01 10 03 20 00 02 04 00 00 00 0B A4 80",
    "01 10 00 CC 00 02 04 40 A0 00 00 EA 48",
    "01 10 03 20 00 02 04 00 00 00 1E 65 4F",
    "01 10 00 D8 00 02 04 44 00 00 00 EB A5",
])
def test_manual_frames_crc(hexframe):
    assert mb.check_crc(bytes.fromhex(hexframe))


def test_build_frames_match_manual():
    assert mb.read_request(1, 0x0300, 2) == bytes.fromhex("01 03 03 00 00 02 C4 4F")
    assert mb.write_request(1, R.COMMAND, mb.encode_long(1)) == bytes.fromhex("01 10 03 20 00 02 04 00 00 00 01 24 87")
    assert mb.write_request(1, R.ZERO_TRACKING, mb.encode_float(5.0)) == bytes.fromhex("01 10 00 CC 00 02 04 40 A0 00 00 EA 48")


def test_decode_manual_examples():
    assert mb.decode_floats(bytes.fromhex("42 BB 00 00")) == [93.5]
    assert mb.decode_longs(bytes.fromhex("00 00 03 A7")) == [935]


# ---- device against simulator ---------------------------------------------
def test_modbus_device_reads_and_zeroes():
    ser = FakeI369Serial(seed=1, noise=0)
    dev = ModbusDevice(ser, channels=9)
    raws = dev.read_raw()
    assert len(raws) == 9 and raws[0] != 0
    dev.zero(1)
    assert ser.commands == [1]
    assert abs(dev.read_raw()[0]) < 80  # logger readings (counts / 100)
    dev.write_param(R.FILTER_COEFF, 12)
    assert dev.read_param(R.FILTER_COEFF) == 12


def test_detect_channels():
    assert ModbusDevice(FakeI369Serial(channels=6, seed=1)).detect_channels() == 6
    assert ModbusDevice(FakeI369Serial(channels=3, seed=1)).detect_channels() == 3


def test_active_upload_parser_resyncs():
    import struct
    body = struct.pack(">9i", *range(1000, 1009))
    frame = body + bytes([sum(body) & 0xFF])
    p = ActiveUploadParser(decimals=3)
    out = p.feed(b"\x07\x08" + frame + frame[:10])
    out += p.feed(frame[10:])
    assert len(out) == 2 and out[0][0] == pytest.approx(1.0)


def test_stream_device_with_simulator():
    ser = FakeI369Serial(seed=2)
    dev = StreamDevice(ser, interval_s=0.005)
    dev.start_stream()
    got = []
    t_end = time.monotonic() + 0.3
    while time.monotonic() < t_end:
        got += dev.read_samples()
        time.sleep(0.01)
    dev.stop_stream()
    assert 30 <= len(got) <= 80
    assert int(ser.regs[R.RS485_MODE]) == R.MODE_MODBUS


def test_acquisition_thread_rate_and_commands():
    ser = FakeI369Serial(seed=3)
    acq = Acquisition(lambda: ModbusDevice(ser), rate_hz=50)
    acq.start()
    time.sleep(0.5)
    fut = acq.device_call(lambda d: d.zero(None))
    fut.result(timeout=2)
    acq.stop()
    n = len(acq.drain())
    assert 15 <= n <= 30
    assert R.CMD_ZERO_ALL in ser.commands


# ---- rates ------------------------------------------------------------------
def test_rate_limits():
    assert max_rate(19200, "polling") == 25
    assert max_rate(115200, "polling") == 100
    assert 300 <= max_rate(115200, "stream") <= 320
    assert clamp_rate(1000, 115200, "polling") == (100, True)
    assert clamp_rate(10, 115200, "polling") == (10, False)
    assert interval_to_rate(10, "ms") == pytest.approx(100)
    assert rate_to_interval(2, "s") == pytest.approx(0.5)


# ---- units ------------------------------------------------------------------
def test_units():
    reg = UnitRegistry()
    assert reg.convert(1.0, "Load cell", "kN", "N") == pytest.approx(1000)
    assert reg.convert(100.0, "Load cell", "kgf", "kN") == pytest.approx(0.980665)
    assert reg.convert(1.0, "Torque sensor", "lbf·ft", "N·m") == pytest.approx(1.35582, rel=1e-5)
    assert reg.convert(25.4, "Displacement sensor", "mm", "in") == pytest.approx(1.0)
    reg.add_custom("Load cell", Unit("daN", 10.0))
    assert reg.convert(1.0, "Load cell", "daN", "N") == pytest.approx(10)
    reg2 = UnitRegistry.from_dict(reg.to_dict())
    assert "daN" in reg2.names_for("Load cell")


# ---- calibration --------------------------------------------------------------
def _points(f, n=10):
    raws = np.linspace(0, 2.0, n)
    return [CalPoint(applied=float(f(r)), raw=float(r)) for r in raws]


def test_linear_10_point_exact_at_points_and_extrapolates():
    cal = Calibration(method="linear", points=_points(lambda r: 50 * r + 3 * r * r)).fit()
    for p in cal.points:
        assert cal.apply(p.raw) == pytest.approx(p.applied)
    # beyond range: end segment is extended
    x = cal.lin_x
    y = cal.lin_y
    slope = (y[-1] - y[-2]) / (x[-1] - x[-2])
    assert cal.apply(2.5) == pytest.approx(y[-1] + slope * 0.5)
    assert cal.max_error_pct_fs() == pytest.approx(0, abs=1e-9)


def test_polynomial_recovers_cubic():
    f = lambda r: 1.5 + 40 * r - 2 * r ** 2 + 0.5 * r ** 3
    cal = Calibration(method="poly", order=3, points=_points(f)).fit()
    assert cal.apply(1.234) == pytest.approx(f(1.234), rel=1e-9)
    a = cal.raw_coefficients()
    assert a == pytest.approx([1.5, 40, -2, 0.5], rel=1e-6, abs=1e-9)
    assert cal.r_squared() == pytest.approx(1.0)


def test_polynomial_well_conditioned_with_large_raw():
    f = lambda r: 0.002 * r + 1e-9 * r ** 2
    pts = [CalPoint(applied=f(r), raw=r) for r in np.linspace(0, 500000, 10)]
    cal = Calibration(method="poly", order=5, points=pts).fit()
    assert cal.apply(250000) == pytest.approx(f(250000), rel=1e-7)


def test_calibration_errors_and_hysteresis():
    with pytest.raises(CalibrationError):
        Calibration(method="poly", order=3, points=_points(lambda r: r, n=3)).fit()
    pts = [CalPoint(0, 0.0, "up"), CalPoint(100, 1.0, "up"), CalPoint(100, 1.0, "down"), CalPoint(0, 0.01, "down")]
    cal = Calibration(method="poly", order=1, points=pts).fit()
    assert cal.hysteresis_pct_fs() == pytest.approx(1.0, rel=0.05)


def test_due_date():
    cal = Calibration(due_date="2026-01-01")
    assert cal.is_overdue(dt.date(2026, 6, 1))
    assert not cal.is_overdue(dt.date(2025, 6, 1))


# ---- sensor library / project ------------------------------------------------
def test_sensor_library_roundtrip(tmp_path):
    lib = SensorLibrary(str(tmp_path / "lib.i369lib"))
    s = lib.add(Sensor(name="LC 5 kN", serial="A1", capacity=5, capacity_unit="kN"))
    cal = Calibration(method="poly", order=2, unit="kN", points=_points(lambda r: 2.5 * r)).fit()
    s.add_calibration(cal)
    lib.save()
    lib2 = SensorLibrary.load(lib.path)
    s2 = lib2.get(s.id)
    assert s2.active.id == cal.id
    assert s2.active.apply(1.0) == pytest.approx(2.5)
    p = str(tmp_path / "c.json")
    export_calibration(s2, s2.active, p)
    meta, c3 = import_calibration(p)
    assert meta["serial"] == "A1" and c3.apply(2.0) == pytest.approx(5.0)


def test_project_roundtrip(tmp_path):
    p = Project(name="Bench test", variant=6)
    p.channels[0].name = "Force"
    p.channels[0].style.bg = "#000000"
    p.charts.append(ChartConfig(title="F vs D", x_source=2, y_channels=[1]))
    p.units.add_custom("Load cell", Unit("daN", 10.0))
    path = str(tmp_path / "t.i369proj")
    p.save(path)
    q = Project.load(path)
    assert q.name == "Bench test" and q.variant == 6
    assert q.channels[0].style.bg == "#000000"
    assert q.charts[1].x_source == 2
    assert q.active_channels == [1, 2, 3, 4, 5, 6]
    assert "daN" in q.units.names_for("Load cell")


# ---- CSV ---------------------------------------------------------------------
@pytest.mark.parametrize("delim,dec", [(",", "."), (";", ",")])
def test_csv_roundtrip(tmp_path, delim, dec):
    path = str(tmp_path / "log.csv")
    cols = [ColumnInfo(1, "Force", "kN"), ColumnInfo(2, "Disp", "mm")]
    lg = CsvLogger(path, cols, include_raw=True, delimiter=delim, decimal=dec, decimals=[3, 3],
                   meta={"Project": "Demo"})
    for i in range(5):
        lg.write(time.time(), i * 0.1, [i * 1.5, -i], [i * 0.01, i * 0.02])
    lg.close()
    log = read_log(path)
    assert log["names"][0] == "Force [kN]"
    assert log["columns"][0] == pytest.approx([0, 1.5, 3, 4.5, 6])
    assert log["elapsed"][-1] == pytest.approx(0.4)


# ---- triggers ------------------------------------------------------------------
def test_triggers():
    p = Project()
    s = p.logging
    s.start_trigger, s.start_channel, s.start_value = "value", 1, 10.0
    s.stop_trigger, s.stop_duration_s = "duration", 5
    t = TriggerState(s)
    assert not t.should_start({1: 5})
    assert t.should_start({1: 12})
    assert not t.should_stop(4.9, {})
    assert t.should_stop(5.0, {})


def test_max_ten_points_per_direction():
    pts = [CalPoint(i, i * 0.1) for i in range(11)]
    with pytest.raises(CalibrationError):
        Calibration(points=pts).fit()
    pts = [CalPoint(i, i * 0.1) for i in range(10)] + [CalPoint(i, i * 0.1 + 0.001, "down") for i in range(10)]
    Calibration(method="poly", order=2, points=pts).fit()


def test_port_error_messages():
    from i369.core.device import port_error_message
    m = port_error_message("COM13", FileNotFoundError(2, "The system cannot find the file specified."),
                           [("COM5", "USB-SERIAL CH340")])
    assert "COM13 is not on this computer" in m and "COM5 (USB-SERIAL CH340)" in m and "Device Manager" in m
    m = port_error_message("COM5", PermissionError(13, "Access is denied."), [])
    assert "in use by another program" in m


def test_open_missing_port_raises_port_error():
    from i369.core.device import PortError, open_serial
    with pytest.raises(PortError) as e:
        open_serial("/dev/does-not-exist-i369", 19200)
    assert "not on this computer" in str(e.value)


def test_port_ranking_prefers_usb_over_bluetooth():
    from i369.core.device import port_rank
    assert port_rank("Standard Serial over Bluetooth link (COM3)", "BTHENUM\\{0000}") == 2
    assert port_rank("USB-Enhanced-SERIAL CH343 (COM13)", "USB VID:PID=1A86:55D3") == 0
    assert port_rank("Communications Port (COM1)", "ACPI\\PNP0501") == 1


def test_write_timeout_becomes_clear_error():
    from i369.core.device import DeviceError

    class BadPort(FakeI369Serial):
        def write(self, data):
            raise Exception("Write timeout")

    dev = ModbusDevice(BadPort())
    assert not dev.ping()
    assert "write timeout" in dev.last_error and "Bluetooth" in dev.last_error


def test_param_read_retries_after_missed_reply():
    class Flaky(FakeI369Serial):
        drops = 2

        def write(self, data):
            if self.drops:
                self.drops -= 1
                return len(data)  # logger ignores the request
            return super().write(data)

    ser = Flaky(seed=5)
    ser.timeout = 0.05
    dev = ModbusDevice(ser)
    assert dev.read_param(R.FILTER_COEFF) == 8
    assert dev.errors == 2


def test_frames_are_spaced():
    ser = FakeI369Serial(seed=6)
    dev = ModbusDevice(ser)
    t0 = time.monotonic()
    for _ in range(10):
        dev.read_param(R.DECIMALS)
    assert time.monotonic() - t0 >= 9 * 0.002
