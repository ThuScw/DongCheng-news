# -*- coding: utf-8 -*-
"""数据源页：源目录与健康体检结果。"""
import logging
from collections import Counter

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QKeySequence, QShortcut, QTextOption
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QPlainTextEdit,
                               QPushButton, QSizePolicy, QStyle, QTableView,
                               QVBoxLayout, QWidget)

from .. import theme
from ..models import SOURCE_KIND, PillDelegate, SourceTableModel
from ..widgets import Card, EmptyState, PageHeader

logger = logging.getLogger("dcnews.gui")


def _matches_status(row, status):
    if status == "issues":
        return bool(row.get("error") or row.get("body_error") or row.get("partial"))
    if status == "failed":
        return bool(row.get("error") and not row.get("partial"))
    if status == "partial":
        return bool(row.get("partial"))
    if status == "unreadable":
        return bool(row.get("body_sampled") and not row.get("body_readable")
                    and not row.get("verified_clips"))
    if status == "no_items":
        return row.get("count") == 0 and not row.get("error")
    if status == "hits":
        return bool(row.get("hits"))
    return True


class _ResultDelegate(PillDelegate):
    """首次检查仅在等待结果的单元格内占位，保留可检索的来源目录。"""

    loading = False

    def paint(self, painter, option, index):
        if index.column() < 3 or index.model().row_at(index.row()).get("count") is not None:
            super().paint(painter, option, index)
            return
        # 未检查的状态只在页脚说明一次。
        painter.save()
        rect = option.rect
        if option.state & QStyle.State_Selected:
            painter.fillRect(rect, QColor(theme.PRIMARY_SOFT))
        elif option.state & QStyle.State_MouseOver:
            painter.fillRect(rect, QColor(theme.SURFACE_ALT))
        if self.loading:
            width = min(rect.width() - 20, 82 if index.column() == 7 else 30)
            x = rect.left() + 12 if index.column() == 7 else rect.center().x() - width // 2
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(theme.BORDER))
            painter.drawRoundedRect(x, rect.center().y() - 4, width, 8, 4, 4)
        painter.setPen(QColor(theme.ROW_LINE))
        painter.drawLine(rect.bottomLeft(), rect.bottomRight())
        painter.restore()


