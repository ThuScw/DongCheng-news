# -*- coding: utf-8 -*-
"""应用上下文：设置、后台任务、日志与路径工具。"""
import logging
import logging.handlers
import os
import subprocess
import sys
import threading
import traceback

from PySide6.QtCore import QObject, QSettings, Signal
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from .. import config
from . import workers

logger = logging.getLogger("dcnews.gui")


class AppContext(QObject):
    """跨页面共享的运行时状态。"""

    interval_changed = Signal(int)
    message = Signal(str, str)  # 短消息、可打开的文件夹（如有）

    def __init__(self, parent=None):
        super().__init__(parent)
        self.settings = QSettings("DongChengNews", "DongChengNews-GUI")
        self.monitor = workers.MonitorController(self)
        self.jobs = workers.JobRunner(self, max_threads=2)
        self.history_jobs = workers.JobRunner(self, max_threads=1)
        self.log_bridge = workers.QtLogBridge()
        self.health_results = []
        self.health_summary = {}
        self.last_cycle = {}
        self.stop_jobs = threading.Event()

    def interval_min(self) -> int:
        try:
            value = int(self.settings.value(
                "monitor/interval", config.DEFAULT_INTERVAL_MIN))
        except (TypeError, ValueError):
            value = config.DEFAULT_INTERVAL_MIN
        return max(5, min(120, value))

    def set_interval_min(self, minutes: int) -> None:
        value = max(5, min(120, int(minutes)))
        self.settings.setValue("monitor/interval", value)
        self.interval_changed.emit(value)

    def monitor_enabled(self) -> bool:
        return self.settings.value("monitor/enabled", False, type=bool)

    def remember_monitoring(self, enabled: bool) -> None:
        self.settings.setValue("monitor/enabled", enabled)
        self.settings.sync()


def setup_logging(bridge: workers.QtLogBridge) -> None:
    """文件 + GUI 双通道日志；重复调用不会叠加处理器。"""
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    for handler in list(root.handlers):
        root.removeHandler(handler)
    fmt = logging.Formatter(
        "%(asctime)s %(levelname)s [%(name)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S")
    file_handler = logging.handlers.TimedRotatingFileHandler(
        config.LOG_PATH, when="midnight", backupCount=30, encoding="utf-8")
    file_handler.setFormatter(fmt)
    root.addHandler(file_handler)
    qt_handler = workers.QtLogHandler(bridge)
    root.addHandler(qt_handler)


def install_excepthook() -> None:
    """未捕获异常写日志并弹窗，避免窗口静默消失。"""

    def handler(exc_type, exc, tb):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc, tb)
            return
        detail = "".join(traceback.format_exception(exc_type, exc, tb))
        logging.getLogger("dcnews").error("未捕获异常：\n%s", detail)
        if QApplication.instance() is not None and QApplication.activeModalWidget() is None:
            QMessageBox.critical(None, "程序错误", f"发生未处理的错误：\n{exc}")

    sys.excepthook = handler


def open_path(path: str) -> bool:
    """用系统文件管理器打开目录或文件。"""
    target = os.path.abspath(path)
    if not os.path.exists(target):
        if not os.path.splitext(target)[1]:
            try:
                os.makedirs(target, exist_ok=True)
            except OSError:
                return False
        else:
            return False
    try:
        if sys.platform.startswith("win"):
            os.startfile(target)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", target])
        else:
            subprocess.Popen(["xdg-open", target])
        return True
    except OSError:
        logger.exception("打开路径失败：%s", target)
        return False


def export_report(ctx, parent, filters):
    from .. import exporter

    if ctx.jobs.is_busy():
        ctx.message.emit("请等当前任务结束后再导出。", "")
        return False
    suggested = exporter.default_report_path(
        filters.get("date_from"), filters.get("date_to"))
    path, _ = QFileDialog.getSaveFileName(
        parent, "保存发稿统计", suggested, "Excel 工作簿 (*.xlsx)")
    if not path:
        return False
    if not path.lower().endswith(".xlsx"):
        path += ".xlsx"

    def done(result):
        if ctx.stop_jobs.is_set():
            return
        if not result:
            ctx.message.emit("没有可导出的稿件，请检查发布日期和周报范围。", "")
            return
        ctx.message.emit(f"已保存 {os.path.basename(result)}", os.path.dirname(result))

    def failed(error):
        logger.error("导出失败：\n%s", error)
        if not ctx.stop_jobs.is_set():
            ctx.message.emit("导出失败，请检查文件是否被占用或查看运行日志。", "")

    queued = ctx.jobs.submit(exporter.export_range, **filters, out_path=path,
                             on_done=done, on_error=failed)
    ctx.message.emit("正在导出…" if queued else "请等当前任务结束后再导出。", "")
    return queued
