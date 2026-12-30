# -*- coding: utf-8 -*-
"""运行日志页：按记录检索、查看尾部，并在阅读旧日志时暂停跟随。"""
import os
import re
from datetime import datetime

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QColor, QKeySequence, QShortcut, QSyntaxHighlighter
from PySide6.QtWidgets import (QCheckBox, QComboBox, QHBoxLayout, QLabel, QLineEdit,
                               QPlainTextEdit, QPushButton, QVBoxLayout, QWidget)

from ... import config
from .. import theme
from ..app import open_path
from ..widgets import Card, EmptyState, PageHeader

TAIL_LINES = 500
MAX_BYTES = 400_000
LOG_HEADER = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d(?:,\d+)?\s+"
                        r"(DEBUG|INFO|WARNING|ERROR|CRITICAL)\b")


def _filter_rows(rows, query, level):
    """按日志记录过滤，命中的异常保留多行调用栈。"""
    if not query and not level:
        return rows
    groups = []
    for row in rows:
        match = LOG_HEADER.match(row)
        if match:
            groups.append((match[1], [row]))
        elif groups and groups[-1][0]:
            groups[-1][1].append(row)
        else:
            groups.append(("", [row]))
    return [row for severity, group in groups
            if (not level or severity in level)
            and (not query or any(query in line.casefold() for line in group))
            for row in group]


class _LogHighlighter(QSyntaxHighlighter):
    _colors = {"WARNING": "#FFD18C", "ERROR": "#FF9191", "CRITICAL": "#FF9191",
               "INFO": "#BFC8D5", "DEBUG": "#BFC8D5"}

    def highlightBlock(self, text):
        if match := LOG_HEADER.match(text):
            self.setFormat(0, match.start(1), QColor("#A4AEBE"))
            self.setFormat(match.start(1), len(match[1]), QColor(self._colors[match[1]]))