class SourcesPage(QWidget):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.setObjectName("PageBody")
        self.ctx = ctx
        self._catalog = []
        self._rows = []
        self._running = False
        self._failed = False
        self._build()
        self._connect()
        self.reload()

    # ---------------- 界面 ----------------

    def _build(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)

        header = PageHeader("数据源", "正在读取来源目录…")
        self._summary = header.subtitle
        self._window_combo = QComboBox()
        self._window_combo.setAccessibleName("体检回看范围")
        self._window_combo.addItem("近 3 天", 3)
        self._window_combo.addItem("近 7 天", 7)
        header.add_action(self._window_combo)
        self._run_btn = QPushButton("检查全部来源")
        self._run_btn.setObjectName("Primary")
        theme.set_button_icon(self._run_btn, "pulse")
        self._run_btn.setFixedWidth(self._run_btn.sizeHint().width())
        header.add_action(self._run_btn)
        lay.addWidget(header)

        card = Card(margins=(0, 14, 0, 12), spacing=12)
        head = QHBoxLayout()
        head.setContentsMargins(16, 0, 16, 0)
        head.setSpacing(10)
        self._search = QLineEdit()
        self._search.setAccessibleName("搜索来源")
        self._search.setPlaceholderText("搜索媒体名称或源标识    Ctrl+F")
        self._search.setClearButtonEnabled(True)
        self._search.addAction(theme.make_nav_icon("search", 16), QLineEdit.LeadingPosition)
        head.addWidget(self._search, 1)
        self._kind = QComboBox()
        self._kind.setAccessibleName("来源类型")
        self._kind.addItem("全部类型", None)
        for key, kind in SOURCE_KIND.items():
            self._kind.addItem(kind, key)
        head.addWidget(self._kind)
        self._status_filter = QComboBox()
        self._status_filter.setAccessibleName("体检结果筛选")
        self._status_filter.setToolTip("「有异常」包含入口请求失败、部分失败和原文抽查异常")
        for title, key in (("全部结果", None), ("有异常", "issues"),
                           ("入口失败", "failed"), ("部分失败", "partial"),
                           ("样稿未核验", "unreadable"), ("无候选", "no_items"),
                           ("有命中", "hits")):
            self._status_filter.addItem(title, key)
        head.addWidget(self._status_filter)
        self._reset = QPushButton("清除筛选")
        self._reset.setObjectName("Ghost")
        theme.set_button_icon(self._reset, "reset")
        head.addWidget(self._reset)
        self._count = QLabel()
        self._count.setObjectName("Muted")
        self._count.setFixedWidth(70)
        self._count.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        head.addWidget(self._count)
        card.body.addLayout(head)

        self._model = SourceTableModel()
        table = QTableView()
        table.setAccessibleName("来源目录和体检结果")
        table.setModel(self._model)
        table.setShowGrid(False)
        table.setWordWrap(False)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.verticalHeader().setVisible(False)
        table.verticalHeader().setDefaultSectionSize(44)
        self._delegate = _ResultDelegate(table)
        table.setItemDelegate(self._delegate)
        table.setMouseTracking(True)
        hh = table.horizontalHeader()
        hh.setHighlightSections(False)
        hh.setToolTip("命中只统计标题和摘要符合东城关键词的稿件。正文显示可读首段数 / 抽查数。")
        hh.moveSection(1, 0)  # 先看媒体名称，再看程序中的源标识。
        hh.setSectionResizeMode(QHeaderView.Fixed)
        for col, width in ((0, 146), (1, 188), (2, 80), (3, 68), (4, 68), (5, 72), (6, 110)):
            table.setColumnWidth(col, width)
        hh.setSectionResizeMode(7, QHeaderView.Stretch)
        self._table = table
        card.body.addWidget(table, 1)
        self._empty = EmptyState("没有匹配的来源")
        card.body.addWidget(self._empty, 1)
        self._details = QPlainTextEdit()
        self._details.setAccessibleName("所选来源的异常详情")
        self._details.setReadOnly(True)
        self._details.setWordWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        self._details.setFixedHeight(84)
        self._details.setStyleSheet(
            f"background: {theme.SURFACE_ALT}; color: {theme.TEXT_SOFT}; border: none; padding: 6px 12px;")
        self._details.hide()
        card.body.addWidget(self._details)
        self._status = QLabel()
        self._status.setContentsMargins(16, 0, 16, 0)
        self._status.setObjectName("Muted")
        self._status.setTextFormat(Qt.PlainText)
        self._status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        card.body.addWidget(self._status)
        lay.addWidget(card, 1)

    def _connect(self):
        self._run_btn.clicked.connect(self.run_health_check)
        self._search.textChanged.connect(self._apply_filters)
        self._kind.currentIndexChanged.connect(self._apply_filters)
        self._status_filter.currentIndexChanged.connect(self._apply_filters)
        self._reset.clicked.connect(self._reset_filters)
        self._table.selectionModel().currentRowChanged.connect(self._show_details)
        shortcut = QShortcut(QKeySequence.Find, self, context=Qt.WidgetWithChildrenShortcut)
        shortcut.activated.connect(self._search.setFocus)
        shortcut.activated.connect(self._search.selectAll)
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
        # 体检按抓取方式标记 kind，目录按来源分组。电子报仍按目录分组。
        self._rows = [{**by_key.get(src["key"], {}), **src} for src in self._catalog]
        if not self.ctx.health_summary:
            counts = Counter(row["kind"] for row in self._catalog)
            self._summary.setText("   ·   ".join(
                f"{name} {counts[key]}" for key, name in SOURCE_KIND.items()))
        self._status_filter.setEnabled(bool(self.ctx.health_summary))
        self._fit_columns()
        self._apply_filters()
        self._refresh_status()
        self._sync_buttons()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_columns()

    def _fit_columns(self):
        self._table.setColumnHidden(0, self.width() < 930)

    def _show_details(self, current, _previous):
        row = self._model.row_at(current.row()) or {}
        errors = [f"{label}：{row[key]}" for key, label in
                  (("error", "入口"), ("body_error", "正文")) if row.get(key)]
        self._details.setVisible(bool(errors))
        if errors:
            self._details.setPlainText(f"{row['media']}  ·  {row['key']}\n" + "\n".join(errors))
            self._table.scrollTo(current)

    def _reset_filters(self):
        self._search.clear()
        self._kind.setCurrentIndex(0)
        self._status_filter.setCurrentIndex(0)

    def _apply_filters(self):
        query = self._search.text().strip().casefold()
        kind = self._kind.currentData()
        status = self._status_filter.currentData()
        rows = [row for row in self._rows
                if (not kind or row["kind"] == kind)
                and (not query or query in row["media"].casefold() or query in row["key"].casefold())
                and _matches_status(row, status)]
        self._details.hide()
        self._model.set_rows(rows)
        self._table.setVisible(bool(rows))
        self._empty.setVisible(not rows)
        self._reset.setEnabled(bool(self._search.text() or kind or status))
        self._count.setText(f"{len(rows)} / {len(self._catalog)}" if query or kind or status
                            else f"共 {len(rows)} 个")

    def _refresh_status(self):
        summary = self.ctx.health_summary
        self._delegate.loading = self._running and not summary
        self._table.viewport().update()
        last = "当前显示上次结果。" if summary else ""
        if self._running:
            self._status.setText(f"正在检查近 {self._window_combo.currentData()} 天的稿件。{last}")
            return
        if self._failed:
            self._status.setText(f"检查失败，请查看运行日志。{last}")
            return
        if not summary:
            self._status.setText("尚未体检。每个来源最多抽查 3 篇原文，检查结果不会写入新闻库。")
            return
        video = summary.get("only_video", 0)
        self._summary.setText(f"{summary.get('window', '')}  ·  已抽查 {summary['body_sampled']} 个来源")
        self._status.setText(
            f"正文可读 {summary['with_body']}  ·  仅视频 {video}  ·  "
            f"未核验 {summary['without_body'] - video}  ·  无候选 {summary.get('degraded', 0)}"
            f"  ·  入口失败 {summary['failed']}  ·  部分失败 {summary.get('partial', 0)}")

    # ---------------- 体检 ----------------

    def run_health_check(self):
        if self._running or self.ctx.jobs.is_busy():
            return
        window = int(self._window_combo.currentData() or 3)
        self._running = True
        self._failed = False
        if not self.ctx.jobs.submit(self._health_check_job, window, self.ctx.stop_jobs.is_set,
                                    on_done=self._on_health_check_done,
                                    on_error=self._on_health_check_error):
            self._on_health_check_error("后台任务繁忙")
            return
        self._refresh_status()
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
        self.reload()
        logger.info("界面体检完成：%s", summary)

    def _on_health_check_error(self, error):
        self._running = False
        self._failed = True
        self._refresh_status()
        logger.error("界面体检失败：\n%s", error)
        self._sync_buttons()

    def _sync_buttons(self):
        busy = self.ctx.jobs.is_busy()
        self._window_combo.setEnabled(not self._running)
        self._run_btn.setEnabled(not self._running and not busy)
        self._run_btn.setToolTip("请等待当前后台任务完成" if busy and not self._running
                                 else "检查全部来源，每个来源最多抽查 3 篇原文")
        self._run_btn.setText("正在检查…" if self._running else "检查全部来源")
