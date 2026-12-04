# PyInstaller spec for SreeKa i369 Datalogger (one-folder build)
import os

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

a = Analysis(
    [os.path.join(ROOT, "run.py")],
    pathex=[ROOT],
    datas=[(os.path.join(ROOT, "i369", "assets"), os.path.join("i369", "assets"))],
    hiddenimports=["serial.tools.list_ports"],
    excludes=["tkinter", "matplotlib", "PyQt5", "PyQt6", "PySide2", "IPython"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="i369Datalogger",
    icon=os.path.join(ROOT, "i369", "assets", "i369.ico"),
    console=False,
    version=os.path.join(SPECPATH, "version_info.txt") if os.path.exists(os.path.join(SPECPATH, "version_info.txt")) else None,
)
coll = COLLECT(exe, a.binaries, a.datas, name="i369Datalogger")
