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
            ("total", "数据源总数", None),
            ("hits", "有命中", "green"),
            ("zero", "零命中", "gold"),
            ("failed", "异常", "danger"),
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
        hint = QLabel("体检会并发请求全部数据源，约需 1–3 分钟")
        hint.setObjectName("Faint")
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
        table.setColumnWidth(0, 170)
        table.setColumnWidth(1, 150)
        table.setColumnWidth(2, 80)
        table.setColumnWidth(3, 70)
        table.setColumnWidth(4, 70)
        table.setColumnWidth(5, 70)
        table.setColumnWidth(6, 96)
        self._table = table
        card.body.addWidget(table, 1)
        lay.addWidget(card, 1)

    def _connect(self):
        self._run_btn.clicked.connect(self.run_doctor)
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
            for key in ("hits", "zero", "failed"):
                self._stats.set_value(key, "—", "运行体检后统计")
            return
        results = self.ctx.health_results
        zero = len([r for r in results
                    if not r.get("error") and int(r.get("count") or 0) > 0
                    and int(r.get("hits") or 0) == 0])
        self._stats.set_value(
            "total", summary.get("total", len(self._catalog)),
            summary.get("window", ""))
        self._stats.set_value(
            "hits", summary.get("with_hits", 0), "本窗口有产出")
        self._stats.set_value("zero", zero, "可达但无命中")
        self._stats.set_value("failed", summary.get("failed", 0),
                              f"另有 {summary.get('partial', 0)} 源部分失败")
        self._status.setText(
            f"体检完成 · 窗口 {summary.get('window', '')} · "
            f"可达 {summary.get('alive', 0)} / 无候选 {summary.get('degraded', 0)}")

    # ---------------- 体检 ----------------

    def run_doctor(self):
        if self.ctx.jobs.is_busy():
            QMessageBox.information(
                self, "请稍候", "已有后台任务正在进行，请稍后再运行体检。")
            return
        window = int(self._window_combo.currentData() or 3)
        self._running = True
        self.ctx.jobs.submit(self._doctor_job, window, self.ctx.stop_jobs.is_set,
                             on_done=self._on_doctor_done,
                             on_error=self._on_doctor_error)
        self._progress.setVisible(True)
        self._status.setText(f"正在体检近 {window} 天的数据源…")
        self._sync_buttons()

    @staticmethod
    def _doctor_job(window_days, should_stop=None):
        from ... import health
        return health.check_all(window_days=window_days, should_stop=should_stop)

    def _on_doctor_done(self, result):
        self._running = False
        results, summary = result
        self.ctx.health_results = results
        self.ctx.health_summary = summary
        self._progress.setVisible(False)
        self.reload()
        logger.info("界面体检完成：%s", summary)

    def _on_doctor_error(self, error):
        self._running = False
        self._progress.setVisible(False)
        self._status.setText("体检失败，详见运行日志")
        logger.error("界面体检失败：\n%s", error)
        self._sync_buttons()

    def _sync_buttons(self):
        self._run_btn.setEnabled(not self._running)
        self._run_btn.setText("体检中…" if self._running else "运行体检")
