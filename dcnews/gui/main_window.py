# -*- coding: utf-8 -*-
"""主窗口：侧边栏、页面栈、系统托盘与退出流程。"""
import logging
import threading
import time
from dataclasses import dataclass

from PySide6.QtCore import QSize, QTimer, Qt
from PySide6.QtWidgets import (QApplication, QButtonGroup, QFrame, QHBoxLayout,
                               QLabel, QMainWindow, QMenu, QMessageBox,
                               QPushButton, QStackedWidget, QSystemTrayIcon,
                               QVBoxLayout, QWidget)

from .. import config, llm_config
from ..screening import NewsScreening
from . import GUI_VERSION, theme
from .app import AppContext
from .pages.dashboard import DashboardPage
from .pages.logs import LogsPage
from .pages.news import NewsPage
from .pages.settings import SettingsPage
from .pages.sources import SourcesPage
from .widgets import StatusPill

logger = logging.getLogger("dcnews.gui")

NAV_ITEMS = [
    ("dashboard", "概览", DashboardPage),
    ("news", "新闻库", NewsPage),
    ("sources", "数据源", SourcesPage),
    ("logs", "运行日志", LogsPage),
    ("settings", "设置", SettingsPage),
]


@dataclass
class _ManualHistoryReview:
    started_at: int
    retry_deferred: bool = True
    reviewed: int = 0
    title_only: int = 0


