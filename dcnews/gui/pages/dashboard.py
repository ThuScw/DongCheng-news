# -*- coding: utf-8 -*-
"""概览页：运行状态、统计卡、趋势图、最近入库。"""
import logging
from datetime import datetime, timedelta

from PySide6.QtCore import QDate, QTimer, Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDateEdit, QDialog,
                               QDialogButtonBox, QFormLayout, QFrame, QHBoxLayout,
                               QHeaderView, QLabel, QMessageBox,
                               QProgressBar, QPushButton, QScrollArea,
                               QSizePolicy, QTableView, QVBoxLayout, QWidget)

from ... import config, db
from ..app import export_report
from ..models import NewsTableModel, PillDelegate
from ..widgets import (Card, PageHeader, SectionTitle, StatsStrip, StatusPill,
                       TrendChart, format_count)

logger = logging.getLogger("dcnews.gui")


class DashboardPage(QWidget):
    open_news_requested = Signal()
    open_news_day_requested = Signal(str)

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.setObjectName("PageBody")
        self.ctx = ctx
        self._next_at = None
        self._pending_start = None
        self._starting = False
        self._state_text = "未运行"
        self._backfill_report = None
        self._build()
        self._connect()
        self.refresh_all()
        self._sync_buttons()

    # ---------------- 界面 ----------------

    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        scroll = QScrollArea()
        scroll.setObjectName("PageScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(scroll)

        body = QWidget()
        body.setObjectName("PageBody")
        scroll.setWidget(body)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 0, 6, 12)
        lay.setSpacing(16)

        self._header = PageHeader(
            "概览", "东城区新闻发稿监测 · 最近动态",
            eyebrow=self._eyebrow_text())
        self._start_btn = self._header.add_action(
            self._button("启动监听", "Primary"))
        self._backfill_btn = self._header.add_action(
            self._button("补爬并启动", "Secondary"))
        self._crawl_btn = self._header.add_action(
            self._button("立即抓取", "Secondary"))
        self._export_btn = self._header.add_action(
            self._button("导出周报", "Secondary"))
        lay.addWidget(self._header)

        lay.addWidget(self._build_status_card())
        lay.addWidget(self._build_stats_strip())
        lay.addWidget(self._build_trend_card())
        lay.addWidget(self._build_recent_card())

    @staticmethod
    def _eyebrow_text():
        now = datetime.now()
        weekday = "一二三四五六日"[now.weekday()]
        return (f"北京市东城区 · {now.year}年{now.month}月{now.day}日"
                f" 星期{weekday}")

    def _button(self, text, kind):
        btn = QPushButton(text)
        btn.setObjectName(kind)
        return btn

    def _build_status_card(self):
        card = Card(margins=(18, 12, 18, 12))
        row = QHBoxLayout()
        row.setSpacing(16)
        self._pill = StatusPill("未运行")
        row.addWidget(self._pill)
        self._heartbeat = QLabel("尚未开始监听")
        self._heartbeat.setObjectName("Muted")
        row.addWidget(self._heartbeat)
        self._next = QLabel("")
        self._next.setObjectName("Muted")
        row.addWidget(self._next)
        row.addStretch(1)
        self._note = QLabel("关闭窗口将最小化到托盘")
        self._note.setObjectName("Faint")
        self._note.setWordWrap(True)
        row.addWidget(self._note)
        self._backfill_details = self._button("补爬详情", "Mini")
        self._backfill_details.setVisible(False)
        self._backfill_details.clicked.connect(self._show_backfill_report)
        row.addWidget(self._backfill_details)
        self._progress = QProgressBar()
        self._progress.setRange(0, 0)
        self._progress.setMaximumWidth(110)
        self._progress.setVisible(False)
        row.addWidget(self._progress)
        card.body.addLayout(row)
        return card

    def _build_stats_strip(self):
        self._stats = StatsStrip([
            ("total", "库内总量", None),
            ("today", "今日发稿", "red"),
            ("week", "近 7 天发稿", None),
            ("media", "覆盖媒体", None),
        ])
        return self._stats

    def _build_trend_card(self):
        card = Card()
        head = QHBoxLayout()
        head.addWidget(SectionTitle("发稿量"))
        head.addStretch(1)
        hint = QLabel("按发布日期统计 · 点击柱子查看当天新闻")
        hint.setObjectName("Faint")
        hint.setWordWrap(True)
        head.addWidget(hint)
        self._trend_range = QComboBox()
        self._trend_range.setAccessibleName("发稿量统计范围")
        self._trend_range.addItem("近 7 天", 7)
        self._trend_range.addItem("近 30 天", 30)
        head.addWidget(self._trend_range)
        card.body.addLayout(head)
        self._chart = TrendChart()
        self._chart.day_clicked.connect(self.open_news_day_requested.emit)
        self._trend_range.currentIndexChanged.connect(self._refresh_trend)
        card.body.addWidget(self._chart)
        return card

    def _build_recent_card(self):
        card = Card(margins=(0, 14, 0, 0), spacing=10)
        head = QHBoxLayout()
        head.setContentsMargins(18, 0, 18, 0)
        head.addWidget(SectionTitle("最近入库"))
        head.addStretch(1)
        all_btn = QPushButton("查看全部")
        all_btn.setObjectName("Link")
        all_btn.setCursor(Qt.PointingHandCursor)
        all_btn.clicked.connect(self.open_news_requested.emit)
        head.addWidget(all_btn)
        card.body.addLayout(head)

        self._model = NewsTableModel()
        self._table = QTableView()
        self._table.setModel(self._model)
        self._table.setColumnHidden(5, True)
        self._table.setShowGrid(False)
        self._table.setFocusPolicy(Qt.NoFocus)
        self._table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SingleSelection)
        self._table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._table.setWordWrap(False)
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(40)
        self._table.setItemDelegateForColumn(3, PillDelegate())
        hh = self._table.horizontalHeader()
        hh.setHighlightSections(False)
        hh.setSectionResizeMode(0, QHeaderView.Fixed)
        hh.setSectionResizeMode(1, QHeaderView.Fixed)
        hh.setSectionResizeMode(2, QHeaderView.Stretch)
        hh.setSectionResizeMode(3, QHeaderView.Fixed)
        hh.setSectionResizeMode(4, QHeaderView.Fixed)
        self._table.setColumnWidth(0, 110)
        self._table.setColumnWidth(1, 130)
        self._table.setColumnWidth(3, 96)
        self._table.setColumnWidth(4, 96)
        self._table.setMinimumHeight(4 * 40 + 40)
        self._table.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        card.body.addWidget(self._table, 1)
        return card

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
        today = datetime.now().strftime("%m-%d")
        self._header.eyebrow.setText(self._eyebrow_text())
        self._stats.set_value(
            "total", format_count(stats.get("total", 0)), "全部入库新闻")
        self._stats.set_value(
            "today", format_count(stats.get("today", 0)), f"今日 {today}")
        self._stats.set_value(
            "week", format_count(stats.get("week", 0)), "含今日")
        self._stats.set_value(
            "media", format_count(stats.get("media_count", 0)), "有产出的媒体")

        self._refresh_trend()
        try:
            rows = db.search_news(limit=8)
        except Exception:
            logger.exception("读取最近新闻失败")
            rows = []
        self._model.set_rows(rows)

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

    # ---------------- 监听控制 ----------------

    def _toggle_monitor(self):
        if self.ctx.monitor.is_running():
            self.stop_monitor()
        else:
            self.start_monitor()

    def _start_with_backfill(self):
        today = QDate.currentDate()
        dates = self._choose_dates("补爬并启动", today.addDays(-6), today,
                                   start_only=True)
        if dates:
            self.start_monitor(dates[0])

    def start_monitor(self, backfill_from=None) -> bool:
        if self.ctx.monitor.is_running() or self._starting:
            return False
        if self.ctx.jobs.is_busy():
            QMessageBox.information(self, "请稍候", "已有后台任务正在进行。")
            return False
        self._pending_start = backfill_from
        self._starting = True
        self._sync_buttons()
        self.ctx.jobs.submit(self._probe_cli_daemon, self.ctx.interval_min(),
                             on_done=self._on_daemon_probed,
                             on_error=self._on_daemon_probe_failed)
        return True

    @staticmethod
    def _probe_cli_daemon(interval):
        from ... import daemon, pipeline
        pid = daemon.read_pid()
        alive = bool(pid and daemon.pid_alive(pid))
        restart = None if alive else pipeline.detect_interrupt(interval)
        return {"pid": pid, "alive": alive, "restart": restart}

    def _on_daemon_probed(self, result):
        backfill_from = self._pending_start
        self._pending_start = None
        self._starting = False
        self._sync_buttons()
        if self.ctx.stop_jobs.is_set():
            return
        if result.get("alive"):
            pid = result.get("pid")
            QMessageBox.warning(
                self, "检测到命令行监听",
                f"命令行监听正在运行（PID {pid}）。请先在命令行运行 dcnew stop。")
            return
        restart = result.get("restart")
        if restart and restart[0]:
            backfill_from = min(backfill_from, restart[2]) if backfill_from else restart[2]
        self._do_start(backfill_from)

    def _on_daemon_probe_failed(self, error):
        self._pending_start = None
        self._starting = False
        self._sync_buttons()
        logger.error("检查守护进程失败：%s", error)
        self._note.setText("无法读取上次监听状态，请查看运行日志。")

    def _do_start(self, backfill_from):
        interval = self.ctx.interval_min()
        if not self.ctx.monitor.start(interval, backfill_from):
            return
        self.ctx.remember_monitoring(True)
        self._note.setText(
            f"监听已启动，每 {interval} 分钟一轮" if not backfill_from
            else f"监听已启动，正在补爬自 {backfill_from}")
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
            QMessageBox.information(
                self, "监听进行中",
                "监听正在运行，本轮结束时会自动抓取入库。\n"
                "如需立即抓取，请先停止监听。")
            return False
        if self.ctx.jobs.is_busy():
            return False
        self._note.setText("正在抓取全部数据源…")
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
        result = result or {}
        new = int(result.get("new", 0))
        dup = int(result.get("dup", 0))
        self._note.setText(self._cycle_message(result))
        logger.info("手动抓取完成：新增 %d，重复 %d", new, dup)
        self.refresh_all()
        self._sync_buttons()

    def _on_manual_error(self, error):
        self._note.setText("抓取失败，详见运行日志")
        logger.error("手动抓取失败：\n%s", error)
        self._sync_buttons()

    # ---------------- 导出 ----------------

    def export_weekly(self):
        if self.ctx.jobs.is_busy():
            return
        today = QDate.currentDate()
        dates = self._choose_dates("导出周报", today.addDays(-6), today)
        if dates:
            export_report(self.ctx, self, {"date_from": dates[0], "date_to": dates[1]})

    def _choose_dates(self, title, start, end, *, start_only=False):
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        form = QFormLayout(dialog)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        dialog.setMinimumWidth(330)
        first = QDateEdit(start, dialog)
        last = None if start_only else QDateEdit(end, dialog)
        pickers = (first,) if last is None else (first, last)
        for picker in pickers:
            picker.setCalendarPopup(True)
            picker.setDisplayFormat("yyyy-MM-dd")
            picker.setMinimumWidth(136)
            picker.setMaximumDate(end)
        form.addRow("起始日期", first)
        if last is None:
            first.setMinimumDate(end.addDays(1 - config.MAX_BACKFILL_DAYS))
        else:
            form.addRow("结束日期", last)
            last.setMinimumDate(first.date())
            first.dateChanged.connect(last.setMinimumDate)
            note = QLabel("仅导出发布日期已知且纳入周报的稿件。")
            note.setWordWrap(True)
            form.addRow(note)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("确定")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec():
            last_date = last.date() if last is not None else end
            return first.date().toString(Qt.ISODate), last_date.toString(Qt.ISODate)
        return None

    # ---------------- 监听信号 ----------------

    def _on_state_changed(self, running, text):
        self._state_text = text
        stopping = text.startswith("正在停止")
        self._pill.set_state(running and not stopping, text)
        self._sync_buttons()
        if not running:
            self._next_at = None
            self._next.setText("")
            self._progress.setVisible(False)

    def _on_cycle_started(self):
        self._next_at = None
        self._next.clear()
        self._progress.setVisible(True)
        self._note.setText("正在抓取本轮新闻…")

    def _on_cycle_finished(self, result):
        self._progress.setVisible(False)
        self.ctx.last_cycle = result or {}
        self._note.setText(self._cycle_message(self.ctx.last_cycle))
        self._next_at = datetime.now() + timedelta(
            minutes=self.ctx.monitor.interval_min)
        self.refresh_all()

    def _on_cycle_failed(self, error):
        self._progress.setVisible(False)
        first = (error or "").strip().splitlines()[-1:]
        self._note.setText(
            f"本轮失败，将自动重试：{first[0][:60]}" if first else "本轮失败")
        self._next_at = datetime.now() + timedelta(
            minutes=self.ctx.monitor.interval_min)

    def _on_heartbeat(self, stamp):
        self._heartbeat.setText(f"最近有来源正常响应 {stamp}")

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
            note += f" · 来源失败 {failed}，部分失败 {partial}"
        deferred = result["body_deferred"]
        errors = result["body_failed"]
        if deferred or errors:
            note += f" · 正文待查 {deferred}，查阅失败 {errors}"
        return note

    def _on_backfill_started(self, date_from):
        self._note.setText(f"正在补爬自 {date_from} 的新闻…")
        self._progress.setVisible(True)

    def _on_backfill_done(self, report):
        self._progress.setVisible(False)
        self._backfill_report = report
        self._backfill_details.setVisible(True)
        self._note.setText(f"补爬结束，新增 {report['new']} 条，见补爬详情")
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
        box.setWindowTitle("补爬详情")
        box.setText(f"{report['date_from']} 至 {report['date_to']} · 新增 {report['new']} 条")
        box.setInformativeText(
            f"{'补爬已中途停止。' if report['cancelled'] else ''}"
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
        if running:
            self._start_btn.setText("停止监听")
            self._start_btn.setEnabled(not stopping)
        elif self._starting:
            self._start_btn.setText("检查环境…")
            self._start_btn.setEnabled(False)
        else:
            self._start_btn.setText("启动监听")
            self._start_btn.setEnabled(True)
        self._backfill_btn.setEnabled(
            not running and not busy and not self._starting)
        self._crawl_btn.setEnabled(
            not running and not busy and not self._starting)
        self._export_btn.setEnabled(not busy and not self._starting)

    def _update_countdown(self):
        if self._next_at is None or not self.ctx.monitor.is_running():
            return
        remaining = int((self._next_at - datetime.now()).total_seconds())
        if remaining <= 0:
            self._next.setText("等待下一轮…")
            return
        minutes, seconds = divmod(remaining, 60)
        self._next.setText(f"下一轮：{minutes} 分 {seconds:02d} 秒后")