class LogsPage(QWidget):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.setObjectName("PageBody")
        self.ctx = ctx
        self._rows = []
        self._stamp = ""
        self._cleared = False
        self._build()
        self._timer = QTimer(self)
        self._timer.setInterval(2000)
        self._timer.timeout.connect(self.refresh)

    def _build(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)

        header = PageHeader("运行日志")
        self._auto = QCheckBox("每 2 秒刷新")
        self._auto.setCursor(Qt.PointingHandCursor)
        self._auto.setToolTip("每 2 秒检查一次，选中文字或向上滚动时暂缓刷新")
        self._auto.setChecked(True)
        self._auto.toggled.connect(self._toggle_auto)
        header.add_action(self._auto)
        open_btn = QPushButton("打开日志目录")
        open_btn.setObjectName("Secondary")
        open_btn.setToolTip(config.LOG_PATH)
        theme.set_button_icon(open_btn, "folder")
        open_btn.clicked.connect(lambda: open_path(config.LOG_DIR))
        header.add_action(open_btn)
        lay.addWidget(header)

        card = Card(margins=(16, 14, 16, 12), spacing=12)
        controls = QHBoxLayout()
        controls.setSpacing(10)
        self._search = QLineEdit()
        self._search.setAccessibleName("搜索日志")
        self._search.setPlaceholderText("搜索日志内容或源标识    Ctrl+F")
        self._search.setClearButtonEnabled(True)
        self._search.addAction(theme.make_nav_icon("search", 16), QLineEdit.LeadingPosition)
        controls.addWidget(self._search, 1)
        shortcut = QShortcut(QKeySequence.Find, self, context=Qt.WidgetWithChildrenShortcut)
        shortcut.activated.connect(self._search.setFocus)
        shortcut.activated.connect(self._search.selectAll)
        self._level = QComboBox()
        self._level.setAccessibleName("日志级别")
        self._level.addItem("全部级别", None)
        self._level.addItem("警告与错误", ["WARNING", "ERROR", "CRITICAL"])
        self._level.addItem("仅错误", ["ERROR", "CRITICAL"])
        self._level.addItem("仅警告", ["WARNING"])
        self._level.addItem("仅信息", ["INFO"])
        controls.addWidget(self._level)
        self._search.textChanged.connect(self._render)
        self._level.currentIndexChanged.connect(self._render)
        clear_btn = QPushButton("清空显示")
        clear_btn.setObjectName("Ghost")
        clear_btn.setCursor(Qt.PointingHandCursor)
        clear_btn.setToolTip("暂停刷新并清空显示，不改动日志文件")
        clear_btn.clicked.connect(self._clear_view)
        controls.addWidget(clear_btn)
        refresh_btn = QPushButton("刷新")
        refresh_btn.setObjectName("Secondary")
        theme.set_button_icon(refresh_btn, "refresh")
        refresh_btn.clicked.connect(self._jump_to_latest)
        controls.addWidget(refresh_btn)
        card.body.addLayout(controls)

        self._view = QPlainTextEdit()
        self._view.setObjectName("LogView")
        self._view.setAccessibleName("日志内容")
        self._view.setReadOnly(True)
        self._view.setLineWrapMode(QPlainTextEdit.NoWrap)
        self._highlight = _LogHighlighter(self._view.document())
        card.body.addWidget(self._view, 1)
        self._empty = EmptyState("暂无可显示的日志", "启动监听或运行体检后，可在这里查看运行记录。",
                                 icon="logs")
        card.body.addWidget(self._empty, 1)
        self._no_match = EmptyState("未找到匹配日志", "试试其他关键词，或调整日志级别。")
        self._no_match.add_button("重置筛选").clicked.connect(self._reset_filters)
        card.body.addWidget(self._no_match, 1)

        meta = QHBoxLayout()
        self._status = QLabel()
        self._status.setObjectName("Muted")
        meta.addWidget(self._status)
        meta.addStretch(1)
        self._latest = QPushButton("回到最新")
        self._latest.setObjectName("Link")
        self._latest.setCursor(Qt.PointingHandCursor)
        self._latest.clicked.connect(self._jump_to_latest)
        meta.addWidget(self._latest)
        card.body.addLayout(meta)
        self._view.selectionChanged.connect(self._update_status)
        self._view.verticalScrollBar().valueChanged.connect(self._update_status)
        lay.addWidget(card, 1)

    def showEvent(self, event):
        super().showEvent(event)
        if self._auto.isChecked():
            self._timer.start()
            self.refresh()

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def _toggle_auto(self, enabled):
        if enabled and self.isVisible():
            self._timer.start()
            self.refresh()
        else:
            self._timer.stop()
        self._update_status()

    def _clear_view(self):
        self._auto.setChecked(False)
        self._cleared = True
        self._rows = []
        self._render()

    def _reset_filters(self):
        self._search.clear()
        self._level.setCurrentIndex(0)
        self._search.setFocus()

    @staticmethod
    def _tail(path, lines=TAIL_LINES):
        try:
            with open(path, "rb") as f:
                f.seek(0, os.SEEK_END)
                size = f.tell()
                start = max(0, size - MAX_BYTES)
                f.seek(start)
                data = f.read()
        except OSError:
            return []
        text = data.decode("utf-8", errors="replace")
        rows = text.splitlines()
        if start > 0 and rows:
            rows = rows[1:]
        return rows[-lines:]

    def _reviewing(self):
        bar = self._view.verticalScrollBar()
        return self._view.textCursor().hasSelection() or bar.value() < bar.maximum()

    def _jump_to_latest(self):
        cursor = self._view.textCursor()
        cursor.clearSelection()
        self._view.setTextCursor(cursor)
        bar = self._view.verticalScrollBar()
        bar.setValue(bar.maximum())
        self.refresh()

    def refresh(self):
        # 正在选取文字或查看旧记录时，保留当前快照，避免尾部轮转造成跳行。
        if self._reviewing():
            return
        self._cleared = False
        self._rows = self._tail(config.LOG_PATH)
        try:
            mtime = os.path.getmtime(config.LOG_PATH)
            self._stamp = datetime.fromtimestamp(mtime).strftime("%H:%M:%S")
        except OSError:
            self._stamp = ""
        self._render()

    def _render(self):
        query = self._search.text().strip().casefold()
        rows = _filter_rows(self._rows, query, self._level.currentData())
        text = "\n".join(rows)
        self._view.setVisible(bool(text))
        self._empty.setVisible(not self._rows)
        self._no_match.setVisible(bool(self._rows) and not text)
        if text != self._view.toPlainText():
            horizontal = self._view.horizontalScrollBar()
            left = horizontal.value()
            self._view.setPlainText(text)
            bar = self._view.verticalScrollBar()
            bar.setValue(bar.maximum())
            horizontal.setValue(left)
        self._update_status()

    def _update_status(self):
        reviewing = self._reviewing()
        self._latest.setVisible(reviewing)
        if self._cleared:
            text = "自动刷新已暂停，原日志文件未改动。"
        elif not self._rows:
            text = ""
        else:
            shown = self._view.blockCount() if not self._view.document().isEmpty() else 0
            count = f"最近 {shown} 行" if shown == len(self._rows) else f"显示 {shown} / {len(self._rows)} 行"
            text = f"{count}  ·  更新于 {self._stamp or '—'}"
            if reviewing and self._auto.isChecked():
                text += "  ·  阅读中，暂缓刷新"
        self._status.setText(text)
        self._status.setToolTip(config.LOG_PATH)
