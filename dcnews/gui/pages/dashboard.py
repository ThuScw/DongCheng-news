# -*- coding: utf-8 -*-
"""概览页：运行状态、统计卡、趋势图、最近入库。"""
import logging
from datetime import datetime, timedelta

from PySide6.QtCore import QDate, QRectF, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QDateEdit, QDialog,
                               QDialogButtonBox, QFormLayout, QFrame, QHBoxLayout,
                               QHeaderView, QLabel, QMessageBox,
                               QPushButton, QStackedWidget,
                               QSizePolicy, QTableView, QVBoxLayout, QWidget)

from ... import config, db
from .. import theme
from ..app import export_report
from ..models import NewsTableModel
from ..widgets import (Card, Divider, PageHeader, SectionTitle, StatsStrip,
                       TrendChart, TrendRange, format_count)

logger = logging.getLogger("dcnews.gui")


class _MediaRow(QAbstractButton):
    """显示媒体名和稿件数，横条以本期第一名为参照。"""

    def __init__(self, rank):
        super().__init__()
        self._rank = rank
        self._fraction = 0
        self._count = ""
        self.setMinimumHeight(27)
        self.setMaximumHeight(42)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setCursor(Qt.PointingHandCursor)

    def set_media(self, row, peak, days):
        self._fraction = row["count"] / peak
        self._count = format_count(row["count"])
        self.setText(row["media"])
        self.setToolTip(f"查看{self.text()}近 {days} 天的 {self._count} 条稿件")
        self.setAccessibleName(self.toolTip())
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        width, height = self.width(), self.height()
        active = self.underMouse() or self.hasFocus()
        if active:
            p.setBrush(QColor(theme.PRIMARY_SOFT))
            p.drawRoundedRect(self.rect(), 5, 5)
        font = self.font()
        font.setPixelSize(12)
        font.setBold(True)
        p.setFont(font)
        p.setPen(QColor(theme.PRIMARY if active else theme.MUTED))
        p.drawText(QRectF(0, 0, 24, height), Qt.AlignCenter, str(self._rank))
        p.setPen(QColor(theme.TEXT))
        p.drawText(self.rect().adjusted(0, 0, -4, 0), Qt.AlignRight | Qt.AlignVCenter, self._count)
        right = width - max(36, p.fontMetrics().horizontalAdvance(self._count) + 14)
        font.setBold(False)
        font.setPixelSize(13)
        p.setFont(font)
        bar_start = min(170, max(132, int(width * .54)))
        text = p.fontMetrics().elidedText(self.text(), Qt.ElideRight, bar_start - 34)
        p.setPen(QColor(theme.PRIMARY if active else theme.TEXT))
        p.drawText(QRectF(30, 0, bar_start - 32, height), Qt.AlignVCenter, text)
        track = QRectF(bar_start, height / 2 - 3, max(1, right - bar_start), 6)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#EFF1F4"))
        p.drawRoundedRect(track, 3, 3)
        track.setWidth(max(2, track.width() * self._fraction))
        p.setBrush(QColor("#B69466" if not active else theme.PRIMARY))
        p.drawRoundedRect(track, 3, 3)
        p.end()


