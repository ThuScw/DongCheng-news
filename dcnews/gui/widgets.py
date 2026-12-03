# -*- coding: utf-8 -*-
"""通用界面组件：页头、卡片、统计卡、状态、徽章、趋势图、空状态。"""
from datetime import datetime
from math import ceil

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton,
                               QSizePolicy, QToolTip, QVBoxLayout, QWidget)

from . import theme


class Card(QFrame):
    """白底圆角卡片，内容放进 body。"""

    def __init__(self, parent=None, margins=(18, 16, 18, 16), spacing=10):
        super().__init__(parent)
        self.setObjectName("Card")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(*margins)
        self.body.setSpacing(spacing)


class PageHeader(QWidget):
    """页面标题 + 说明 + 右侧操作区。"""

    def __init__(self, title, subtitle="", eyebrow="", parent=None):
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)
        left = QVBoxLayout()
        left.setSpacing(2)
        self.eyebrow = QLabel(eyebrow)
        self.eyebrow.setObjectName("PageEyebrow")
        self.eyebrow.setVisible(bool(eyebrow))
        left.addWidget(self.eyebrow)
        t = QLabel(title)
        t.setObjectName("PageTitle")
        left.addWidget(t)
        if subtitle:
            s = QLabel(subtitle)
            s.setObjectName("PageSubtitle")
            left.addWidget(s)
        row.addLayout(left)
        row.addStretch(1)
        self.actions = QHBoxLayout()
        self.actions.setSpacing(8)
        row.addLayout(self.actions)

    def add_action(self, widget):
        self.actions.addWidget(widget)
        return widget


class SectionTitle(QLabel):
    def __init__(self, text, parent=None):
        super().__init__(text, parent)
        self.setObjectName("SectionTitle")


