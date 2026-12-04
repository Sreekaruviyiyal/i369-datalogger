"""Application entry point with splash screen."""
from __future__ import annotations

import sys
import time

from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication, QSplashScreen

from . import APP_NAME, APP_SHORT, COMPANY, __version__


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    QCoreApplication.setOrganizationName(COMPANY)
    QCoreApplication.setApplicationName(APP_SHORT)
    QCoreApplication.setApplicationVersion(__version__)
    if sys.platform == "win32":
        try:  # own taskbar icon instead of python.exe's
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(f"{COMPANY}.i369.Datalogger")
        except Exception:
            pass
    app = QApplication(argv)
    app.setStyle("Fusion")
    from .ui.common import app_icon, asset
    app.setWindowIcon(app_icon())
    splash = QSplashScreen(QPixmap(asset("splash.png")))
    splash.show()
    splash.showMessage(f"  Version {__version__}   •   Loading…", Qt.AlignBottom | Qt.AlignLeft, Qt.white)
    app.processEvents()
    t0 = time.monotonic()
    from .ui.main_window import MainWindow  # heavy imports while the splash shows

    project = next((a for a in argv[1:] if a.lower().endswith(".i369proj")), None)
    win = MainWindow(project_path=project)
    while time.monotonic() - t0 < 1.5:
        app.processEvents()
        time.sleep(0.02)
    win.show()
    splash.finish(win)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
