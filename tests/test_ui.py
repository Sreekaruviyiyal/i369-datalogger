"""UI smoke tests run against the built-in simulator (offscreen Qt)."""
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication, QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from i369.core.calibration import CalPoint, Calibration  # noqa: E402
from i369.core.csvlog import read_log  # noqa: E402
from i369.core.project import ChartConfig, Project  # noqa: E402
from i369.core.sensors import Sensor  # noqa: E402


@pytest.fixture(scope="module")
def app():
    QCoreApplication.setOrganizationName("SreeKaTest")
    QCoreApplication.setApplicationName("i369 Datalogger Test")
    a = QApplication.instance() or QApplication([])
    QSettings().clear()
    yield a


def pump(app, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)


@pytest.fixture
def win(app, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Discard)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: QMessageBox.Ok)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: QMessageBox.Ok)
    from i369.ui.main_window import MainWindow
    w = MainWindow(library_path=str(tmp_path / "lib.i369lib"), restore_last=False)
    w.show()
    yield w
    w.disconnect_device()
    w._saved_json = w._project_json()
    w.close()


def test_simulator_end_to_end(app, win, tmp_path):
    # sensor with a calibration: raw (mV/V-like) -> kN
    s = win.library.add(Sensor(name="LC-10kN", sensor_type="Load cell", serial="X1", capacity=10, capacity_unit="kN"))
    s.add_calibration(Calibration(method="poly", order=1, unit="kN",
                                  points=[CalPoint(0, 0.0), CalPoint(10, 2.0)]).fit())
    win.library.save()
    win.project.channels[0].sensor_id = s.id
    win.project.channels[0].unit = "N"
    win.conn.sim.setChecked(True)
    win.conn.variant.setCurrentIndex(win.conn.variant.findData(6))
    win.logp.set_rate(50)
    win.logp.folder.setText(str(tmp_path))
    win.channels_changed(rebuild_table=True)
    win.connect_device()
    assert win.acq is not None
    pump(app, 0.6)
    assert win.store.size > 10
    raw = win.last_raw[1]
    assert win.last_val[1] == pytest.approx(raw * 5 * 1000, rel=1e-6)  # kN -> N
    assert set(win.board.tiles) == {1, 2, 3, 4, 5, 6}
    # tare
    win.tare(1)
    pump(app, 0.2)
    assert abs(win.last_val[1]) < abs(raw * 5000) * 0.2
    # log for a while
    win.start_logging()
    pump(app, 0.6)
    path = win.logger.path
    win.stop_logging()
    log = read_log(path)
    assert len(log["elapsed"]) >= 15
    assert log["names"][0].endswith("[N]")
    # device zero through the command queue
    win.device_zero(None)
    assert 10 in win.fake.commands
    # charts: add and draw
    win.project.charts = [ChartConfig(title="F", y_channels=[1, 2]), ChartConfig(title="XY", x_source=2, y_channels=[1])]
    win.chart_widgets_clear(); win._rebuild_charts()
    win.tabs.setCurrentIndex(1)
    pump(app, 0.3)
    assert len(win.chart_widgets) == 2
    assert len(win.chart_widgets[0].curves[1].getData()[0]) > 0
    # review mode
    win.disconnect_device()
    win.review = None
    from PySide6.QtWidgets import QFileDialog
    import unittest.mock as um
    with um.patch.object(QFileDialog, "getOpenFileName", return_value=(path, "")):
        win.open_review()
    assert win.review is not None and win.store.size == len(log["elapsed"])


def test_project_save_and_recall(app, win, tmp_path):
    win.project.channels[2].name = "Torque"
    win.project.channels[2].style.value_size = 50
    win.ind_cols.setValue(2)
    win.logp.set_rate(25)
    win.conn.sim.setChecked(True)
    win.project_path = str(tmp_path / "p.i369proj")
    assert win.save_project()
    p = Project.load(win.project_path)
    assert p.channels[2].name == "Torque" and p.channels[2].style.value_size == 50
    assert p.indicator_columns == 2 and p.logging.rate_hz == 25 and p.connection.simulator
    win.new_project()
    assert win.project.channels[2].name == "Channel 3"
    win.open_project(str(tmp_path / "p.i369proj"))
    assert win.project.channels[2].name == "Torque"
    assert win.logp.rate.value() == 25


