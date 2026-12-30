# -*- coding: utf-8 -*-
"""新闻库：筛选、分页表格与详情面板。"""
import logging
from contextlib import ExitStack
from datetime import datetime, timedelta

from PySide6.QtCore import QDate, QSignalBlocker, QTimer, Qt, QUrl, Signal
from PySide6.QtGui import (QColor, QDesktopServices, QKeySequence, QShortcut,
                           QTextBlockFormat, QTextCharFormat, QTextCursor, QTextOption)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QComboBox, QDateEdit, QFrame,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QMessageBox, QPushButton, QSplitter, QStackedWidget,
                               QStyle, QStyledItemDelegate, QTableView, QTextEdit,
                               QVBoxLayout, QWidget)

from ... import db, publication
from .. import theme
from ..app import export_report
from ..models import NewsTableModel, PillDelegate
from ..widgets import (Badge, Card, Divider, EmptyState, PageHeader,
                       SectionTitle, format_count)

logger = logging.getLogger("dcnews.gui")

PAGE_SIZE = 100

DATE_RANGES = [
    ("全部时间", "all"),
    ("今天", "today"),
    ("近 7 天", "7"),
    ("近 30 天", "30"),
    ("自定义日期", "custom"),
]


def _article_meta(row):
    media = row.get("media") or row.get("source_key") or "来源未知"
    day = row.get("pub_date") or "日期待补"
    category = row.get("category")
    if not category or category == "综合":
        category = ""
    return "  ·  ".join(filter(None, (media, day, category)))


class _ArticleModel(NewsTableModel):
    """将紧凑列表中合并到标题下的字段也提供给屏幕阅读器。"""

    def data(self, index, role=Qt.DisplayRole):
        if index.isValid() and index.column() == 2 and role in (Qt.AccessibleTextRole, Qt.ToolTipRole):
            row = self.row_at(index.row())
            status = " · 周报已排除" if row["excluded_from_report"] else ""
            return f"{row['title']}\n{_article_meta(row)}{status}"
        return super().data(index, role)


class _ArticleDelegate(QStyledItemDelegate):
    """优先给标题整行宽度，媒体、日期和主题在第二行显示。"""

    def paint(self, painter, option, index):
        row = index.model().row_at(index.row())
        selected = bool(option.state & QStyle.State_Selected)
        rect = option.rect
        painter.save()
        painter.setClipRect(rect)
        if selected:
            painter.fillRect(rect, QColor(theme.PRIMARY_SOFT))
        elif option.state & QStyle.State_MouseOver:
            painter.fillRect(rect, QColor(theme.SURFACE_ALT))
        painter.setPen(QColor(theme.ROW_LINE))
        painter.drawLine(rect.bottomLeft(), rect.bottomRight())
        area = rect.adjusted(16, 8, -8, -8)
        heading = area.top()
        font = option.font
        font.setPixelSize(14)
        font.setBold(selected)
        painter.setFont(font)
        painter.setPen(QColor(theme.TEXT))
        title = painter.fontMetrics().elidedText(index.data(), Qt.ElideRight, area.width())
        painter.drawText(area.left(), heading, area.width(), 22, Qt.AlignVCenter, title)

        font.setBold(False)
        font.setPixelSize(12)
        painter.setFont(font)
        metrics = painter.fontMetrics()
        if row["excluded_from_report"]:
            excluded = "周报已排除"
            painter.setPen(QColor(theme.TEXT_SOFT))
            painter.drawText(area.left(), heading + 25, area.width(), 18, Qt.AlignVCenter, excluded)
            area.setLeft(area.left() + metrics.horizontalAdvance(excluded) + 12)
        painter.setPen(QColor(theme.TEXT_SOFT if selected else theme.MUTED))
        meta = metrics.elidedText(_article_meta(row), Qt.ElideRight, max(0, area.width()))
        painter.drawText(area.left(), heading + 25, area.width(), 18, Qt.AlignVCenter, meta)
        painter.restore()