class Divider(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Divider")
        self.setFixedHeight(1)


class StatsStrip(QFrame):
    """单卡横排统计条：细竖线分隔，避免四张浮动卡片的拼贴感。

    items: [(key, label, tone)]，tone 为 None 或 theme.TONE 的键。
    """

    def __init__(self, items, parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        row = QHBoxLayout(self)
        row.setContentsMargins(6, 15, 6, 15)
        row.setSpacing(0)
        self._entries = {}
        for index, (key, label, tone) in enumerate(items):
            if index:
                divider = QFrame()
                divider.setObjectName("StatDivider")
                divider.setFixedWidth(1)
                row.addWidget(divider)
            col = QVBoxLayout()
            col.setContentsMargins(20, 0, 20, 0)
            col.setSpacing(3)
            name = QLabel(label)
            name.setObjectName("StatLabel")
            col.addWidget(name)
            value = QLabel("—")
            value.setObjectName("StatValue")
            col.addWidget(value)
            hint = QLabel("")
            hint.setObjectName("StatHint")
            col.addWidget(hint)
            row.addLayout(col, 1)
            self._entries[key] = (
                value, hint,
                theme.tone_colors(tone)[1] if tone else None)

    def set_value(self, key, value, hint=""):
        entry = self._entries.get(key)
        if entry is None:
            return
        label, hint_label, tone = entry
        text = str(value)
        label.setText(text)
        label.setStyleSheet(
            f"color: {tone};" if tone and text not in ("", "—") else "")
        hint_label.setText(hint)


class StatusPill(QFrame):
    """小方点 + 状态文字。"""

    def __init__(self, text="未运行", parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 3, 10, 3)
        lay.setSpacing(6)
        self._dot = QLabel()
        self._dot.setFixedSize(7, 7)
        lay.addWidget(self._dot)
        self._text = QLabel(text)
        lay.addWidget(self._text)
        self.set_state(False, text)

    def set_state(self, running, text=None):
        if text is not None:
            self._text.setText(text)
        if running:
            bg, fg = theme.SUCCESS_SOFT, theme.SUCCESS
            dot = theme.SUCCESS
        else:
            bg, fg = "#F0ECE5", theme.MUTED
            dot = theme.MUTED_LIGHT
        self.setStyleSheet(
            f"StatusPill {{ background: {bg}; border-radius: 5px; }}")
        self._dot.setStyleSheet(
            f"background: {dot}; border-radius: 2px;")
        self._text.setStyleSheet(
            f"font-size: 12px; font-weight: 600; color: {fg};")


class Badge(QLabel):
    def __init__(self, text="", tone="gray", parent=None):
        super().__init__(text, parent)
        self.setAlignment(Qt.AlignCenter)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.set_tone(tone)

    def set_tone(self, tone):
        bg, fg = theme.tone_colors(tone)
        if tone == "gray":
            self.setStyleSheet(
                f"background: transparent; color: {fg}; "
                f"border: 1px solid {theme.BORDER_STRONG}; border-radius: 4px; "
                f"padding: 1px 8px; font-size: 11px;")
            return
        self.setStyleSheet(
            f"background: {bg}; color: {fg}; border-radius: 4px; "
            f"padding: 2px 8px; font-size: 11px; font-weight: 600;")


class InfoRow(QWidget):
    """设置页的“标签 - 值”行。"""

    def __init__(self, label, value="", parent=None):
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(16)
        self._label = QLabel(label)
        self._label.setObjectName("Muted")
        self._label.setFixedWidth(96)
        row.addWidget(self._label)
        self._value = QLabel(value)
        self._value.setWordWrap(True)
        self._value.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._value.setStyleSheet(f"color: {theme.TEXT_SOFT};")
        row.addWidget(self._value, 1)

    def set_value(self, value):
        self._value.setText(value or "—")


class EmptyState(QWidget):
    """空状态：短金线 + 标题 + 说明 + 可选按钮。"""

    def __init__(self, title="暂无数据", desc="", parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 24, 20, 24)
        lay.setSpacing(8)
        lay.addStretch(1)
        rule = QFrame()
        rule.setFixedSize(28, 2)
        rule.setStyleSheet(f"background: {theme.GOLD}; border: none;")
        lay.addWidget(rule, 0, Qt.AlignHCenter)
        t = QLabel(title)
        t.setAlignment(Qt.AlignCenter)
        t.setStyleSheet(
            f"color: {theme.TEXT}; font-family: '{theme.DISPLAY_FONT}'; "
            f"font-size: 15px;")
        lay.addWidget(t)
        if desc:
            d = QLabel(desc)
            d.setAlignment(Qt.AlignCenter)
            d.setWordWrap(True)
            d.setObjectName("Muted")
            lay.addWidget(d)
        self.buttons = QHBoxLayout()
        self.buttons.setSpacing(8)
        holder = QWidget()
        holder.setLayout(self.buttons)
        self.buttons.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(holder, 0, Qt.AlignHCenter)
        lay.addStretch(1)

    def add_button(self, text, kind="Secondary"):
        btn = QPushButton(text)
        btn.setObjectName(kind)
        self.buttons.addWidget(btn)
        return btn


class TrendChart(QWidget):
    """近 N 天发稿量柱状图（自绘，无额外依赖）。"""

    day_clicked = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._data = []
        self.setMinimumHeight(150)
        self.setMouseTracking(True)

    def _plot(self):
        return QRectF(8, 22, max(1, self.width() - 16), self.height() - 48)

    def _day_at(self, pos):
        plot = self._plot()
        if self._data and plot.left() <= pos.x() < plot.right():
            index = int((pos.x() - plot.left()) * len(self._data) / plot.width())
            return self._data[index]
        return None

    def set_data(self, data):
        """data: [{"label": "10-20", "count": 3, "full": "2026-10-20"}]"""
        self._data = data or []
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor("transparent"))
        if not self._data:
            p.setPen(QColor(theme.MUTED_LIGHT))
            p.setFont(theme.ui_font(10))
            p.drawText(self.rect(), Qt.AlignCenter, "暂无趋势数据")
            return
        plot = self._plot()
        left, right = plot.left(), plot.right()
        chart_h = plot.height()
        max_v = max(1, max(d["count"] for d in self._data))
        base_y = plot.bottom()
        # 一条中位虚线 + 实线基线，避免网格喧宾夺主
        grid_pen = QPen(QColor(theme.BORDER))
        grid_pen.setWidthF(1)
        grid_pen.setStyle(Qt.DashLine)
        p.setPen(grid_pen)
        mid_y = plot.center().y()
        p.drawLine(int(left), int(mid_y), int(right), int(mid_y))
        p.setPen(QPen(QColor(theme.BORDER_STRONG), 1))
        p.drawLine(int(left), int(base_y), int(right), int(base_y))
        # 柱
        n = len(self._data)
        slot = plot.width() / n
        bar_w = min(20.0, slot * 0.55)
        label_font = theme.ui_font(9)
        count_font = theme.ui_font(9)
        count_font.setBold(True)
        p.setFont(label_font)
        label_width = p.fontMetrics().horizontalAdvance("00-00") + 6
        label_step = max(1, ceil(label_width / slot))
        for i, d in enumerate(self._data):
            cx = left + slot * i + slot / 2
            bh = max(2.0, chart_h * d["count"] / max_v)
            rect = QRectF(cx - bar_w / 2, base_y - bh, bar_w, bh)
            color = QColor(theme.GOLD if i == n - 1 else theme.PRIMARY)
            if d["count"] == 0:
                color = QColor(theme.BORDER_STRONG)
            p.setPen(Qt.NoPen)
            p.setBrush(color)
            p.drawRoundedRect(rect, 2, 2)
            if d["count"]:
                p.setPen(QColor(theme.MUTED))
                p.setFont(count_font)
                count = str(d["count"])
                if p.fontMetrics().horizontalAdvance(count) + 2 <= slot:
                    p.drawText(QRectF(cx - slot / 2, rect.top() - 18, slot, 16),
                               Qt.AlignCenter, count)
            if (n - 1 - i) % label_step == 0:
                p.setPen(QColor(theme.MUTED_LIGHT))
                p.setFont(label_font)
                x = min(max(0, cx - label_width / 2), self.width() - label_width)
                p.drawText(QRectF(x, base_y + 6, label_width, 18), Qt.AlignCenter, d["label"])

    def mouseMoveEvent(self, event):
        if day := self._day_at(event.position()):
            self.setCursor(Qt.PointingHandCursor)
            QToolTip.showText(event.globalPosition().toPoint(),
                              f"{day['full']}：{day['count']} 条", self)
        else:
            self.unsetCursor()
            QToolTip.hideText()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and (day := self._day_at(event.position())):
            self.day_clicked.emit(day["full"])
        super().mouseReleaseEvent(event)


def format_count(n) -> str:
    try:
        return f"{int(n):,}"
    except (TypeError, ValueError):
        return "—"


def parse_dt(text):
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt)
        except (TypeError, ValueError):
            continue
    return None


__all__ = [
    "Badge", "Card", "Divider", "EmptyState", "InfoRow", "PageHeader",
    "SectionTitle", "StatsStrip", "StatusPill", "TrendChart",
    "format_count", "parse_dt",
]