def test_rate_is_capped(app, win):
    win.conn.baud.setCurrentIndex(win.conn.baud.findData(19200))
    win.conn.mode.setCurrentIndex(0)
    win.logp.rate.setValue(300)
    assert win.logp.rate.value() == 25
    win.logp.by_interval.setChecked(True)
    win.logp.iunit.setCurrentText("ms")
    win.logp.interval.setValue(5)
    assert win.logp.rate.value() == 25
    win.conn.baud.setCurrentIndex(win.conn.baud.findData(115200))
    win.conn.mode.setCurrentIndex(1)
    win.logp.interval.setValue(4)
    assert win.logp.rate.value() == pytest.approx(250)


def test_wizard_and_report(app, win, tmp_path):
    from i369.ui.calibration_wizard import CalibrationWizard
    from i369.ui.report import save_report_pdf
    s = Sensor(name="Torque 50", sensor_type="Torque sensor")
    w = CalibrationWizard(s, win.project.units, channels=[1, 2, 3], channel_names=win.channel_names(), raw_source=None)
    for i, (a, r) in enumerate([(0, 0.0), (10, 0.4), (20, 0.81), (30, 1.2), (40, 1.62), (50, 2.0)]):
        w._set_row(i, True, a, r)
    w.method.setCurrentIndex(1); w.order.setValue(2); w.unit.setCurrentText("N·m")
    cal = w.do_fit()
    assert cal is not None and cal.unit == "N·m" and len(cal.points) == 6
    assert cal.r_squared() > 0.999
    out = str(tmp_path / "r.pdf")
    save_report_pdf(s, cal, out)
    assert os.path.getsize(out) > 1000


def test_missing_saved_port_falls_back(app, win, monkeypatch):
    import i369.ui.panels as panels
    monkeypatch.setattr(panels, "list_ports", lambda: [("COM3", "Communications Port"), ("COM7", "USB-SERIAL CH340")])
    win.conn.sim.setChecked(False)
    win.project.connection.port = "COM13"
    win.conn.load(win.project.connection, 9)
    assert win.conn.port_name() == "COM7"  # the USB adapter, not the stale COM13
    assert "COM13 is no longer present" in win.conn.status.text()


def test_no_ports_message(app, win, monkeypatch):
    import i369.ui.panels as panels
    monkeypatch.setattr(panels, "list_ports", lambda: [])
    shown = {}
    from PySide6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: shown.setdefault("msg", a[2]))
    win.conn.sim.setChecked(False)
    win.connect_device()
    assert win.acq is None and "No COM ports were found" in shown["msg"]


def test_baud_autodetect(app, win, monkeypatch):
    from i369.core.simulator import FakeI369Serial
    import i369.ui.main_window as mw

    class BaudFake(FakeI369Serial):
        baudrate = 115200

        def write(self, data):
            return super().write(data) if self.baudrate == 19200 else len(data)

    fake = BaudFake(seed=4)
    monkeypatch.setattr(mw, "open_serial", lambda *a, **k: fake)
    import i369.ui.panels as panels
    monkeypatch.setattr(panels, "list_ports", lambda: [("COM7", "USB-SERIAL CH340")])
    win.conn.sim.setChecked(False)
    win.conn.refresh_ports()
    win.conn.baud.setCurrentIndex(win.conn.baud.findData(115200))
    win.connect_device()
    assert win.acq is not None
    assert win.conn.baud.currentData() == 19200


def test_autoselect_skips_bluetooth(app, win, monkeypatch):
    import i369.ui.panels as panels
    monkeypatch.setattr(panels, "list_ports", lambda: [
        ("COM13", "USB-Enhanced-SERIAL CH343 (COM13)"),
        ("COM3", "Standard Serial over Bluetooth link (COM3)"),
        ("COM4", "Standard Serial over Bluetooth link (COM4)")])
    win.conn.sim.setChecked(False)
    win.conn.port.clear()
    win.conn.refresh_ports()
    assert win.conn.port_name() == "COM13"


def test_variant_change_rebuilds_tiles(app, win):
    win.conn.variant.setCurrentIndex(win.conn.variant.findData(6))
    assert sorted(win.board.tiles) == [1, 2, 3, 4, 5, 6]
    win.conn.variant.setCurrentIndex(win.conn.variant.findData(3))
    assert sorted(win.board.tiles) == [1, 2, 3]