class MainWindow(QMainWindow):
    def __init__(self, ctx: AppContext):
        super().__init__()
        self.ctx = ctx
        self._quitting = False
        self._shutdown_done = False
        self._tray_hint_shown = False
        self._tray = None
        self.quit_server = None
        self.setWindowTitle("东城区新闻监测")
        self.setMinimumSize(1080, 700)
        self.resize(1280, 840)
        self._build_ui()
        self._build_tray()
        self._connect()
        self._side_interval.setText(
            f"轮询间隔 {self.ctx.interval_min()} 分钟")
        self._history_stop = threading.Event()
        self._manual_review = None
        self._history_timer = QTimer(self, singleShot=True)
        self._history_timer.timeout.connect(self._start_history_review)
        self._history_timer.start(0)

    # ---------------- 界面 ----------------

    def _build_ui(self):
        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._build_sidebar())

        content = QWidget()
        content.setObjectName("Root")
        body = QHBoxLayout(content)
        body.setContentsMargins(28, 22, 28, 22)
        body.setSpacing(0)
        self._stack = QStackedWidget()
        body.addWidget(self._stack)
        outer.addWidget(content, 1)

        self._pages = {}
        for key, _label, page_cls in NAV_ITEMS:
            page = page_cls(self.ctx)
            self._pages[key] = page
            self._stack.addWidget(page)
        self._nav_buttons[0].setChecked(True)
        self._switch_page(0)

    def _build_sidebar(self):
        side = QFrame()
        side.setObjectName("Sidebar")
        side.setFixedWidth(220)
        lay = QVBoxLayout(side)
        lay.setContentsMargins(16, 20, 16, 16)
        lay.setSpacing(6)

        brand = QHBoxLayout()
        brand.setSpacing(10)
        icon = QLabel()
        icon.setFixedSize(42, 42)
        icon.setAlignment(Qt.AlignCenter)
        mark = theme.logo_label_pixmap(36)
        if mark.isNull():
            mark = theme.make_app_icon().pixmap(36, 36)
        icon.setPixmap(mark)
        brand.addWidget(icon)
        names = QVBoxLayout()
        names.setSpacing(1)
        name = QLabel("东城区新闻监测")
        name.setObjectName("BrandName")
        names.addWidget(name)
        sub = QLabel("本地桌面版")
        sub.setObjectName("BrandSub")
        names.addWidget(sub)
        brand.addLayout(names)
        lay.addLayout(brand)

        lay.addSpacing(14)
        gold_rule = QFrame()
        gold_rule.setObjectName("MastheadGold")
        gold_rule.setFixedHeight(1)
        lay.addWidget(gold_rule)
        lay.addSpacing(3)
        hair_rule = QFrame()
        hair_rule.setObjectName("MastheadLine")
        hair_rule.setFixedHeight(1)
        lay.addWidget(hair_rule)
        lay.addSpacing(14)

        self._nav_buttons = []
        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        for index, (key, label, _cls) in enumerate(NAV_ITEMS):
            btn = QPushButton(label)
            btn.setObjectName("NavButton")
            btn.setCheckable(True)
            btn.setIcon(theme.make_nav_icon(key))
            btn.setIconSize(QSize(18, 18))
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(
                lambda _checked=False, i=index: self._switch_page(i))
            lay.addWidget(btn)
            self._nav_group.addButton(btn, index)
            self._nav_buttons.append(btn)

        lay.addStretch(1)

        box = QFrame()
        box.setObjectName("CardFlat")
        box_lay = QVBoxLayout(box)
        box_lay.setContentsMargins(12, 10, 12, 10)
        box_lay.setSpacing(6)
        self._side_pill = StatusPill("未运行")
        box_lay.addWidget(self._side_pill, 0, Qt.AlignLeft)
        self._side_interval = QLabel("")
        self._side_interval.setObjectName("Muted")
        box_lay.addWidget(self._side_interval)
        self._side_heartbeat = QLabel("尚未开始监听")
        self._side_heartbeat.setObjectName("Faint")
        self._side_heartbeat.setWordWrap(True)
        box_lay.addWidget(self._side_heartbeat)
        lay.addWidget(box)

        footer = QLabel(f"版本 {GUI_VERSION}")
        footer.setObjectName("Faint")
        footer.setAlignment(Qt.AlignCenter)
        lay.addWidget(footer)
        return side

    def _build_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            logger.info("系统托盘不可用，关闭窗口将退出程序。")
            return
        tray = QSystemTrayIcon(theme.make_app_icon(), self)
        menu = QMenu(self)
        menu.addAction("显示主窗口", self.show_from_tray)
        self._act_crawl = menu.addAction("立即抓取", self._tray_crawl)
        self._act_toggle = menu.addAction("启动监听", self._tray_toggle)
        menu.addSeparator()
        menu.addAction("退出", self.quit_app)
        tray.setContextMenu(menu)
        tray.setToolTip("东城区新闻监测 · 未运行")
        tray.activated.connect(self._on_tray_activated)
        tray.show()
        self._tray = tray
        self._tray_menu = menu

    def _connect(self):
        self.ctx.monitor.state_changed.connect(self._on_monitor_state)
        self.ctx.monitor.finished.connect(self._finish_quit)
        self.ctx.jobs.busy_changed.connect(self._finish_quit)
        self.ctx.history_jobs.busy_changed.connect(self._finish_quit)
        self._pages["settings"].screening_saved.connect(self._history_settings_changed)
        self._pages["news"].llm_review_requested.connect(self._request_manual_review)
        self.ctx.monitor.heartbeat.connect(
            lambda stamp: self._side_heartbeat.setText(f"最近成功响应 {stamp}"))
        self.ctx.interval_changed.connect(
            lambda minutes: self._side_interval.setText(
                f"轮询间隔 {minutes} 分钟"))
        self._pages["dashboard"].open_news_requested.connect(
            lambda: self._switch_page(1))
        self._pages["dashboard"].open_news_day_requested.connect(self._open_news_day)

    # ---------------- 导航 ----------------

    def _open_news_day(self, day):
        self._pages["news"].set_day_filter(day)
        self._switch_page(1)

    def _switch_page(self, index):
        if index < 0 or index >= self._stack.count():
            return
        self._stack.setCurrentIndex(index)
        self._nav_buttons[index].setChecked(True)
        page = self._stack.currentWidget()
        handler = getattr(page, "on_activated", None)
        if handler:
            handler()

    # ---------------- 历史稿件筛查 ----------------

    def _history_settings_changed(self):
        self._history_stop.set()
        if self._manual_review is not None:
            self._finish_manual_review("模型配置已更新，可点击「LLM校验」重新开始。")
        self._history_timer.start(0)

    def _request_manual_review(self):
        if self._manual_review is not None:
            return
        self._manual_review = _ManualHistoryReview(int(time.time()))
        self._pages["news"].set_review_status("正在校验新闻库中的未校验稿件…", running=True)
        self._history_timer.start(0)

    def _finish_manual_review(self, text):
        self._manual_review = None
        self._pages["news"].set_review_status(text)

    def _start_history_review(self):
        if self._quitting:
            return
        if self.ctx.history_jobs.is_busy():
            self._history_timer.start(1_000)
            return
        manual = self._manual_review
        try:
            settings = llm_config.load_settings()
            if not settings.enabled and manual is None:
                self._history_timer.start(60_000)
                return
            settings.endpoint()
        except (OSError, ValueError):
            if manual is not None:
                self._finish_manual_review("请在「设置 → 新闻筛查 → 配置模型」中保存有效的模型配置。")
            self._history_timer.start(60_000)
            return
        self._history_stop = threading.Event()
        gate = NewsScreening(settings, self._history_stop.is_set)
        queued = self.ctx.history_jobs.submit(
            gate.review_history,
            retry_deferred=bool(manual and manual.retry_deferred),
            due_by=manual.started_at if manual else None,
            on_done=self._history_review_done, on_error=self._history_review_error)
        if not queued:
            self._history_timer.start(1_000)
        elif manual is not None:
            manual.retry_deferred = False

    def _history_review_done(self, result):
        if self._quitting:
            return
        if result.reviewed:
            current = self._stack.currentWidget()
            if current is self._pages["news"]:
                current.refresh_history()
            elif current is self._pages["dashboard"]:
                current.refresh_all()
        manual = self._manual_review
        if manual is not None:
            if manual.retry_deferred:
                self._history_timer.start(0)
                return
            manual.reviewed += result.reviewed
            manual.title_only += result.title_only
            summary = f"已校验 {manual.reviewed} 条"
            if manual.title_only:
                summary += f"（其中仅标题 {manual.title_only} 条）"
            if result.error:
                self._finish_manual_review(
                    f"{summary}，剩余 {result.remaining} 条未校验 · {result.error}")
            elif result.has_more:
                self._pages["news"].set_review_status(
                    f"正在校验，{summary}…", running=True)
            elif result.remaining:
                self._finish_manual_review(
                    f"{summary}，仍有 {result.remaining} 条待校验。")
            elif manual.reviewed:
                self._finish_manual_review(f"校验完成 · {summary}。")
            else:
                self._finish_manual_review("新闻库没有待校验的稿件。")
        delay = 0 if result.has_more or self._history_stop.is_set() else 60_000
        self._history_timer.start(delay)

    def _history_review_error(self, error):
        logger.error("历史稿件筛查任务失败：\n%s", error)
        if not self._quitting:
            manual = self._manual_review
            if manual is not None and not manual.retry_deferred:
                self._finish_manual_review("校验任务失败，详情见运行日志。")
            self._history_timer.start(
                0 if self._history_stop.is_set() or self._manual_review else 60_000)

    # ---------------- 监听状态 ----------------

    def _on_monitor_state(self, running, text):
        stopping = text.startswith("正在停止")
        self._side_pill.set_state(running and not stopping, text)
        self._side_interval.setText(
            f"轮询间隔 {self.ctx.monitor.interval_min if running else self.ctx.interval_min()} 分钟")
        if self._tray is not None:
            self._act_toggle.setText("停止监听" if running else "启动监听")
            state = text if running else "未运行"
            self._tray.setToolTip(f"东城区新闻监测 · {state}")

    # ---------------- 托盘 ----------------

    def _on_tray_activated(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.show_from_tray()

    def show_from_tray(self):
        if self.isMinimized():
            self.showNormal()
        else:
            self.show()
        self.raise_()
        self.activateWindow()

    def _tray_crawl(self):
        if self.ctx.monitor.is_running():
            if self._tray is not None:
                self._tray.showMessage(
                    "监听进行中", "本轮结束时会自动抓取入库。",
                    QSystemTrayIcon.Information, 3000)
            return
        if not self._pages["dashboard"].crawl_now():
            if self._tray is not None:
                self._tray.showMessage(
                    "任务进行中", "监听或后台任务正在进行，请稍后再试。",
                    QSystemTrayIcon.Information, 3000)

    def _tray_toggle(self):
        dashboard = self._pages["dashboard"]
        if self.ctx.monitor.is_running():
            dashboard.stop_monitor()
        else:
            dashboard.start_monitor()

    # ---------------- 退出 ----------------

    def closeEvent(self, event):
        if self._quitting:
            if (self.ctx.monitor.is_active() or self.ctx.jobs.is_busy()
                    or self.ctx.history_jobs.is_busy()):
                event.ignore()
            else:
                event.accept()
            return
        if self._tray is None:
            answer = QMessageBox.question(
                self, "退出程序",
                "当前没有可用的系统托盘，关闭窗口将退出程序并停止监听。\n"
                "确定退出吗？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer == QMessageBox.Yes:
                self.quit_app()
            event.ignore()
            return
        event.ignore()
        self.hide()
        if not self._tray_hint_shown:
            self._tray_hint_shown = True
            self._tray.showMessage(
                "仍在后台运行", "程序已最小化到托盘，监听会继续进行。",
                QSystemTrayIcon.Information, 3500)

    def quit_app(self):
        if self._quitting:
            return
        self._quitting = True
        self.ctx.stop_jobs.set()
        self._history_stop.set()
        self._history_timer.stop()
        self.setEnabled(False)
        if self.ctx.monitor.is_running():
            self.ctx.monitor.stop()
        self._finish_quit()

    def _finish_quit(self, _busy=None):
        if (self._quitting and not self.ctx.monitor.is_active()
                and not self.ctx.jobs.is_busy() and not self.ctx.history_jobs.is_busy()):
            QApplication.quit()

    def resume_monitoring(self):
        if self.ctx.monitor_enabled():
            self._pages["dashboard"].start_monitor()

    def shutdown(self):
        if self._shutdown_done:
            return
        self._shutdown_done = True
        self._quitting = True
        self.ctx.stop_jobs.set()
        self._history_stop.set()
        self._history_timer.stop()
        if self.ctx.monitor.is_running():
            self._side_pill.set_state(False, "正在安全停止…")
            self.ctx.monitor.stop()
        if self.ctx.monitor.is_active():
            self.ctx.monitor.wait(-1)
        self.ctx.jobs.wait(-1)
        self.ctx.history_jobs.wait(-1)
        if self._tray is not None:
            self._tray.hide()
        logger.info("界面退出，数据目录：%s", config.HOME)
