# -*- coding: utf-8 -*-
"""运行日志页：尾部读取、自动刷新与目录入口。"""
import logging
import os
from datetime import datetime

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QPlainTextEdit,
                               QPushButton, QVBoxLayout, QWidget)

from ... import config
from ..app import open_path
from ..widgets import Card, PageHeader

logger = logging.getLogger("dcnews.gui")

TAIL_LINES = 500
MAX_BYTES = 400_000


class LogsPage(QWidget):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.setObjectName("PageBody")
        self.ctx = ctx
        self._build()
        self._timer = QTimer(self)
        self._timer.setInterval(2000)
        self._timer.timeout.connect(self.refresh)
        if self._auto.isChecked():
            self._timer.start()
        self.refresh()

    def _build(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)

        header = PageHeader("运行日志", config.LOG_PATH)
        self._auto = QPushButton("自动刷新（2 秒）")
        self._auto.setObjectName("Toggle")
        self._auto.setCheckable(True)
        self._auto.setChecked(True)
        self._auto.toggled.connect(self._toggle_auto)
        header.add_action(self._auto)
        open_btn = QPushButton("打开日志目录")
        open_btn.setObjectName("Secondary")
        open_btn.clicked.connect(lambda: open_path(config.LOG_DIR))
        header.add_action(open_btn)
        clear_btn = QPushButton("清空视图")
        clear_btn.setObjectName("Ghost")
        clear_btn.clicked.connect(self._clear_view)
        header.add_action(clear_btn)
        lay.addWidget(header)

        card = Card(margins=(14, 12, 14, 14), spacing=8)
        meta = QHBoxLayout()
        self._status = QLabel("")
        self._status.setObjectName("Muted")
        meta.addWidget(self._status)
        meta.addStretch(1)
        hint = QLabel("只读取末尾内容，不会修改日志文件")
        hint.setObjectName("Faint")
        meta.addWidget(hint)
        card.body.addLayout(meta)

        self._view = QPlainTextEdit()
        self._view.setObjectName("LogView")
        self._view.setReadOnly(True)
        self._view.setLineWrapMode(QPlainTextEdit.NoWrap)
        self._view.setMaximumBlockCount(5000)
        self._view.setPlaceholderText("暂无日志内容。")
        card.body.addWidget(self._view, 1)
        lay.addWidget(card, 1)

    def on_activated(self):
        self.refresh()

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
        else:
            self._timer.stop()

    def _clear_view(self):
        self._view.clear()
        self._status.setText("视图已清空，日志文件未改动")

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

    def refresh(self):
        rows = self._tail(config.LOG_PATH)
        bar = self._view.verticalScrollBar()
        at_bottom = bar.value() >= bar.maximum() - 4
        self._view.setPlainText("\n".join(rows))
        if at_bottom:
            bar.setValue(bar.maximum())
        stamp = ""
        try:
            mtime = os.path.getmtime(config.LOG_PATH)
            stamp = datetime.fromtimestamp(mtime).strftime("%H:%M:%S")
        except OSError:
            pass
        if rows:
            self._status.setText(
                f"显示末尾 {len(rows)} 行 · 最后更新 {stamp or '—'}")
        else:
            self._status.setText("日志文件为空或尚未生成")