class _RecentTable(QTableView):
    """只在首次取数时，按真实表头和行高绘制占位。后续刷新保留稿件可读。"""

    loading = False

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.model().rowCount():
            return
        p = QPainter(self.viewport())
        if not self.loading:
            p.setPen(QColor(theme.MUTED))
            p.drawText(self.viewport().rect(), Qt.AlignCenter, "新抓取的稿件会显示在这里。")
        else:
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.ROW_LINE))
            height = self.verticalHeader().defaultSectionSize()
            for col in range(self.model().columnCount()):
                if self.isColumnHidden(col):
                    continue
                x = self.columnViewportPosition(col) + 14
                width = self.columnWidth(col) - 28
                for y in range(0, min(height * 8, self.viewport().height()), height):
                    p.drawRoundedRect(x, y + height // 2 - 5, int(width * .74), 10, 4, 4)
        p.end()


class DashboardPage(QWidget):
    heartbeat_changed = Signal(str)
    open_media_requested = Signal(str, int)
    open_article_requested = Signal(int)
    open_news_requested = Signal()
    open_news_day_requested = Signal(str)

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.setObjectName("PageBody")
        self.ctx = ctx
        self._next_at = None
        self._starting = False
        self._collecting = False
        self._state_text = "未运行"
        self._backfill_report = None
        self._build()
        self._connect()
        self.refresh_all()
        self._sync_buttons()

    # ---------------- 界面 ----------------

    def _build(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)
        self._header = PageHeader("监测概览")
        self._export_btn = self._action("导出周报", "download")
        self._crawl_btn = self._action("立即抓取", "refresh")
        self._backfill_btn = self._action("补抓并监听", "history")
        self._start_btn = self._action("启动监听", "play", "Primary")
        self._start_btn.setFixedWidth(116)
        self._crawl_btn.setToolTip("只抓取一次，不开启定时监听")
        self._backfill_btn.setToolTip("从指定日期补抓到今天，完成后开始定时监听")
        self._export_btn.setToolTip("只导出发布日期已知、未被排除的稿件")
        lay.addWidget(self._header)
        self._tools = QStackedWidget()
        self._tools.setFixedHeight(38)
        self._tools.addWidget(self._build_status())
        self._tools.addWidget(self._build_export_dates())
        lay.addWidget(self._tools)
        self._analysis = self._build_analysis()
        lay.addWidget(self._analysis)
        lay.addWidget(self._build_recent_card(), 1)

    @staticmethod
    def _date_text():
        now = datetime.now()
        weekday = "一二三四五六日"[now.weekday()]
        return f"{now.year}年{now.month}月{now.day}日   星期{weekday}"

    def _action(self, text, icon, kind="Secondary"):
        btn = QPushButton(text)
        btn.setObjectName(kind)
        theme.set_button_icon(btn, icon)
        return self._header.add_action(btn)

    def _build_status(self):
        status = QWidget()
        row = QHBoxLayout(status)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)
        self._note = QLabel(self._date_text())
        self._note.setObjectName("Muted")
        self._note.setTextFormat(Qt.PlainText)
        self._note.setWordWrap(True)
        self._note.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        row.addWidget(self._note, 1)
        self._backfill_details = QPushButton("查看补抓结果")
        self._backfill_details.setObjectName("Link")
        self._backfill_details.setCursor(Qt.PointingHandCursor)
        self._backfill_details.hide()
        self._backfill_details.clicked.connect(self._show_backfill_report)
        row.addWidget(self._backfill_details)
        self._next = QLabel()
        self._next.setObjectName("Muted")
        row.addWidget(self._next)
        return status

    def _set_note(self, text):
        self._note.setText(text)
        self._note.setToolTip(text)

    def _build_export_dates(self):
        bar = QWidget()
        row = QHBoxLayout(bar)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        row.addWidget(QLabel("发布日期"))
        self._from = QDateEdit()
        self._to = QDateEdit()
        for picker, name in ((self._from, "起始日期"), (self._to, "结束日期")):
            if picker is self._to:
                row.addWidget(QLabel("至"))
            picker.setAccessibleName(name)
            picker.setCalendarPopup(True)
            picker.setDisplayFormat("yyyy-MM-dd")
            picker.setFixedWidth(142)
            row.addWidget(picker)
        self._from.dateChanged.connect(self._to.setMinimumDate)
        row.addStretch()
        cancel = QPushButton("取消")
        cancel.setObjectName("Ghost")
        cancel.setCursor(Qt.PointingHandCursor)
        cancel.clicked.connect(lambda: self._tools.setCurrentIndex(0))
        row.addWidget(cancel)
        self._save = QPushButton("选择保存位置…")
        self._save.setCursor(Qt.PointingHandCursor)
        self._save.clicked.connect(self._save_report)
        row.addWidget(self._save)
        return bar

    def _build_analysis(self):
        card = Card(margins=(22, 12, 22, 12), spacing=10)
        self._stats = StatsStrip([
            ("today", "今日发稿"), ("week", "近 7 天发稿"),
            ("total", "库内稿件"), ("media", "覆盖媒体"),
        ])
        card.body.addWidget(self._stats)
        card.body.addWidget(Divider())
        panel = QHBoxLayout()
        panel.setSpacing(22)
        trend = QVBoxLayout()
        trend.setSpacing(6)
        head = QHBoxLayout()
        head.addWidget(SectionTitle("发稿趋势"))
        head.addStretch()
        self._trend_range = TrendRange()
        head.addWidget(self._trend_range)
        trend.addLayout(head)
        self._chart = TrendChart()
        self._chart.day_clicked.connect(self.open_news_day_requested.emit)
        self._trend_range.currentIndexChanged.connect(self._refresh_trend)
        trend.addWidget(self._chart, 1)
        panel.addLayout(trend, 19)
        ranking = QVBoxLayout()
        ranking.setSpacing(6)
        caption = SectionTitle("媒体发稿量")
        caption.setToolTip("所选时间内发稿量最多的五家媒体")
        caption.setFixedHeight(32)
        ranking.addWidget(caption)
        rows = QVBoxLayout()
        rows.setSpacing(2)
        self._rank_rows = []
        for index in range(5):
            button = _MediaRow(index + 1)
            button.clicked.connect(lambda checked=False, b=button:
                                   self.open_media_requested.emit(b.text(), self._trend_range.currentData()))
            rows.addWidget(button)
            self._rank_rows.append(button)
        self._rank_empty = QLabel("—")
        self._rank_empty.setObjectName("Muted")
        self._rank_empty.setAlignment(Qt.AlignCenter)
        rows.addWidget(self._rank_empty)
        ranking.addLayout(rows, 1)
        panel.addLayout(ranking, 11)
        card.body.addLayout(panel, 1)
        return card

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # 顶部与操作区高度固定，紧凑窗口仅缩短图表，列表仍可独立滚动。
        self._analysis.setFixedHeight(max(278, min(382, round(self.height() * .405))))
        self._table.setColumnHidden(3, self.width() < 820)

    def _build_recent_card(self):
        card = Card(margins=(1, 10, 1, 6), spacing=10)
        head = QHBoxLayout()
        head.setContentsMargins(19, 0, 13, 0)
        head.addWidget(SectionTitle("最新稿件"))
        head.addStretch(1)
        all_btn = QPushButton("查看全部稿件")
        all_btn.setObjectName("Link")
        all_btn.setLayoutDirection(Qt.RightToLeft)
        theme.set_button_icon(all_btn, "arrow")
        all_btn.clicked.connect(self.open_news_requested.emit)
        head.addWidget(all_btn)
        card.body.addLayout(head)

        self._model = NewsTableModel()
        table = self._table = _RecentTable()
        table.setModel(self._model)
        table.setAccessibleName("最新稿件，选择后查看详情")
        table.setCursor(Qt.PointingHandCursor)
        table.setShowGrid(False)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setWordWrap(False)
        table.verticalHeader().hide()
        table.verticalHeader().setDefaultSectionSize(44)
        table.setColumnHidden(4, True)
        table.setMouseTracking(True)
        table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        hh = table.horizontalHeader()
        hh.setHighlightSections(False)
        hh.setSectionResizeMode(QHeaderView.Fixed)
        hh.moveSection(2, 0)
        hh.moveSection(2, 1)
        hh.moveSection(3, 2)
        hh.setSectionResizeMode(2, QHeaderView.Stretch)
        table.setColumnWidth(0, 118)
        table.setColumnWidth(1, 146)
        table.setColumnWidth(3, 108)
        table.setMinimumHeight(95)
        table.clicked.connect(self._open_article)
        table.activated.connect(self._open_article)
        card.body.addWidget(table, 1)
        return card

    def _open_article(self, index):
        if index.isValid() and self.isVisible():
            self.open_article_requested.emit(self._model.row_at(index.row())["id"])

    # ---------------- 信号 ----------------

    def _connect(self):
        m = self.ctx.monitor
        m.state_changed.connect(self._on_state_changed)
        m.cycle_started.connect(self._on_cycle_started)
        m.cycle_finished.connect(self._on_cycle_finished)
        m.cycle_failed.connect(self._on_cycle_failed)
        m.heartbeat.connect(self._on_heartbeat)
        m.backfill_started.connect(self._on_backfill_started)
        m.backfill_done.connect(self._on_backfill_done)
        self.ctx.jobs.busy_changed.connect(lambda _busy: self._sync_buttons())

        self._start_btn.clicked.connect(self._toggle_monitor)
        self._backfill_btn.clicked.connect(self._start_with_backfill)
        self._crawl_btn.clicked.connect(self.crawl_now)
        self._export_btn.clicked.connect(self.export_weekly)

        self._tick = QTimer(self)
        self._tick.setInterval(1000)
        self._tick.timeout.connect(self._update_countdown)
        self._tick.start()

    # ---------------- 数据刷新 ----------------

    def on_activated(self):
        self.refresh_all()

    def refresh_all(self):
        try:
            db.init_db()
            stats = db.dashboard_stats()
            last_success = db.get_state("last_heartbeat")
            if last_success:
                self._on_heartbeat(last_success)
        except Exception:
            logger.exception("读取概览统计失败")
            stats = {"total": 0, "today": 0, "week": 0, "media_count": 0}
        if not self._note.toolTip():
            self._note.setText(self._date_text())
        for key in ("total", "today", "week", "media"):
            field = "media_count" if key == "media" else key
            self._stats.set_value(key, format_count(stats.get(field)))

        self._refresh_trend()
        try:
            rows = db.search_news(limit=8)
        except Exception:
            logger.exception("读取最近新闻失败")
            rows = []
        self._model.set_rows(rows)
        self._update_recent()

    def _update_recent(self):
        self._table.loading = self._collecting
        interactive = bool(self._model.rowCount())
        self._table.viewport().setCursor(Qt.PointingHandCursor if interactive else Qt.ArrowCursor)
        self._table.viewport().update()

    def _set_collecting(self, collecting):
        self._collecting = collecting
        self._update_recent()

    def _refresh_trend(self):
        days = self._trend_range.currentData()
        try:
            raw = {r["day"]: int(r["count"]) for r in db.daily_counts(days)}
        except Exception:
            logger.exception("读取趋势数据失败")
            raw = {}
        today = datetime.now().date()
        data = []
        for i in range(days - 1, -1, -1):
            day = today - timedelta(days=i)
            key = day.strftime("%Y-%m-%d")
            data.append({"label": day.strftime("%m-%d"), "full": key,
                         "count": raw.get(key, 0)})
        self._chart.set_data(data)
        try:
            ranking = db.top_media(days, len(self._rank_rows))
        except Exception:
            logger.exception("读取媒体统计失败")
            ranking = []
        self._rank_empty.setVisible(not ranking)
        for index, button in enumerate(self._rank_rows):
            button.setVisible(index < len(ranking))
            if index < len(ranking):
                button.set_media(ranking[index], ranking[0]["count"], days)

    # ---------------- 监听控制 ----------------

    def _toggle_monitor(self):
        self._tools.setCurrentIndex(0)
        if self.ctx.monitor.is_running():
            self.stop_monitor()
        else:
            self.start_monitor()

    def _start_with_backfill(self):
        self._tools.setCurrentIndex(0)
        today = QDate.currentDate()
        dates = self._choose_dates("补抓历史稿件", today.addDays(-6), today,
                                   start_only=True)
        if dates:
            self.start_monitor(dates[0])

    def start_monitor(self, backfill_from=None) -> bool:
        if self.ctx.monitor.is_running() or self._starting:
            return False
        if self.ctx.jobs.is_busy():
            self._set_note("请等当前任务结束后再启动监听。")
            return False
        from ... import pipeline

        self._starting = True
        self._set_note("正在检查是否需要补抓…")
        self._sync_buttons()
        self.ctx.jobs.submit(
            pipeline.detect_interrupt, self.ctx.interval_min(),
            on_done=lambda result: self._on_interrupt_checked(result, backfill_from),
            on_error=self._on_interrupt_check_failed)
        return True

    def _on_interrupt_checked(self, result, backfill_from):
        self._starting = False
        self._sync_buttons()
        if self.ctx.stop_jobs.is_set():
            return
        interrupted, _, resume_from = result
        if interrupted:
            backfill_from = min(backfill_from, resume_from) if backfill_from else resume_from
        self._do_start(backfill_from)

    def _on_interrupt_check_failed(self, error):
        self._starting = False
        self._sync_buttons()
        logger.error("检查上次监听状态失败：%s", error)
        self._set_note("无法读取上次监听状态，请查看运行日志。")

    def _do_start(self, backfill_from):
        interval = self.ctx.interval_min()
        if not self.ctx.monitor.start(interval, backfill_from):
            return
        self.ctx.remember_monitoring(True)
        self._set_note(
            f"监听已启动，每 {interval} 分钟一轮" if not backfill_from
            else f"监听已启动，正在补抓自 {backfill_from}")
        self._sync_buttons()

    def stop_monitor(self):
        if not self.ctx.monitor.is_running():
            return
        self.ctx.remember_monitoring(False)
        self.ctx.monitor.stop()
        self._next_at = None
        self._next.setText("正在安全停止…")
        self._sync_buttons()

    def crawl_now(self) -> bool:
        if self.ctx.monitor.is_running():
            self._set_note("请先停止监听，再单独抓取一次。")
            return False
        if self.ctx.jobs.is_busy():
            return False
        self._tools.setCurrentIndex(0)
        self._set_collecting(True)
        self._set_note("正在抓取新闻…")
        self.ctx.jobs.submit(self._run_cycle_job, self.ctx.stop_jobs.is_set,
                             on_done=self._on_manual_done,
                             on_error=self._on_manual_error)
        self._sync_buttons()
        return True

    @staticmethod
    def _run_cycle_job(should_stop=None):
        from ... import pipeline
        db.init_db()
        return pipeline.run_cycle(should_stop=should_stop)

    def _on_manual_done(self, result):
        self._set_collecting(False)
        result = result or {}
        new = int(result.get("new", 0))
        dup = int(result.get("dup", 0))
        self._set_note(self._cycle_message(result))
        logger.info("手动抓取完成：新增 %d，重复 %d", new, dup)
        self.refresh_all()
        self._sync_buttons()

    def _on_manual_error(self, error):
        self._set_collecting(False)
        self._set_note("抓取失败，详见运行日志")
        logger.error("手动抓取失败：\n%s", error)
        self._sync_buttons()

    # ---------------- 导出 ----------------

    def export_weekly(self):
        if self._tools.currentIndex() == 1:
            self._from.setFocus()
            return
        if self.ctx.jobs.is_busy():
            return
        today = QDate.currentDate()
        for picker in (self._from, self._to):
            picker.setMaximumDate(today)
        self._from.setDate(today.addDays(-6))
        self._to.setMinimumDate(self._from.date())
        self._to.setDate(today)
        self._tools.setCurrentIndex(1)
        self._from.setFocus()

    def _save_report(self):
        filters = {"date_from": self._from.date().toString(Qt.ISODate),
                   "date_to": self._to.date().toString(Qt.ISODate)}
        if export_report(self.ctx, self, filters):
            self._tools.setCurrentIndex(0)

    def _choose_dates(self, title, start, end, *, start_only=False):
        """补抓只需起始日期，导出日期直接在概览页选取。"""
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        form = QFormLayout(dialog)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        dialog.setMinimumWidth(360)
        form.setContentsMargins(22, 20, 22, 20)
        form.setSpacing(14)
        first = QDateEdit(start, dialog)
        first.setCalendarPopup(True)
        first.setDisplayFormat("yyyy-MM-dd")
        first.setDateRange(end.addDays(1 - config.MAX_BACKFILL_DAYS), end)
        form.addRow("起始日期", first)
        hint = QLabel(f"最多补抓 {config.MAX_BACKFILL_DAYS} 天，截止到今天。之后将自动开始监听。")
        hint.setWordWrap(True)
        hint.setObjectName("Muted")
        form.addRow(hint)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("补抓并监听")
        buttons.button(QDialogButtonBox.Ok).setObjectName("Primary")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec():
            return first.date().toString(Qt.ISODate), end.toString(Qt.ISODate)
        return None

    # ---------------- 监听信号 ----------------

    def _on_state_changed(self, running, text):
        self._state_text = text
        self._sync_buttons()
        if not running:
            self._next_at = None
            self._next.setText("")
            self._set_collecting(False)

    def _on_cycle_started(self):
        self._next_at = None
        self._next.clear()
        self._set_collecting(True)
        self._set_note("正在抓取新闻…")

    def _on_cycle_finished(self, result):
        self._set_collecting(False)
        self.ctx.last_cycle = result or {}
        self._set_note(self._cycle_message(self.ctx.last_cycle))
        self._next_at = datetime.now() + timedelta(
            minutes=self.ctx.monitor.interval_min)
        self.refresh_all()

    def _on_cycle_failed(self, error):
        self._set_collecting(False)
        first = (error or "").strip().splitlines()[-1:]
        self._set_note(
            f"本轮失败，将自动重试：{first[0][:60]}" if first else "本轮失败")
        self._next_at = datetime.now() + timedelta(
            minutes=self.ctx.monitor.interval_min)

    def _on_heartbeat(self, stamp):
        self.heartbeat_changed.emit(stamp)

    @staticmethod
    def _cycle_message(result):
        new = result["new"]
        partial = result["partial"]
        failed = result["failed"]
        if result["cancelled"]:
            return f"本轮已停止，已入库 {new} 条"
        if failed and not (result["complete"] or partial):
            return f"本轮抓取失败，{failed} 个来源均未成功"
        note = f"本轮新增 {new} 条"
        if failed or partial:
            note += f" · {failed} 个来源失败，{partial} 个部分失败"
        deferred = result["body_deferred"]
        errors = result["body_failed"]
        if deferred or errors:
            note += f" · {deferred} 篇正文待查，{errors} 篇未读到"
        return note

    def _on_backfill_started(self, date_from):
        self._set_note(f"正在补抓 {date_from} 至今的新闻…")
        self._set_collecting(True)

    def _on_backfill_done(self, report):
        self._set_collecting(False)
        self._backfill_report = report
        self._backfill_details.setVisible(True)
        status = "已停止补抓" if report["cancelled"] else "补抓完成"
        self._set_note(f"{status}，新增 {report['new']} 条")
        self.refresh_all()

    def _show_backfill_report(self):
        report = self._backfill_report
        if report is None:
            return
        lines = []
        for source in report["sources"].values():
            dates = "无已知候选日期"
            if source["first_date"]:
                dates = f"{source['first_date']} ～ {source['last_date']}"
            status = source["error"] or "请求完成"
            if source["partial"]:
                status = f"部分请求失败 · {status}"
            lines.append(f"{source['media']}｜{source['mode']}｜{dates}｜"
                         f"候选 {source['count']}，新增 {source['new']}｜{status}")
        box = QMessageBox(self)
        box.setWindowTitle("补抓详情")
        box.setText(f"{report['date_from']} 至 {report['date_to']} · 新增 {report['new']} 条")
        box.setInformativeText(
            f"{'补抓已中途停止。' if report['cancelled'] else ''}"
            f"{'起始日期已按回溯上限调整。' if report['clipped'] else ''}"
            f"正文待查 {report['body_deferred']} 条，查阅失败 {report['body_failed']} 条。"
            "展开查看各来源的候选日期和请求结果。")
        box.setDetailedText("\n".join(lines) or "尚未获取来源候选。")
        box.exec()

    # ---------------- 状态同步 ----------------

    def _sync_buttons(self):
        running = self.ctx.monitor.is_running()
        stopping = self._state_text.startswith("正在停止")
        busy = self.ctx.jobs.is_busy()
        theme.set_button_icon(self._start_btn, "stop" if running else "play")
        if running:
            self._start_btn.setText("停止中…" if stopping else "停止监听")
            self._start_btn.setToolTip("停止定时抓取，下次打开程序时不再自动监听")
            self._start_btn.setEnabled(not stopping)
        elif self._starting:
            self._start_btn.setText("检查中…")
            self._start_btn.setEnabled(False)
        else:
            self._start_btn.setText("启动监听")
            self._start_btn.setToolTip("按设置的间隔定时抓取，重启程序后自动恢复")
            self._start_btn.setEnabled(not busy)
        self._backfill_btn.setEnabled(
            not running and not busy and not self._starting)
        self._crawl_btn.setEnabled(
            not running and not busy and not self._starting)
        self._export_btn.setEnabled(not busy and not self._starting)
        self._save.setEnabled(self._export_btn.isEnabled())

    def _update_countdown(self):
        if self._next_at is None or not self.ctx.monitor.is_running():
            return
        remaining = int((self._next_at - datetime.now()).total_seconds())
        if remaining <= 0:
            self._next.setText("等待下一轮…")
            return
        minutes, seconds = divmod(remaining, 60)
        self._next.setText(f"{minutes} 分 {seconds:02d} 秒后抓取")