def test_device_params_shows_channel_scaling(app, win):
    from i369.core import registers as R
    from i369.ui.panels import DeviceParamsDialog
    win.conn.sim.setChecked(True)
    win.conn.variant.setCurrentIndex(win.conn.variant.findData(3))
    win.connect_device()
    win.fake.long_regs[R.channel_param_long_address(2, R.CH_SENSITIVITY)] = 13000
    # real loggers return live readings at float address 0, so channel 1 must not use it
    win.fake.regs[0] = 8.2
    rd = lambda a: win.acq.device_call(lambda d: d.read_param(a)).result(timeout=5)
    ch = lambda c: win.acq.device_call(lambda d: d.read_channel_params(c)).result(timeout=5)
    dc = lambda c, s, r, **hw: win.acq.device_call(lambda d: d.digital_calibrate(c, s, r, **hw)).result(timeout=5)
    dlg = DeviceParamsDialog(rd, lambda a, v: None, win, channels=3, raw_fn=lambda: {1: 1.5},
                             chan_fn=ch, digital_cal_fn=dc,
                             command_fn=lambda c: None)
    assert dlg.ch_table.item(1, 2).text() == "1.3"
    assert [dlg.ch_table.item(0, j).text() for j in range(6)] == ["1000", "50000", "2", "0", "0", "10000"]
    assert dlg.ch_table.item(0, 6).text() == "1.5"
    dc(1, 2.0, 20000)
    assert win.fake.long_regs[R.channel_param_long_address(1, R.CH_SENSITIVITY)] == 20000
    assert win.fake.long_regs[R.channel_param_long_address(1, R.CH_SENSOR_RANGE)] == 20000
    assert win.fake.commands[-1] == 21
    dc(2, 2.0, 10000, hw_full=R.FACTORY_HW_FULL, hw_zero=0)
    assert win.fake.long_regs[R.channel_param_long_address(2, R.CH_HW_FULL)] == 202700
    assert win.fake.commands[-1] == 22
    win.fake.signal_override = [0.64] + [0.0] * 8
    win.acq.device_call(lambda d: d.command(R.CMD_HW_FULL_SAVE_BASE + 1)).result(timeout=5)
    assert win.fake.long_regs[R.channel_param_long_address(1, R.CH_HW_FULL)] > 0


def test_live_readings_independent_of_logging_interval(app, win):
    from i369.core import registers as R
    win.conn.sim.setChecked(True)
    win.conn.variant.setCurrentIndex(win.conn.variant.findData(3))
    win.logp.by_interval.setChecked(True)
    win.logp.iunit.setCurrentText("s")
    win.logp.interval.setValue(2)
    assert win.logp.rate_value() == pytest.approx(0.5)
    assert win.logp.rate.specialValueText() == win.logp.rate.text()  # shows "below 1 sample/s"
    win.connect_device()
    win.fake.signal_override = [1.3] + [0.0] * 8
    pump(app, 1.5)
    t_live, *_ = win.live.window(None)
    t_rec, *_ = win.store.window(None)
    assert len(t_live) >= 8  # read at ~10 samples/s for live readings
    assert 1 <= len(t_rec) <= 2  # charts and file get one sample per 2 s
    assert win.last_raw[1] == pytest.approx(1.3, rel=1e-3)  # shown in mV/V
    assert win.processors[1].unit == "mV/V"
    win.disconnect_device()


def test_rate_and_interval_have_no_decimals(app, win):
    assert win.logp.rate.decimals() == 0 and win.logp.interval.decimals() == 0


def test_indicator_decimals_from_style_dialog(app, win, monkeypatch):
    from i369.ui import indicators
    monkeypatch.setattr(indicators.StyleDialog, "exec", lambda self: (self.decimals.setValue(1), True)[1])
    win.edit_style(1)
    assert win.project.channels[0].decimals == 1


def test_channel_uses_chosen_library_calibration(app, win):
    from i369.core.calibration import Calibration, CalPoint
    from i369.core.sensors import Sensor
    s = win.library.add(Sensor(name="Disp 10", sensor_type="Displacement", capacity=10, capacity_unit="mm"))
    old = Calibration(method="poly", order=1, unit="mm", points=[CalPoint(0, 0.0), CalPoint(10, 2.0)]).fit()
    new = Calibration(method="poly", order=1, unit="mm", points=[CalPoint(0, 0.0), CalPoint(20, 2.0)]).fit()
    s.add_calibration(old); s.add_calibration(new)
    win.channels_changed(rebuild_table=True)
    t = win.channel_table.table
    sensor = t.cellWidget(0, 2)
    sensor.setCurrentIndex(sensor.findData(s.id))
    pump(app, 0.2)
    assert win.processors[1].cal.id == new.id  # sensor's active calibration by default
    calc = t.cellWidget(0, 3)
    assert calc.isEnabled() and calc.count() == 3
    calc.setCurrentIndex(calc.findData(old.id))
    pump(app, 0.2)
    assert win.project.channels[0].calibration_id == old.id
    assert win.processors[1].cal.id == old.id
    assert win.processors[1].value(1.0) == pytest.approx(5.0)
