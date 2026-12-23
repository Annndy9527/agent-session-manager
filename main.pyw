"""Windows desktop entry point."""

import sys
import ctypes

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication, QMessageBox

from session_manager.design import APP_NAME, STYLE, dark_caption, font
from session_manager.window import MainWindow


def main():
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setStyle("Fusion")
    app.setFont(font())
    app.setStyleSheet(STYLE)
    if "--check" in sys.argv:
        window = MainWindow(start=False)
        window.setAttribute(Qt.WA_DontShowOnScreen)
        window.rows, window.errors = window.manager.scan()
        window.show()
        window.filter()
        app.processEvents()
        selected = window.selected()
        return int(
            bool(window.errors)
            or not window.rows
            or bool(window.sessions.rows) != bool(selected)
            or window.details.item is not selected
        )
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    handle = kernel.CreateMutexW(None, False, r"Local\AgentSessionManager.Desktop.1")
    if not handle or ctypes.get_last_error() == 183:
        QMessageBox.information(None, APP_NAME, "已有实例在运行，请使用已打开的窗口。")
        return 0
    window = MainWindow()
    dark_caption(window)
    window.show()
    return app.exec_()


if __name__ == "__main__":
    sys.exit(main())
