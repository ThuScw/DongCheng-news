# -*- coding: utf-8 -*-
"""通用界面组件：页头、卡片、统计卡、状态、徽章、趋势图、空状态。"""
from datetime import datetime
from math import ceil

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import (QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton,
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

    def __init__(self, title, subtitle="", parent=None):
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)
        left = QVBoxLayout()
        left.setSpacing(2)
        t = QLabel(title)
        t.setObjectName("PageTitle")
        left.addWidget(t)
        self.subtitle = QLabel(subtitle)
        self.subtitle.setObjectName("PageSubtitle")
        self.subtitle.setVisible(bool(subtitle))
        left.addWidget(self.subtitle)
        row.addLayout(left)
        row.addStretch(1)
        self.actions = QHBoxLayout()
        self.actions.setSpacing(8)
        row.addLayout(self.actions)

    def add_action(self, widget):
        if isinstance(widget, QPushButton):
            widget.setCursor(Qt.PointingHandCursor)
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


class StatsStrip(QWidget):
    """紧凑数字栏，值变化时各项宽度不变。"""

    def __init__(self, items, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self._entries = {}
        for key, label in items:
            col = QVBoxLayout()
            col.setSpacing(0)
            name = QLabel(label)
            name.setObjectName("StatLabel")
            col.addWidget(name)
            value = QLabel("—")
            value.setObjectName("StatValue")
            value.setAccessibleName(label)
            col.addWidget(value)
            row.addLayout(col, 1)
            self._entries[key] = value

    def set_value(self, key, value):
        self._entries[key].setText(str(value))


class StatusPill(QFrame):
    def __init__(self, text="未运行", parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self._dot = QLabel()
        self._dot.setFixedSize(9, 9)
        lay.addWidget(self._dot)
        self._text = QLabel(text)
        lay.addWidget(self._text)
        self.set_state(False, text)

    def set_state(self, running, text=None):
        if text is not None:
            self._text.setText(text)
        dot = theme.SUCCESS if running else "#98A1AE"
        fg = theme.TEXT_SOFT
        self._dot.setStyleSheet(f"background: {dot}; border-radius: 4px;")
        self._text.setStyleSheet(f"font-size: 13px; font-weight: 600; color: {fg};")


class Badge(QLabel):
    def __init__(self, text="", tone="gray", parent=None):
        super().__init__(text, parent)
        self.setAlignment(Qt.AlignCenter)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.set_tone(tone)

    def set_tone(self, tone):
        bg, fg = theme.tone_colors(tone)
        if tone in ("danger", "gold"):
            self.setStyleSheet(
                f"background: {bg}; color: {fg}; border-radius: 4px; "
                f"padding: 2px 7px; font-size: 12px; font-weight: 600;")
        else:
            self.setStyleSheet(f"background: transparent; color: {theme.MUTED}; font-size: 13px;")


class EmptyState(QWidget):
    """使用统一的空状态图标，保留可操作的提示。"""

    def __init__(self, title="暂无数据", desc="", parent=None, icon="search"):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(6)
        lay.addStretch(1)
        glyph = QLabel()
        glyph.setAlignment(Qt.AlignCenter)
        glyph.setFixedSize(44, 44)
        glyph.setStyleSheet(f"background: {theme.SURFACE_ALT}; border-radius: 14px;")
        glyph.setPixmap(theme.icon_pixmap(icon, 24, theme.MUTED))
        lay.addWidget(glyph, 0, Qt.AlignHCenter)
        t = QLabel(title)
        t.setAlignment(Qt.AlignCenter)
        t.setStyleSheet("font-size: 14px; font-weight: 600;")
        lay.addWidget(t)
        if desc:
            d = QLabel(desc)
            d.setAlignment(Qt.AlignCenter)
            d.setWordWrap(True)
            d.setObjectName("Muted")
            lay.addWidget(d)
        self.buttons = QHBoxLayout()
        self.buttons.setAlignment(Qt.AlignHCenter)
        lay.addLayout(self.buttons)
        lay.addStretch(1)

    def add_button(self, text, kind="Secondary"):
        btn = QPushButton(text)
        btn.setObjectName(kind)
        btn.setCursor(Qt.PointingHandCursor)
        self.buttons.addWidget(btn)
        return btn


class TrendRange(QFrame):
    """互斥选项直接暴露两个日期范围。"""

    currentIndexChanged = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Segment")
        self.setAccessibleName("发稿量统计范围")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(3, 3, 3, 3)
        layout.setSpacing(1)
        self._group = QButtonGroup(self)
        self._days = (7, 30)
        for index, days in enumerate(self._days):
            button = QPushButton(f"近 {days} 天")
            button.setObjectName("Range")
            button.setCheckable(True)
            button.setFixedWidth(67)
            button.setCursor(Qt.PointingHandCursor)
            self._group.addButton(button, index)
            layout.addWidget(button)
        self.setCurrentIndex(0)
        self._group.idToggled.connect(self._changed)

    def _changed(self, index, checked):
        if checked:
            self.currentIndexChanged.emit(index)

    def setCurrentIndex(self, index):
        self._group.button(index).setChecked(True)

    def currentData(self):
        return self._days[self._group.checkedId()]


class TrendChart(QWidget):
    """以零为基线的每日发稿量。支持鼠标及方向键选择日期。"""

    day_clicked = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._data = []
        self._active = None
        self.setMinimumHeight(134)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName("发稿趋势，左右键选择日期，回车查看当日新闻")

    def _plot(self):
        return QRectF(33, 21, max(1, self.width() - 39), self.height() - 50)

    def _index_at(self, pos):
        plot = self._plot()
        if (self._data and plot.left() <= pos.x() < plot.right()
                and plot.top() - 16 <= pos.y() <= plot.bottom() + 24):
            return int((pos.x() - plot.left()) * len(self._data) / plot.width())
        return None

    def set_data(self, data):
        self._data = data or []
        self._active = None
        self.setAccessibleDescription("，".join(
            f"{d['full']} {d['count']} 条" for d in self._data))
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        font = theme.ui_font()
        font.setPixelSize(12)
        p.setFont(font)
        plot = self._plot()
        left, base_y = plot.left(), plot.bottom()
        peak = max((d["count"] for d in self._data), default=0)
        # 每一档刻度取整，避免小数据量出现重复或小数刻度。
        unit = 10 ** max(0, len(str(ceil(peak / 4))) - 1)
        step = next(x * unit for x in (1, 2, 3, 4, 5, 6, 8, 10) if 4 * x * unit >= peak)
        for i in range(5 if peak else 1):
            y = round(base_y - plot.height() * i / 4)
            p.setPen(QColor(theme.MUTED))
            p.drawText(QRectF(0, y - 10, left - 10, 20),
                       Qt.AlignRight | Qt.AlignVCenter, str(i * step))
            pen = QPen(QColor(theme.BORDER), 1)
            if i:
                pen.setDashPattern([4, 4])
            p.setPen(pen)
            p.drawLine(int(left), y, int(plot.right()), y)
        if not peak:
            p.setPen(QColor(theme.MUTED))
            p.drawText(plot, Qt.AlignCenter, "所选时段暂无发稿")
        n = len(self._data)
        slot = plot.width() / max(1, n)
        width = min(36.0, slot * 0.56)
        label_w = p.fontMetrics().horizontalAdvance("00/00") + 8
        stride = max(1, ceil(label_w / slot))
        for i, d in enumerate(self._data):
            x = left + slot * (i + 0.5)
            active = self._active == i
            today = i == n - 1
            if active:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(180, 35, 51, 16))
                p.drawRoundedRect(QRectF(x - slot / 2 + 1, 0, slot - 2, base_y), 6, 6)
            if d["count"]:
                h = max(2, plot.height() * d["count"] / (4 * step))
                y = base_y - h
                gradient = QLinearGradient(0, y, 0, base_y)
                gradient.setColorAt(0, QColor(theme.PRIMARY if active or today else "#D96367"))
                gradient.setColorAt(1, QColor("#D84B55" if active or today else "#ECA1A0"))
                p.setPen(Qt.NoPen)
                p.setBrush(gradient)
                radius = min(5, h / 2, width / 3)
                p.drawRoundedRect(QRectF(x - width / 2, y, width, h), radius, radius)
                p.drawRect(QRectF(x - width / 2, base_y - radius, width, radius))
                font.setBold(True)
                p.setFont(font)
                p.setPen(QColor(theme.PRIMARY if today or active else theme.TEXT_SOFT))
                count = str(d["count"])
                if (n <= 7 or active or today) and p.fontMetrics().horizontalAdvance(count) + 3 <= slot:
                    p.drawText(QRectF(x - slot / 2, y - 21, slot, 18), Qt.AlignCenter, count)
            if (n - 1 - i) % stride == 0:
                font.setBold(today or active)
                p.setFont(font)
                p.setPen(QColor(theme.PRIMARY if today or active else theme.MUTED))
                xx = min(max(0, x - label_w / 2), self.width() - label_w)
                label = "今天" if today else d["label"].replace("-", "/")
                p.drawText(QRectF(xx, base_y + 7, label_w, 20), Qt.AlignCenter, label)
        p.end()

    def _highlight(self, index):
        self._active = index
        if index is not None:
            day = self._data[index]
            plot = self._plot()
            x = plot.left() + (index + 0.5) * plot.width() / len(self._data)
            pos = self.mapToGlobal(plot.topLeft().toPoint())
            pos.setX(pos.x() + round(x - plot.left()))
            QToolTip.showText(pos, f"{day['full']}  ·  {day['count']} 条", self)
        else:
            QToolTip.hideText()
        self.update()

    def mouseMoveEvent(self, event):
        index = self._index_at(event.position())
        self.setCursor(Qt.PointingHandCursor if index is not None else Qt.ArrowCursor)
        if self._active != index:
            self._highlight(index)
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self._highlight(None)
        super().leaveEvent(event)

    def focusInEvent(self, event):
        if event.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason) and self._data:
            self._highlight(len(self._data) - 1)
        super().focusInEvent(event)

    def focusOutEvent(self, event):
        self._highlight(None)
        super().focusOutEvent(event)

    def keyPressEvent(self, event):
        if self._data:
            index = self._active if self._active is not None else len(self._data) - 1
            if event.key() in (Qt.Key_Left, Qt.Key_Right):
                change = 1 if event.key() == Qt.Key_Right else -1
                self._highlight(max(0, min(index + change, len(self._data) - 1)))
                return
            if event.key() in (Qt.Key_Enter, Qt.Key_Return, Qt.Key_Space):
                self.day_clicked.emit(self._data[index]["full"])
                return
        super().keyPressEvent(event)

    def mouseReleaseEvent(self, event):
        index = self._index_at(event.position())
        if event.button() == Qt.LeftButton and index is not None:
            self.day_clicked.emit(self._data[index]["full"])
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
    "Badge", "Card", "Divider", "EmptyState", "PageHeader",
    "SectionTitle", "StatsStrip", "StatusPill", "TrendChart", "TrendRange",
    "format_count", "parse_dt",
]
