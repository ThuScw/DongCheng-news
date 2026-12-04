# -*- coding: utf-8 -*-
"""数据源页：源目录与健康体检结果。"""
import logging

from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QHBoxLayout,
                               QHeaderView, QLabel, QMessageBox, QProgressBar,
                               QPushButton, QTableView, QVBoxLayout, QWidget)

from ..models import SourceTableModel, PillDelegate
from ..widgets import Card, PageHeader, StatsStrip

logger = logging.getLogger("dcnews.gui")


class SourcesPage(QWidget):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.setObjectName("PageBody")
        self.ctx = ctx
        self._catalog = []
        self._running = False
        self._build()
        self._connect()
        self.reload()

    # ---------------- 界面 ----------------

    def _build(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)

        header = PageHeader("数据源", "监测源清单与健康体检（只探测，不写库）")
        self._window_combo = QComboBox()
        self._window_combo.addItem("近 3 天", 3)
        self._window_combo.addItem("近 7 天", 7)
        header.add_action(self._window_combo)
        self._run_btn = QPushButton("运行体检")
        self._run_btn.setObjectName("Primary")
        header.add_action(self._run_btn)
        lay.addWidget(header)

        self._stats = StatsStrip([
            ("total", "登记来源", None),
            ("readable", "正文可读", "green"),
            ("unreadable", "样稿未核验", "gold"),
            ("failed", "入口失败", "danger"),
        ])
        lay.addWidget(self._stats)

        self._progress = QProgressBar()
        self._progress.setRange(0, 0)
        self._progress.setVisible(False)
        lay.addWidget(self._progress)

        card = Card(margins=(0, 0, 0, 12), spacing=8)
        head = QHBoxLayout()
        head.setContentsMargins(18, 14, 18, 0)
        self._status = QLabel("尚未运行体检")
        self._status.setObjectName("Muted")
        head.addWidget(self._status)
        head.addStretch(1)
        hint = QLabel("每源最多抽 3 篇原文，优先抽命中稿件")
        hint.setObjectName("Faint")
        hint.setWordWrap(True)
        head.addWidget(hint)
        card.body.addLayout(head)

        self._model = SourceTableModel()
        table = QTableView()
        table.setModel(self._model)
        table.setShowGrid(False)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.verticalHeader().setVisible(False)
        table.verticalHeader().setDefaultSectionSize(40)
        table.setItemDelegateForColumn(6, PillDelegate())
        hh = table.horizontalHeader()
        hh.setHighlightSections(False)
        hh.setSectionResizeMode(0, QHeaderView.Fixed)
        hh.setSectionResizeMode(1, QHeaderView.Fixed)
        hh.setSectionResizeMode(2, QHeaderView.Fixed)
        hh.setSectionResizeMode(3, QHeaderView.Fixed)
        hh.setSectionResizeMode(4, QHeaderView.Fixed)
        hh.setSectionResizeMode(5, QHeaderView.Fixed)
        hh.setSectionResizeMode(6, QHeaderView.Fixed)
        hh.setSectionResizeMode(7, QHeaderView.Stretch)
        table.setColumnWidth(0, 135)
        table.setColumnWidth(1, 126)
        table.setColumnWidth(2, 65)
        table.setColumnWidth(3, 60)
        table.setColumnWidth(4, 60)
        table.setColumnWidth(5, 67)
        table.setColumnWidth(6, 96)
        self._table = table
        card.body.addWidget(table, 1)
        lay.addWidget(card, 1)

    def _connect(self):
        self._run_btn.clicked.connect(self.run_health_check)
        self.ctx.jobs.busy_changed.connect(lambda _b: self._sync_buttons())

    # ---------------- 数据 ----------------

    def on_activated(self):
        self.reload()

    def reload(self):
        if not self._catalog:
            try:
                from ... import sources
                self._catalog = sources.source_catalog()
            except Exception:
                logger.exception("读取数据源目录失败")
                self._catalog = []
        by_key = {r.get("key"): r for r in self.ctx.health_results}
        rows = []
        for src in self._catalog:
            row = dict(src)
            row.update(by_key.get(src["key"], {}))
            rows.append(row)
        self._model.set_rows(rows)
        self._refresh_cards()
        self._sync_buttons()

    def _refresh_cards(self):
        summary = self.ctx.health_summary
        if not summary:
            self._stats.set_value("total", len(self._catalog), "全部注册源")
            for key in ("readable", "unreadable", "failed"):
                self._stats.set_value(key, "—", "运行体检后统计")
            return
        self._stats.set_value(
            "total", summary.get("total", len(self._catalog)),
            summary.get("window", ""))
        only_video = summary.get("only_video", 0)
        self._stats.set_value(
            "readable", summary["with_body"], f"共抽样 {summary['body_sampled']} 源，另有 {only_video} 源核验到视频")
        self._stats.set_value("unreadable", summary["without_body"] - only_video, "正文或视频发布页均未核验")
        self._stats.set_value("failed", summary.get("failed", 0),
                              f"另有 {summary.get('partial', 0)} 源部分失败")
        self._status.setText(
            f"体检完成 · 窗口 {summary.get('window', '')} · "
            f"{summary.get('degraded', 0)} 个来源暂无候选，未做正文抽样")

    # ---------------- 体检 ----------------

    def run_health_check(self):
        if self.ctx.jobs.is_busy():
            QMessageBox.information(
                self, "请稍候", "已有后台任务正在进行，请稍后再运行体检。")
            return
        window = int(self._window_combo.currentData() or 3)
        self._running = True
        self.ctx.jobs.submit(self._health_check_job, window, self.ctx.stop_jobs.is_set,
                             on_done=self._on_health_check_done,
                             on_error=self._on_health_check_error)
        self._progress.setVisible(True)
        self._status.setText(f"正在体检近 {window} 天的数据源…")
        self._sync_buttons()

    @staticmethod
    def _health_check_job(window_days, should_stop=None):
        from ... import health
        return health.check_all(window_days=window_days, should_stop=should_stop)

    def _on_health_check_done(self, result):
        self._running = False
        results, summary = result
        self.ctx.health_results = results
        self.ctx.health_summary = summary
        self._progress.setVisible(False)
        self.reload()
        logger.info("界面体检完成：%s", summary)

    def _on_health_check_error(self, error):
        self._running = False
        self._progress.setVisible(False)
        self._status.setText("体检失败，详见运行日志")
        logger.error("界面体检失败：\n%s", error)
        self._sync_buttons()

    def _sync_buttons(self):
        self._run_btn.setEnabled(not self._running)
        self._run_btn.setText("体检中…" if self._running else "运行体检")