class _ArticleDetail(QTextEdit):
    """只读正文，长链接可在行内换行。用纯文本插入抓取内容，避免解释网页标记。"""

    def __init__(self):
        super().__init__()
        self.setAccessibleName("稿件详情")
        self.setReadOnly(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setStyleSheet("background: transparent; border: none; padding: 0;")
        self.setWordWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        self.document().setDocumentMargin(0)
        self.setUndoRedoEnabled(False)

    def show_article(self, row):
        media = publication.display_media(row) or row.get("source_key")
        day = row.get("pub_date")
        if day:
            clock = (row.get("pub_time") or "").removeprefix(day).strip()
            stamp = f"{day} {clock}".strip()
        else:
            fetched = (row.get("fetched_at") or "")[:10]
            stamp = f"发布日期未知 · {fetched} 抓取" if fetched else "发布日期未知"
        source = " · ".join(filter(None, (media, stamp, publication.edition(row), row.get("position"))))

        self.clear()
        cursor = QTextCursor(self.document())

        def paragraph(text, size=13, color=theme.TEXT_SOFT, *, bold=False, space=8):
            if not text:
                return
            if not cursor.atStart():
                block = QTextBlockFormat()
                block.setTopMargin(space)
                cursor.insertBlock(block)
            font = self.font()
            font.setBold(bold)
            font.setPixelSize(size)
            style = QTextCharFormat()
            style.setFont(font)
            style.setForeground(QColor(color))
            cursor.insertText(text, style)

        paragraph(row.get("title") or "（无标题）", 17, theme.TEXT, bold=True)
        paragraph(source, color=theme.MUTED)
        paragraph(row.get("summary") or "暂无摘要", 14, space=20)
        if row.get("units"):
            paragraph("涉及单位", 13, theme.TEXT, bold=True, space=20)
            paragraph(row["units"])
        if row.get("keyword"):
            paragraph(f"命中词  {row['keyword']}", color=theme.MUTED, space=16)
        if row.get("llm_title_only"):
            paragraph("模型仅根据标题校验了这篇稿件。", color=theme.MUTED)
        self.moveCursor(QTextCursor.Start)


class NewsPage(QWidget):
    llm_review_requested = Signal()

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.setObjectName("PageBody")
        self.ctx = ctx
        self._page = 0
        self._total = 0
        self._media = None
        self._current_row = None
        self._review_running = False
        self._build()
        self._connect()
        self.reload()

    # ---------------- 界面 ----------------

    def _build(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)

        header = PageHeader("新闻库")
        self._review_status = QLabel()
        self._review_status.setObjectName("Muted")
        self._review_status.setTextFormat(Qt.PlainText)
        self._review_status.setWordWrap(True)
        self._review_status.setMinimumWidth(322)
        self._review_status.setFixedHeight(42)
        self._review_status.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        header.add_action(self._review_status)
        self._review_button = QPushButton("用模型校验全库")
        self._review_button.setObjectName("Secondary")
        self._review_button.setToolTip("只将未校验的稿件提交给已配置的模型，包括当前筛选范围外的稿件。")
        self._review_button.clicked.connect(self.llm_review_requested.emit)
        header.add_action(self._review_button)
        self._export = QPushButton("导出筛选结果")
        self._export.setObjectName("Primary")
        theme.set_button_icon(self._export, "download")
        self._export.setToolTip("导出符合当前筛选条件、发布日期已知且已纳入周报的稿件")
        self._export.clicked.connect(lambda: export_report(self.ctx, self, self._filters()))
        header.add_action(self._export)
        lay.addWidget(header)

        lay.addWidget(self._build_filter_card())

        self._results = QStackedWidget()
        split = QSplitter(Qt.Horizontal)
        split.setHandleWidth(14)
        split.setChildrenCollapsible(False)
        split.addWidget(self._build_table_card())
        split.addWidget(self._build_detail_card())
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 0)
        split.setSizes([640, 370])
        self._results.addWidget(split)
        empty = Card()
        self._no_news = EmptyState("还没有稿件", "在概览页启动监听或立即抓取新闻。", icon="news")
        self._no_match = EmptyState("没有匹配的稿件", "试试其他关键词，或放宽日期和媒体范围。")
        self._load_error = EmptyState("未能读取新闻库", "可在运行日志中查看详情。", icon="alert")
        self._load_error.add_button("重新加载").clicked.connect(self.on_activated)
        self._empty = QStackedWidget()
        for panel in (self._no_news, self._no_match, self._load_error):
            self._empty.addWidget(panel)
        empty.body.addWidget(self._empty)
        self._results.addWidget(empty)
        lay.addWidget(self._results, 1)

    def _build_filter_card(self):
        card = Card(margins=(16, 12, 16, 12), spacing=10)
        row = QHBoxLayout()
        row.setSpacing(10)

        self._search = QLineEdit()
        self._search.addAction(theme.make_nav_icon("search", 16), QLineEdit.LeadingPosition)
        self._search.setAccessibleName("搜索新闻")
        self._search.setPlaceholderText("搜索标题、摘要、单位或媒体    Ctrl+F")
        self._search.setToolTip("在标题、摘要、涉及单位、媒体和发布者中搜索（Ctrl+F）")
        self._search.setClearButtonEnabled(True)
        self._search.setMinimumWidth(180)
        row.addWidget(self._search, 1)

        self._date_combo = QComboBox()
        self._date_combo.setAccessibleName("发布日期范围")
        for label, value in DATE_RANGES:
            self._date_combo.addItem(label, value)
        row.addWidget(self._date_combo)

        self._media_combo = QComboBox()
        self._media_combo.setAccessibleName("媒体")
        self._media_combo.setFixedWidth(170)
        row.addWidget(self._media_combo)

        self._show_all = QPushButton("显示全部")
        self._show_all.setObjectName("Ghost")
        theme.set_button_icon(self._show_all, "reset")
        self._show_all.setToolTip("清除筛选条件并返回新闻库第一页")
        self._show_all.clicked.connect(self.show_all)
        row.addWidget(self._show_all)

        card.body.addLayout(row)
        self._date_fields = QWidget()
        dates = QHBoxLayout(self._date_fields)
        dates.setContentsMargins(0, 0, 0, 0)
        today = QDate.currentDate()
        self._date_start = QDateEdit(today.addDays(-6))
        self._date_end = QDateEdit(today)
        self._date_start.setAccessibleName("起始日期")
        self._date_end.setAccessibleName("结束日期")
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
        card = Card(margins=(0, 0, 0, 0), spacing=0)
        card.setMinimumWidth(344)
        head = QHBoxLayout()
        head.setContentsMargins(16, 13, 0, 13)
        head.setSpacing(10)
        head.addWidget(SectionTitle("稿件列表"))
        self._count_label = QLabel()
        self._count_label.setObjectName("Muted")
        head.addWidget(self._count_label)
        head.addStretch()
        status = QLabel("模型校验")
        status.setFixedWidth(98)
        status.setAlignment(Qt.AlignCenter)
        status.setObjectName("Muted")
        head.addWidget(status)
        card.body.addLayout(head)
        card.body.addWidget(Divider())

        self._model = _ArticleModel()
        table = QTableView()
        table.setAccessibleName("稿件列表")
        table.setMouseTracking(True)
        table.viewport().setCursor(Qt.PointingHandCursor)
        table.setModel(self._model)
        table.setShowGrid(False)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setWordWrap(False)
        table.setAlternatingRowColors(False)
        table.verticalHeader().setVisible(False)
        table.verticalHeader().setDefaultSectionSize(62)
        table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        table.setItemDelegateForColumn(2, _ArticleDelegate(table))
        table.setItemDelegateForColumn(4, PillDelegate(table))
        hh = table.horizontalHeader()
        hh.hide()
        for section in (0, 1, 3):
            table.setColumnHidden(section, True)
        hh.setSectionResizeMode(2, QHeaderView.Stretch)
        hh.setSectionResizeMode(4, QHeaderView.Fixed)
        table.setColumnWidth(4, 88)
        self._table = table
        card.body.addWidget(table, 1)
        self._pager = QWidget()
        pager = QHBoxLayout(self._pager)
        pager.setContentsMargins(12, 8, 12, 8)
        pager.setSpacing(8)
        self._prev = QPushButton("上一页")
        self._prev.setObjectName("Ghost")
        theme.set_button_icon(self._prev, "left")
        pager.addWidget(self._prev)
        self._page_label = QLabel("第 1 / 1 页")
        self._page_label.setObjectName("Muted")
        pager.addWidget(self._page_label)
        self._next = QPushButton("下一页")
        self._next.setObjectName("Ghost")
        theme.set_button_icon(self._next, "right")
        self._next.setLayoutDirection(Qt.RightToLeft)
        pager.addWidget(self._next)
        pager.addStretch(1)
        self._page_hint = QLabel(f"每页 {PAGE_SIZE} 条")
        self._page_hint.setObjectName("Faint")
        pager.addWidget(self._page_hint)
        card.body.addWidget(self._pager)
        return card

    def _build_detail_card(self):
        card = Card(margins=(18, 14, 18, 14), spacing=12)
        card.setMinimumWidth(306)
        head = QHBoxLayout()
        head.addWidget(SectionTitle("稿件详情"))
        head.addStretch()
        self._report_status = Badge()
        head.addWidget(self._report_status)
        card.body.addLayout(head)
        card.body.addWidget(Divider())
        self._detail_stack = QStackedWidget()

        self._detail_stack.addWidget(EmptyState("选择一条新闻", icon="news"))
        self._detail_scroll = _ArticleDetail()
        self._detail_stack.addWidget(self._detail_scroll)
        card.body.addWidget(self._detail_stack, 1)
        card.body.addWidget(Divider())

        # 操作区固定，长摘要只在上方滚动。
        actions = QHBoxLayout()
        actions.setSpacing(6)
        self._open_btn = QPushButton("打开原文")
        self._open_btn.setObjectName("Secondary")
        theme.set_button_icon(self._open_btn, "external")
        actions.addWidget(self._open_btn)
        self._copy_btn = QPushButton()
        self._copy_btn.setObjectName("Ghost")
        self._copy_btn.setFixedWidth(38)
        self._copy_btn.setAccessibleName("复制原文链接")
        self._copy_btn.setToolTip("复制原文链接")
        theme.set_button_icon(self._copy_btn, "copy")
        self._copy_btn.clicked.connect(self._copy_link)
        actions.addWidget(self._copy_btn)
        actions.addStretch()
        self._report_btn = QPushButton("移出周报")
        self._report_btn.setObjectName("Ghost")
        self._report_btn.setCursor(Qt.PointingHandCursor)
        self._report_btn.setFixedWidth(106)
        self._report_btn.clicked.connect(self._toggle_report_exclusion)
        actions.addWidget(self._report_btn)
        card.body.addLayout(actions)
        return card

    # ---------------- 信号 ----------------

    def _connect(self):
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(300)
        self._debounce.timeout.connect(self._on_filter_changed)
        self._search.textChanged.connect(self._queue_search)
        self._search.returnPressed.connect(self._search_now)
        shortcut = QShortcut(QKeySequence.Find, self)
        shortcut.setContext(Qt.WidgetWithChildrenShortcut)
        shortcut.activated.connect(self._focus_search)
        self._date_combo.currentIndexChanged.connect(self._on_filter_changed)
        self._date_start.dateChanged.connect(self._on_filter_changed)
        self._date_end.dateChanged.connect(self._on_filter_changed)
        self._media_combo.currentIndexChanged.connect(self._on_filter_changed)
        self._prev.clicked.connect(lambda: self._go_page(-1))
        self._next.clicked.connect(lambda: self._go_page(1))
        self._table.selectionModel().currentRowChanged.connect(
            self._on_row_changed)
        self._open_btn.clicked.connect(self._open_current)
        self._current_url = ""
        self._copy_timer = QTimer(self, singleShot=True, interval=1600)
        self._copy_timer.timeout.connect(self._reset_copy)

    def _focus_search(self):
        self._search.setFocus()
        self._search.selectAll()

    def _queue_search(self):
        self._show_all.setEnabled(True)
        self._debounce.start()

    def _search_now(self):
        self._on_filter_changed()
        if self._total:
            self._table.setFocus()

    # ---------------- 数据 ----------------

    def on_activated(self):
        self.refresh_history()

    def refresh_history(self):
        self._refresh_media()
        self.reload(preserve_selection=True)

    def set_review_status(self, text, *, running=False):
        self._review_running = running
        self._review_button.setEnabled(self._can_review and not running)
        self._review_status.setText(text)
        self._review_status.setToolTip(text)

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
        self._media_combo.setToolTip(self._media_combo.currentText())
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
        }

    def reload(self, *, preserve_selection=False, selected_id=None):
        if preserve_selection and self._current_row:
            selected_id = self._current_row["id"]
        filters = self._filters()
        failed = False
        try:
            db.init_db()
            total = db.search_news_count(**filters)
            max_page = max(0, (total - 1) // PAGE_SIZE) if total else 0
            self._page = min(self._page, max_page)
            rows = db.search_news(**filters, limit=PAGE_SIZE,
                                  offset=self._page * PAGE_SIZE)
        except Exception:
            logger.exception("查询新闻失败")
            total, rows = 0, []
            failed = True
        self._total = total
        self._model.set_rows(rows)
        self._count_label.setText(f"共 {format_count(total)} 条")
        self._export.setEnabled(bool(rows))
        filtered = any(filters.values())
        self._show_all.setEnabled(filtered or self._page > 0)
        # 筛选结果为空时，仍允许校验筛选范围以外的稿件。
        self._can_review = not failed and (bool(rows) or filtered)
        self._review_button.setEnabled(self._can_review and not self._review_running)
        pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
        self._pager.setVisible(pages > 1)
        self._page_label.setText(f"第 {self._page + 1} / {pages} 页")
        self._prev.setEnabled(self._page > 0)
        self._next.setEnabled(self._page + 1 < pages)
        if rows:
            self._results.setCurrentIndex(0)
            selected = next((i for i, row in enumerate(rows) if row["id"] == selected_id), 0)
            self._table.selectRow(selected)
        else:
            self._show_empty()
            state = self._no_match if filtered else self._no_news
            self._empty.setCurrentWidget(self._load_error if failed else state)
            self._results.setCurrentIndex(1)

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
        self._debounce.stop()
        self._page = 0
        self._date_fields.setVisible(self._date_combo.currentData() == "custom")
        self._media_combo.setToolTip(self._media_combo.currentText())
        self.reload()

    def show_all(self):
        self._set_filters()
        self.reload()

    def show_article(self, article_id):
        """概览中的最新稿件和新闻库首页使用相同的排序。"""
        self._set_filters()
        self.reload(selected_id=article_id)

    def show_media(self, media, days):
        self._set_filters(media=media, date_range=str(days))
        self.reload()

    def set_day_filter(self, day):
        """从概览进入指定发布日期，清除会缩小当日范围的其他筛选。"""
        self._set_filters(date_range="custom", day=day)

    def _set_filters(self, *, media=None, date_range="all", day=None):
        self._debounce.stop()
        self._refresh_media()
        controls = (self._search, self._media_combo,
                    self._date_combo, self._date_start, self._date_end)
        with ExitStack() as blocked:
            for widget in controls:
                blocked.enter_context(QSignalBlocker(widget))
            self._search.clear()
            self._media_combo.setCurrentIndex(max(0, self._media_combo.findData(media)))
            self._media_combo.setToolTip(self._media_combo.currentText())
            self._date_combo.setCurrentIndex(self._date_combo.findData(date_range))
            if day:
                date = QDate.fromString(day, Qt.ISODate)
                self._date_start.setDate(date)
                self._date_end.setMinimumDate(date)
                self._date_end.setDate(date)
        self._page = 0
        self._date_fields.setVisible(date_range == "custom")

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
        previous = self._current_row
        is_new = previous is None or previous["id"] != row["id"]
        self._current_row = row
        if is_new:
            self._reset_copy()
        self._sync_report()
        if row != previous:
            top = 0 if is_new else self._detail_scroll.verticalScrollBar().value()
            self._detail_scroll.show_article(row)
            self._detail_scroll.verticalScrollBar().setValue(top)

        self._current_url = publication.article_link(row)
        self._open_btn.setToolTip(self._current_url or "无原文链接")
        self._open_btn.setEnabled(bool(self._current_url))
        self._copy_btn.setEnabled(bool(self._current_url))

    def _sync_report(self):
        row = self._current_row
        excluded = row["excluded_from_report"]
        self._report_btn.setText("恢复纳入周报" if excluded else "移出周报")
        if excluded:
            label, tone = "周报已排除", "gray"
        elif row["pub_date"]:
            label, tone = "已纳入周报", "gray"
        else:
            label, tone = "缺少发布日期，暂不导出", "gold"
        self._report_status.setText(label)
        self._report_status.set_tone(tone)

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
        self._sync_report()
        index = self._model.index(self._table.currentIndex().row(), 2)
        self._model.dataChanged.emit(index, index)

    def _copy_link(self):
        QApplication.clipboard().setText(self._current_url)
        theme.set_button_icon(self._copy_btn, "check")
        self._copy_btn.setToolTip("已复制原文链接")
        self._copy_timer.start()

    def _reset_copy(self):
        self._copy_timer.stop()
        theme.set_button_icon(self._copy_btn, "copy")
        self._copy_btn.setToolTip("复制原文链接")

    def _open_current(self):
        url = QUrl(self._current_url)
        if url.scheme().lower() not in ("http", "https"):
            QMessageBox.warning(self, "无法打开", "该新闻没有可用的原文链接。")
            return
        if not QDesktopServices.openUrl(url):
            QMessageBox.warning(self, "无法打开", "请复制原文链接，在浏览器中打开。")
