# -*- coding: utf-8 -*-
"""桌面版入口：python -m dcnews.gui"""
import sys

from PySide6.QtCore import QLockFile, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from .. import config
from . import GUI_VERSION, theme
from .app import AppContext, install_excepthook, setup_logging
from .ipc import listen_for_quit, lock_path, request_quit


def main() -> int:
    app = QApplication(sys.argv)
    if "--quit" in sys.argv:
        # 供安装程序覆盖安装前调用：请正在运行的实例安全退出
        return 0 if request_quit() else 2
    app.setApplicationName("DongChengNews")
    app.setApplicationDisplayName("东城区新闻监测")
    app.setOrganizationName("DongChengNews")
    app.setApplicationVersion(GUI_VERSION)
    app.setWindowIcon(theme.make_app_icon())
    theme.apply_theme(app)

    lock = QLockFile(lock_path(config.DATA_DIR))
    lock.setStaleLockTime(30000)
    if not lock.tryLock(100):
        QMessageBox.warning(
            None, "已在运行",
            "东城区新闻监测已在运行中，请在任务栏或系统托盘中找到它。")
        return 1

    ctx = AppContext()
    setup_logging(ctx.log_bridge)
    install_excepthook()

    from .main_window import MainWindow
    window = MainWindow(ctx)
    window.quit_server = listen_for_quit(window.quit_app, window)
    app.aboutToQuit.connect(window.shutdown)
    window.show()
    QTimer.singleShot(0, window.resume_monitoring)
    code = app.exec()
    lock.unlock()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
