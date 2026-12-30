# -*- coding: utf-8 -*-
"""表格模型与状态徽章代理。"""
from PySide6.QtCore import QAbstractTableModel, QModelIndex, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QStyle, QStyledItemDelegate

from . import theme

PILL_ROLE = Qt.UserRole + 100

SOURCE_KIND = {"search": "检索", "list": "列表", "epaper": "电子报"}
LLM_STATUS = {None: ("未校验", "gray"), 1: ("已通过", "green"), 0: ("未通过", "danger")}


class NewsTableModel(QAbstractTableModel):
    HEADERS = ["日期", "媒体", "标题", "分类", "LLM 校验"]

    def __init__(self, rows=None, parent=None):
        super().__init__(parent)
        self._rows = list(rows or [])

    def set_rows(self, rows):
        self.beginResetModel()
        self._rows = list(rows or [])
        self.endResetModel()

    def row_at(self, row):
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return None

    def rows(self):
        return self._rows

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation != Qt.Horizontal:
            return None
        if role == Qt.DisplayRole:
            return self.HEADERS[section]
        if role == Qt.TextAlignmentRole:
            if section in (0, 3, 4):
                return int(Qt.AlignCenter)
            return int(Qt.AlignLeft | Qt.AlignVCenter)
        return None

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        r = self._rows[index.row()]
        col = index.column()
        if role == Qt.DisplayRole:
            if col == 0:
                return r.get("pub_date") or "未知"
            if col == 1:
                return r.get("media") or r.get("source_key") or "—"
            if col == 2:
                return r.get("title") or ""
            if col == 3:
                return r.get("category") or "综合"
            if col == 4:
                return LLM_STATUS[r.get("llm_decision")][0]
        if role == PILL_ROLE and col == 4:
            return LLM_STATUS[r.get("llm_decision")]
        if role == Qt.ToolTipRole:
            if col == 4 and r.get("llm_title_only"):
                return "未取得原文首段，本次仅根据标题校验。"
            if col == 2:
                return r.get("title") or ""
            if col == 1:
                return r.get("media") or ""
        if role == Qt.TextAlignmentRole:
            if col in (0, 3, 4):
                return int(Qt.AlignCenter)
            return int(Qt.AlignVCenter | Qt.AlignLeft)
        if role == Qt.ForegroundRole and col in (0, 3):
            return QColor(theme.MUTED)
        return None


class SourceTableModel(QAbstractTableModel):
    HEADERS = ["源标识", "媒体", "类型", "候选", "命中", "正文", "状态", "说明"]

    def __init__(self, rows=None, parent=None):
        super().__init__(parent)
        self._rows = list(rows or [])

    def set_rows(self, rows):
        self.beginResetModel()
        self._rows = list(rows or [])
        self.endResetModel()

    def row_at(self, row):
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return None

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation != Qt.Horizontal:
            return None
        if role == Qt.DisplayRole:
            return self.HEADERS[section]
        if role == Qt.TextAlignmentRole:
            if section in (2, 3, 4, 5, 6):
                return int(Qt.AlignCenter)
            return int(Qt.AlignLeft | Qt.AlignVCenter)
        return None

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        r = self._rows[index.row()]
        col = index.column()
        if role == Qt.DisplayRole:
            if col == 0:
                return r.get("key") or ""
            if col == 1:
                return r.get("media") or "—"
            if col == 2:
                return SOURCE_KIND.get(r.get("kind"), r.get("kind") or "—")
            if col == 3:
                count = r.get("count")
                if count is None or int(count) < 0:
                    return "—"
                return int(count)
            if col == 4:
                hits = r.get("hits")
                if hits is None or (r.get("error") and not r.get("partial")):
                    return "—"
                return int(hits)
            if col == 5:
                sampled = r.get("body_sampled", 0)
                return f"{r.get('body_readable', 0)}/{sampled}" if sampled else "—"
            if col == 6:
                return None
            if col == 7:
                err = r.get("error") or r.get("body_error")
                if err:
                    return err[:70]
                if r.get("count") is None:
                    return "尚未体检"
                return "—"
        if role in (PILL_ROLE, Qt.AccessibleTextRole) and col == 6:
            if role == Qt.AccessibleTextRole:
                return self.data(index, PILL_ROLE)[0]
            if r.get("partial"):
                return ("部分失败", "gold")
            if r.get("error"):
                return ("异常", "danger")
            if r.get("count") is None:
                return ("未体检", "gray")
            if int(r.get("count") or 0) <= 0:
                return ("无候选", "gray")
            sampled, readable = r.get("body_sampled", 0), r.get("body_readable", 0)
            if not sampled:
                return ("未抽样", "gray")
            if not readable and r.get("verified_clips"):
                return ("视频已核验", "green")
            if not readable:
                return ("正文未读", "danger")
            if readable < sampled:
                return ("部分可读", "gold")
            return ("正文可读", "green")
        if role == Qt.ToolTipRole:
            if col == 3 and r.get("undated_candidates") is not None:
                return f"当前配置入口返回的候选，其中 {r['undated_candidates']} 条日期待核实"
            if col == 5 and r.get("verified_clips"):
                return f"另有 {r['verified_clips']} 个样本核验到了视频发布页"
            if col == 7:
                return "\n".join(filter(None, (r.get("error"), r.get("body_error"))))
            if col == 0:
                return r.get("key") or ""
            if col == 1:
                return " · ".join(filter(None, (r.get("media"), r.get("key"))))
        if role == Qt.TextAlignmentRole:
            if col in (2, 3, 4, 5, 6):
                return int(Qt.AlignCenter)
            return int(Qt.AlignVCenter | Qt.AlignLeft)
        if role == Qt.ForegroundRole and col in (0, 2, 3, 4, 5, 7):
            return QColor(theme.MUTED)
        return None


class PillDelegate(QStyledItemDelegate):
    """常规结果直接显示文字，只在需要复查的异常项上绘制底色。"""

    def paint(self, painter: QPainter, option, index):
        pill = index.data(PILL_ROLE)
        if not pill:
            super().paint(painter, option, index)
            return
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        if option.state & QStyle.State_Selected:
            painter.fillRect(option.rect, QColor(theme.PRIMARY_SOFT))
        else:
            hover = option.state & QStyle.State_MouseOver
            painter.fillRect(option.rect, QColor(theme.SURFACE_ALT if hover else theme.SURFACE))
        painter.setPen(QColor(theme.ROW_LINE))
        y = option.rect.bottom()
        painter.drawLine(option.rect.left(), y, option.rect.right(), y)
        text, tone = pill
        bg, fg = theme.tone_colors(tone)
        warning = tone in ("danger", "gold")
        font = theme.ui_font(bold=warning)
        font.setPixelSize(12)
        painter.setFont(font)
        width = painter.fontMetrics().horizontalAdvance(text) + 18
        rect = QRectF(option.rect.center().x() - width / 2,
                      option.rect.center().y() - 11, width, 22)
        if warning:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(bg))
            painter.drawRoundedRect(rect, 4, 4)
        painter.setPen(QColor(fg if warning else theme.MUTED))
        painter.drawText(rect, Qt.AlignCenter, text)
        painter.restore()

    def sizeHint(self, option, index):
        return QSize(90, 40)
