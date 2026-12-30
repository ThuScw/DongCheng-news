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

from .. import config, db, llm_config
from ..screening import NewsScreening
from . import theme
from .app import AppContext, open_path
from .pages.dashboard import DashboardPage
from .pages.logs import LogsPage
from .pages.news import NewsPage
from .pages.settings import SettingsPage
from .pages.sources import SourcesPage
from .skyline import Skyline
from .widgets import Divider, StatusPill, parse_dt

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
        self.setMinimumSize(1000, 640)
        available = self.screen().availableGeometry()
        self.resize(min(1280, available.width() - 32), min(840, available.height() - 64))
        self._build_ui()
        self._build_tray()
        self._build_notice()
        self._connect()
        self._set_interval(self.ctx.interval_min())
        try:
            self._set_heartbeat(db.get_state("last_heartbeat"))
        except Exception:
            logger.exception("读取上次响应时间失败")
        self._history_stop = threading.Event()
        self._manual_review = None
        self._history_timer = QTimer(self, singleShot=True)
        self._history_timer.timeout.connect(self._start_history_review)
        self._history_timer.start(0)

    # ---------------- 界面 ----------------

    def _build_ui(self):
        root = QWidget()
        root.setObjectName("Root")
        root.setFocusPolicy(Qt.ClickFocus)
        self.setCentralWidget(root)
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._build_sidebar())

        content = QWidget()
        content.setObjectName("Root")
        body = QHBoxLayout(content)
        body.setContentsMargins(26, 22, 26, 22)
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
        root.setFocus()

    def _build_sidebar(self):
        side = QFrame()
        side.setObjectName("Sidebar")
        side.setFixedWidth(206)
        lay = QVBoxLayout(side)
        lay.setContentsMargins(0, 23, 0, 18)
        lay.setSpacing(0)

        brand = QHBoxLayout()
        brand.setContentsMargins(17, 0, 10, 0)
        brand.setSpacing(9)
        icon = QLabel()
        icon.setFixedSize(38, 44)
        icon.setAlignment(Qt.AlignCenter)
        mark = theme.logo_label_pixmap(41)
        if mark.isNull():
            mark = theme.make_app_icon().pixmap(36, 36)
        icon.setPixmap(mark)
        brand.addWidget(icon)
        names = QVBoxLayout()
        names.setSpacing(0)
        name = QLabel("东城区新闻监测")
        name.setObjectName("BrandName")
        names.addWidget(name)
        brand.addLayout(names)
        lay.addLayout(brand)

        nav = QVBoxLayout()
        nav.setContentsMargins(14, 24, 14, 0)
        nav.setSpacing(5)
        lay.addLayout(nav)
        self._nav_buttons = []
        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        for index, (key, label, _cls) in enumerate(NAV_ITEMS):
            if index == 3:
                nav.addSpacing(8)
                nav.addWidget(Divider())
                nav.addSpacing(8)
            btn = QPushButton("  " + label)
            btn.setAccessibleName(label)
            btn.setShortcut(f"Ctrl+{index + 1}")
            btn.setToolTip(f"{label}  Ctrl+{index + 1}")
            btn.setObjectName("NavButton")
            btn.setCheckable(True)
            btn.setFocusPolicy(Qt.TabFocus)
            btn.setIcon(theme.make_nav_icon(key))
            btn.setIconSize(QSize(20, 20))
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(
                lambda _checked=False, i=index: self._switch_page(i))
            nav.addWidget(btn)
            self._nav_group.addButton(btn, index)
            self._nav_buttons.append(btn)

        lay.addStretch(1)

        self._skyline = Skyline()
        self._skyline.setFixedHeight(141)
        self._skyline.setFixedWidth(side.width() - 1)
        lay.addWidget(self._skyline)

        footer = QVBoxLayout()
        footer.setContentsMargins(20, 12, 16, 0)
        footer.setSpacing(7)
        self._side_pill = StatusPill("监听未启动")
        footer.addWidget(self._side_pill, 0, Qt.AlignLeft)
        self._side_interval = QLabel()
        self._side_interval.setObjectName("SideStatus")
        footer.addWidget(self._side_interval)
        self._side_heartbeat = QLabel()
        self._side_heartbeat.setObjectName("SideStatus")
        footer.addWidget(self._side_heartbeat)
        lay.addLayout(footer)
        return side

    def _build_notice(self):
        """在窗口底部反馈后台操作结果，不抢焦点或阻塞其他页面。"""
        self._notice = QFrame(self)
        self._notice.setObjectName("Notice")
        row = QHBoxLayout(self._notice)
        row.setContentsMargins(15, 6, 8, 6)
        self._message = QLabel()
        self._message.setTextFormat(Qt.PlainText)
        row.addWidget(self._message)
        self._reveal = QPushButton("打开文件夹")
        self._reveal.setCursor(Qt.PointingHandCursor)
        self._reveal.setObjectName("Link")
        self._reveal.clicked.connect(self._open_folder)
        row.addWidget(self._reveal)
        self._notice.hide()
        self._notice_timer = QTimer(self, singleShot=True, interval=7000)
        self._notice_timer.timeout.connect(self._notice.hide)
        self.ctx.message.connect(self._show_notice)

    def _open_folder(self):
        if self._folder:
            open_path(self._folder)
        self._notice.hide()

    def _show_notice(self, text, folder):
        self._folder = folder
        self._message.setText(self._message.fontMetrics().elidedText(text, Qt.ElideMiddle, 560))
        self._message.setToolTip(text)
        self._reveal.setVisible(bool(folder))
        self._notice.adjustSize()
        self._position_notice()
        self._notice.show()
        self._notice.raise_()
        self._notice_timer.start()

    def _position_notice(self):
        self._notice.move(self.width() - self._notice.width() - 30,
                          self.height() - self._notice.height() - 26)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "_notice") and self._notice.isVisible():
            self._position_notice()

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
        self.ctx.interval_changed.connect(self._set_interval)
        overview = self._pages["dashboard"]
        overview.heartbeat_changed.connect(self._set_heartbeat)
        overview.open_news_requested.connect(self._open_news)
        overview.open_article_requested.connect(self._open_news)
        overview.open_news_day_requested.connect(self._open_news_day)
        overview.open_media_requested.connect(self._open_media)

    # ---------------- 导航 ----------------

    def _open_news(self, article_id=None):
        self._switch_page(1, refresh=False)
        if article_id is None:
            self._pages["news"].show_all()
        else:
            self._pages["news"].show_article(article_id)

    def _open_media(self, media, days):
        self._switch_page(1, refresh=False)
        self._pages["news"].show_media(media, days)

    def _open_news_day(self, day):
        self._pages["news"].set_day_filter(day)
        self._switch_page(1)

    def _switch_page(self, index, *, refresh=True):
        if index < 0 or index >= self._stack.count():
            return
        if self.focusWidget() in self._nav_buttons:
            self._nav_buttons[index].setFocus()
        self._skyline.setVisible(index == 0)
        self._stack.setCurrentIndex(index)
        self._nav_buttons[index].setChecked(True)
        page = self._stack.currentWidget()
        handler = getattr(page, "on_activated", None)
        if refresh and handler:
            handler()

    # ---------------- 历史稿件筛查 ----------------

    def _history_settings_changed(self):
        self._history_stop.set()
        if self._manual_review is not None:
            self._finish_manual_review("模型配置已更新，可点击「用模型校验全库」重新开始。")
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
                self._finish_manual_review("请先在设置中配置模型。")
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

    def _set_heartbeat(self, stamp):
        time = parse_dt(stamp)
        self._side_heartbeat.setText(
            f"最近响应  {time:%m-%d %H:%M}" if time else "")
        self._side_heartbeat.setToolTip(
            f"最近有来源正常响应的轮次开始于 {stamp}" if time else "")

    def _set_interval(self, minutes):
        if self.ctx.monitor.is_running():
            minutes = self.ctx.monitor.interval_min
        self._side_interval.setText(f"抓取间隔  {minutes} 分钟")

    def _on_monitor_state(self, running, text):
        stopping = text.startswith("正在停止")
        label = {"运行中": "正在监听", "已停止": "监听已停止"}.get(text, text)
        self._side_pill.set_state(running and not stopping, label)
        self._set_interval(self.ctx.interval_min())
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
