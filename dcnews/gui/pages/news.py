# -*- coding: utf-8 -*-
"""新闻库：筛选、分页表格与详情面板。"""
import logging
from datetime import datetime, timedelta

from PySide6.QtCore import QDate, QEvent, QTimer, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDateEdit, QFrame,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QMessageBox, QPushButton, QScrollArea,
                               QSplitter, QStackedWidget, QTableView,
                               QVBoxLayout, QWidget)

from ... import db
from ..app import export_report
from ..models import LEVEL_META, LLM_STATUS, NewsTableModel, PillDelegate
from ..widgets import (Badge, Card, Divider, EmptyState, PageHeader,
                       SectionTitle)

logger = logging.getLogger("dcnews.gui")

PAGE_SIZE = 100

DATE_RANGES = [
    ("全部时间", "all"),
    ("今天", "today"),
    ("近 7 天", "7"),
    ("近 30 天", "30"),
    ("自定义日期", "custom"),
]

LEVELS = [
    ("全部级别", None),
    ("T1 强匹配", 1),
    ("T2 地标", 2),
    ("T3 街道", 3),
]


class NewsPage(QWidget):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.setObjectName("PageBody")
        self.ctx = ctx
        self._page = 0
        self._total = 0
        self._media = None
        self._current_row = None
        self._build()
        self._connect()
        self.reload()

    # ---------------- 界面 ----------------

    def _build(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)

        header = PageHeader("新闻库", "按关键词、日期、媒体与级别检索入库新闻")
        self._count_label = QLabel("")
        self._count_label.setObjectName("Muted")
        header.add_action(self._count_label)
        export = QPushButton("导出筛选结果")
        export.setObjectName("Secondary")
        export.clicked.connect(lambda: export_report(self.ctx, self, self._filters()))
        header.add_action(export)
        lay.addWidget(header)

        lay.addWidget(self._build_filter_card())

        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        split.addWidget(self._build_table_card())
        split.addWidget(self._build_detail_card())
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 0)
        split.setSizes([860, 360])
        lay.addWidget(split, 1)

    def _build_filter_card(self):
        card = Card(margins=(16, 12, 16, 12), spacing=10)
        row = QHBoxLayout()
        row.setSpacing(10)

        self._search = QLineEdit()
        self._search.setPlaceholderText("搜索标题、摘要、涉及单位或媒体…")
        self._search.setClearButtonEnabled(True)
        self._search.setMinimumWidth(260)
        row.addWidget(self._search, 1)

        self._date_combo = QComboBox()
        for label, value in DATE_RANGES:
            self._date_combo.addItem(label, value)
        row.addWidget(self._date_combo)

        self._media_combo = QComboBox()
        self._media_combo.setMinimumWidth(140)
        row.addWidget(self._media_combo)

        self._level_combo = QComboBox()
        for label, value in LEVELS:
            self._level_combo.addItem(label, value)
        row.addWidget(self._level_combo)

        show_all = QPushButton("显示全部")
        show_all.setObjectName("Primary")
        show_all.setMinimumWidth(106)
        show_all.setToolTip("清除筛选条件并返回新闻库第一页")
        show_all.clicked.connect(self._reset_filters)
        row.addWidget(show_all)

        card.body.addLayout(row)
        self._date_fields = QWidget()
        dates = QHBoxLayout(self._date_fields)
        dates.setContentsMargins(0, 0, 0, 0)
        today = QDate.currentDate()
        self._date_start = QDateEdit(today.addDays(-6))
        self._date_end = QDateEdit(today)
        for picker in (self._date_start, self._date_end):
            picker.setCalendarPopup(True)
            picker.setDisplayFormat("yyyy-MM-dd")
            picker.setMaximumDate(today)
        self._date_end.setMinimumDate(self._date_start.date())
        self._date_start.dateChanged.connect(self._date_end.setMinimumDate)
        dates.addWidget(QLabel("起始日期"))
        dates.addWidget(self._date_start)
        dates.addWidget(QLabel("结束日期"))
        dates.addWidget(self._date_end)
        dates.addStretch(1)
        card.body.addWidget(self._date_fields)
        self._date_fields.hide()
        return card

    def _build_table_card(self):
        card = Card(margins=(0, 0, 0, 12), spacing=0)
        self._model = NewsTableModel()
        table = QTableView()
        table.setModel(self._model)
        table.setShowGrid(False)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setWordWrap(False)
        table.setAlternatingRowColors(False)
        table.verticalHeader().setVisible(False)
        table.verticalHeader().setDefaultSectionSize(40)
        table.setItemDelegateForColumn(3, PillDelegate())
        table.setItemDelegateForColumn(5, PillDelegate())
        hh = table.horizontalHeader()
        hh.setHighlightSections(False)
        hh.setSectionResizeMode(0, QHeaderView.Fixed)
        hh.setSectionResizeMode(1, QHeaderView.Fixed)
        hh.setSectionResizeMode(2, QHeaderView.Stretch)
        hh.setSectionResizeMode(3, QHeaderView.Fixed)
        hh.setSectionResizeMode(4, QHeaderView.Fixed)
        hh.setSectionResizeMode(5, QHeaderView.Fixed)
        table.setColumnWidth(0, 110)
        table.setColumnWidth(1, 94)
        table.setColumnWidth(3, 70)
        table.setColumnWidth(4, 70)
        table.setColumnWidth(5, 90)
        self._table = table
        table.installEventFilter(self)
        card.body.addWidget(table, 1)

        pager = QHBoxLayout()
        pager.setContentsMargins(16, 10, 16, 0)
        self._prev = QPushButton("上一页")
        self._prev.setObjectName("Ghost")
        pager.addWidget(self._prev)
        self._page_label = QLabel("第 1 / 1 页")
        self._page_label.setObjectName("Muted")
        pager.addWidget(self._page_label)
        self._next = QPushButton("下一页")
        self._next.setObjectName("Ghost")
        pager.addWidget(self._next)
        pager.addStretch(1)
        self._page_hint = QLabel(f"每页 {PAGE_SIZE} 条")
        self._page_hint.setObjectName("Faint")
        pager.addWidget(self._page_hint)
        card.body.addLayout(pager)
        return card

    def eventFilter(self, watched, event):
        if watched is self._table and event.type() == QEvent.Resize:
            # 窄窗口优先保留标题和校验状态，分类与级别仍可在详情中查看。
            width = event.size().width()
            self._table.setColumnHidden(4, width < 570)
            self._table.setColumnHidden(3, width < 490)
        return super().eventFilter(watched, event)

    def _build_detail_card(self):
        card = Card(margins=(18, 16, 18, 16), spacing=0)
        card.setMinimumWidth(320)
        self._detail_stack = QStackedWidget()

        empty = EmptyState("选择一条新闻",
                           "在左侧列表中选择要查看的新闻。")
        self._detail_stack.addWidget(empty)

        scroll = QScrollArea()
        scroll.setObjectName("PageScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        content = QWidget()
        content.setObjectName("PageBody")
        body = QVBoxLayout(content)
        body.setContentsMargins(0, 0, 4, 0)
        body.setSpacing(10)

        self._d_title = QLabel("")
        self._d_title.setWordWrap(True)
        self._d_title.setStyleSheet(
            "font-size: 16px; font-weight: 600; color: #2B2622;")
        self._d_title.setTextInteractionFlags(Qt.TextSelectableByMouse)
        body.addWidget(self._d_title)

        self._d_meta = QLabel("")
        self._d_meta.setObjectName("Muted")
        self._d_meta.setWordWrap(True)
        body.addWidget(self._d_meta)

        badge_row = QHBoxLayout()
        badge_row.setSpacing(8)
        self._d_level = Badge("未分级", "gray")
        self._d_category = Badge("综合", "gray")
        self._d_screening = Badge("LLM 未校验", "gray")
        badge_row.addWidget(self._d_level)
        badge_row.addWidget(self._d_category)
        badge_row.addWidget(self._d_screening)
        badge_row.addStretch(1)
        body.addLayout(badge_row)

        body.addWidget(Divider())

        body.addWidget(SectionTitle("涉及单位"))
        self._d_units = QLabel("—")
        self._d_units.setWordWrap(True)
        self._d_units.setStyleSheet("color: #5C554D;")
        self._d_units.setTextInteractionFlags(Qt.TextSelectableByMouse)
        body.addWidget(self._d_units)

        body.addWidget(SectionTitle("摘要"))
        self._d_summary = QLabel("—")
        self._d_summary.setWordWrap(True)
        self._d_summary.setStyleSheet("color: #5C554D;")
        self._d_summary.setTextInteractionFlags(Qt.TextSelectableByMouse)
        body.addWidget(self._d_summary)

        self._d_keyword = QLabel("")
        self._d_keyword.setObjectName("Faint")
        self._d_keyword.setWordWrap(True)
        body.addWidget(self._d_keyword)

        body.addStretch(1)

        self._d_url = QLabel("")
        self._d_url.setObjectName("Faint")
        self._d_url.setWordWrap(True)
        body.addWidget(self._d_url)

        self._open_btn = QPushButton("打开原文")
        self._open_btn.setObjectName("Primary")
        body.addWidget(self._open_btn)
        self._report_btn = QPushButton("排除出周报")
        self._report_btn.setObjectName("Secondary")
        self._report_btn.clicked.connect(self._toggle_report_exclusion)
        body.addWidget(self._report_btn)

        scroll.setWidget(content)
        self._detail_stack.addWidget(scroll)
        card.body.addWidget(self._detail_stack, 1)
        return card

    # ---------------- 信号 ----------------

    def _connect(self):
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(300)
        self._debounce.timeout.connect(self._on_filter_changed)
        self._search.textChanged.connect(lambda _t: self._debounce.start())
        self._date_combo.currentIndexChanged.connect(self._on_filter_changed)
        self._date_start.dateChanged.connect(self._on_filter_changed)
        self._date_end.dateChanged.connect(self._on_filter_changed)
        self._media_combo.currentIndexChanged.connect(self._on_filter_changed)
        self._level_combo.currentIndexChanged.connect(self._on_filter_changed)
        self._prev.clicked.connect(lambda: self._go_page(-1))
        self._next.clicked.connect(lambda: self._go_page(1))
        self._table.selectionModel().currentRowChanged.connect(
            self._on_row_changed)
        self._open_btn.clicked.connect(self._open_current)
        self._current_url = ""

    # ---------------- 数据 ----------------

    def on_activated(self):
        self._refresh_media()
        self.reload()

    def refresh_history(self):
        self._refresh_media()
        self.reload(preserve_selection=True)

    def _refresh_media(self):
        try:
            media = db.distinct_media()
        except Exception:
            logger.exception("读取媒体列表失败")
            media = []
        if media == self._media:
            return
        self._media = media
        current = self._media_combo.currentData()
        self._media_combo.blockSignals(True)
        self._media_combo.clear()
        self._media_combo.addItem("全部媒体", None)
        for name in media:
            self._media_combo.addItem(name, name)
        if current in media:
            self._media_combo.setCurrentIndex(media.index(current) + 1)
        self._media_combo.blockSignals(False)

    def _date_range(self):
        value = self._date_combo.currentData()
        if value == "custom":
            return (self._date_start.date().toString(Qt.ISODate),
                    self._date_end.date().toString(Qt.ISODate))
        today = datetime.now().date()
        if value == "today":
            day = today.strftime("%Y-%m-%d")
            return day, day
        if value in ("7", "30"):
            days = int(value)
            return ((today - timedelta(days=days - 1)).strftime("%Y-%m-%d"),
                    today.strftime("%Y-%m-%d"))
        return None, None

    def _filters(self):
        date_from, date_to = self._date_range()
        return {
            "text": self._search.text().strip(),
            "date_from": date_from,
            "date_to": date_to,
            "media": self._media_combo.currentData(),
            "level": self._level_combo.currentData(),
        }

    def reload(self, *, preserve_selection=False):
        selected_id = self._current_row["id"] if preserve_selection and self._current_row else None
        try:
            db.init_db()
            filters = self._filters()
            total = db.search_news_count(**filters)
            max_page = max(0, (total - 1) // PAGE_SIZE) if total else 0
            self._page = min(self._page, max_page)
            rows = db.search_news(**filters, limit=PAGE_SIZE,
                                  offset=self._page * PAGE_SIZE)
        except Exception:
            logger.exception("查询新闻失败")
            total, rows = 0, []
        self._total = total
        self._model.set_rows(rows)
        self._count_label.setText(f"共 {total} 条")
        pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
        self._page_label.setText(f"第 {self._page + 1} / {pages} 页")
        self._prev.setEnabled(self._page > 0)
        self._next.setEnabled(self._page + 1 < pages)
        if rows:
            selected = next((i for i, row in enumerate(rows) if row["id"] == selected_id), 0)
            self._table.selectRow(selected)
        else:
            self._show_empty()

    def _show_empty(self):
        self._detail_stack.setCurrentIndex(0)
        self._current_row = None
        self._current_url = ""

    def _go_page(self, delta):
        page = self._page + delta
        if page < 0:
            return
        self._page = page
        self.reload()

    def _on_filter_changed(self, *_args):
        self._page = 0
        self._date_fields.setVisible(self._date_combo.currentData() == "custom")
        self.reload()

    def _reset_filters(self):
        self._debounce.stop()
        combos = (self._date_combo, self._media_combo, self._level_combo)
        for widget in (self._search, *combos):
            widget.blockSignals(True)
        self._search.clear()
        for combo in combos:
            combo.setCurrentIndex(0)
        for widget in (self._search, *combos):
            widget.blockSignals(False)
        self._on_filter_changed()

    def set_day_filter(self, day):
        """从概览进入指定发布日期，清除会缩小当日范围的其他筛选。"""
        date = QDate.fromString(day, Qt.ISODate)
        self._debounce.stop()
        controls = (self._search, self._media_combo, self._level_combo,
                    self._date_combo, self._date_start, self._date_end)
        for widget in controls:
            widget.blockSignals(True)
        self._search.clear()
        self._media_combo.setCurrentIndex(0)
        self._level_combo.setCurrentIndex(0)
        self._date_start.setDate(date)
        self._date_end.setMinimumDate(date)
        self._date_end.setDate(date)
        self._date_combo.setCurrentIndex(self._date_combo.findData("custom"))
        for widget in controls:
            widget.blockSignals(False)
        self._page = 0
        self._date_fields.show()

    # ---------------- 详情 ----------------

    def _on_row_changed(self, current, _previous):
        if not current.isValid():
            self._show_empty()
            return
        row = self._model.row_at(current.row())
        if not row:
            self._show_empty()
            return
        self._detail_stack.setCurrentIndex(1)
        self._current_row = row
        self._report_btn.setText(
            "恢复纳入周报" if row["excluded_from_report"] else "排除出周报")
        self._d_title.setText(row.get("title") or "（无标题）")
        media = row.get("media") or row.get("source_key") or "—"
        day = row.get("pub_date")
        if day:
            clock = (row.get("pub_time") or "").removeprefix(day).strip()
            stamp = f"{day} {clock}".strip()
        else:
            fetched = (row.get("fetched_at") or "")[:10] or "—"
            stamp = f"发布日期未知 · 抓取日期 {fetched}"
        self._d_meta.setText(f"{media} · {stamp}")

        level = int(row.get("match_level") or 0)
        meta = LEVEL_META.get(level)
        if meta:
            self._d_level.setText(meta[0])
            self._d_level.set_tone(meta[1])
        else:
            self._d_level.setText("未分级")
            self._d_level.set_tone("gray")
        self._d_category.setText(row.get("category") or "综合")
        label, tone = LLM_STATUS[row.get("llm_decision")]
        self._d_screening.setText(f"LLM {label}")
        self._d_screening.set_tone(tone)

        self._d_units.setText(row.get("units") or "—")
        self._d_summary.setText(row.get("summary") or "—")
        keyword = row.get("keyword") or ""
        self._d_keyword.setText(f"命中关键词：{keyword}" if keyword else "")

        self._current_url = (row.get("url") or "").strip()
        self._d_url.setText(self._current_url or "无原文链接")
        self._open_btn.setEnabled(bool(self._current_url))

    def _toggle_report_exclusion(self):
        row = self._current_row
        if row is None:
            return
        excluded = not row["excluded_from_report"]
        try:
            db.set_report_excluded(row["id"], excluded)
        except Exception:
            logger.exception("保存周报复核状态失败")
            QMessageBox.warning(self, "保存失败", "无法保存稿件的周报复核状态。")
            return
        row["excluded_from_report"] = int(excluded)
        self._report_btn.setText("恢复纳入周报" if excluded else "排除出周报")

    def _open_current(self):
        url = QUrl(self._current_url)
        if url.scheme().lower() not in ("http", "https"):
            QMessageBox.warning(self, "无法打开", "该新闻没有可用的原文链接。")
            return
        QDesktopServices.openUrl(url)
