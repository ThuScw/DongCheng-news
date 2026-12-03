# -*- coding: utf-8 -*-
"""视觉主题：暖白底 + 东城红金。"""
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import (QColor, QFont, QIcon, QPainter, QPen, QPixmap)
from PySide6.QtWidgets import QApplication

BG = "#F7F4EF"
SURFACE = "#FFFFFF"
SURFACE_ALT = "#FBF9F5"
BORDER = "#E6DED2"
BORDER_STRONG = "#DDD2C3"
TEXT = "#2B2622"
TEXT_SOFT = "#5C554D"
MUTED = "#7A7268"
MUTED_LIGHT = "#9A9187"
PRIMARY = "#8B1E2D"
PRIMARY_HOVER = "#A32638"
PRIMARY_PRESSED = "#741723"
PRIMARY_SOFT = "#F3E4E6"
GOLD = "#C9A35B"
GOLD_DEEP = "#8A6520"
GOLD_SOFT = "#F7EEDC"
SUCCESS = "#2F7D5B"
SUCCESS_SOFT = "#E4F2EA"
WARNING = "#B7791F"
WARNING_SOFT = "#FBF0DC"
DANGER = "#B23A3A"
DANGER_SOFT = "#F8E5E5"
ROW_LINE = "#F1EBE2"

UI_FONT = "Microsoft YaHei UI"
FALLBACK_FONTS = ["Microsoft YaHei", "Segoe UI", "PingFang SC"]
DISPLAY_FONT = "STZhongsong"
NUMBER_FONT = "Bahnschrift"
PATH_FONT = "Cascadia Mono"

# 徽章色调：tone -> (背景, 前景)
TONE = {
    "red": (PRIMARY_SOFT, PRIMARY),
    "gold": (GOLD_SOFT, GOLD_DEEP),
    "green": (SUCCESS_SOFT, SUCCESS),
    "gray": ("#F0ECE5", MUTED),
    "danger": (DANGER_SOFT, DANGER),
}


def tone_colors(tone: str) -> tuple:
    return TONE.get(tone, TONE["gray"])


def ui_font(size: int = 10, bold: bool = False) -> QFont:
    font = QFont(UI_FONT)
    font.setPointSize(size)
    font.setBold(bold)
    font.setStyleStrategy(QFont.PreferAntialias)
    return font


def number_font(pixel_size: int = 30, bold: bool = True) -> QFont:
    font = QFont(NUMBER_FONT)
    font.setPixelSize(pixel_size)
    font.setBold(bold)
    return font


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    app.setFont(ui_font(10))
    app.setStyleSheet(_build_qss())


def _build_qss() -> str:
    qss = """
    QWidget {
        color: @TEXT@;
        font-family: "@UI_FONT@";
        font-size: 13px;
    }
    QMainWindow, QWidget#Root, QDialog {
        background: @BG@;
    }
    QToolTip {
        background: @TEXT@;
        color: #FFFFFF;
        border: none;
        padding: 6px 9px;
        border-radius: 5px;
        font-size: 12px;
    }
    /* ---------- 侧边栏 ---------- */
    QFrame#Sidebar {
        background: @SURFACE_ALT@;
        border-right: 1px solid @BORDER@;
    }
    QLabel#BrandName {
        font-family: "@DISPLAY_FONT@", "SimSun";
        font-size: 17px;
        color: @TEXT@;
    }
    QLabel#BrandSub {
        font-size: 10px;
        color: @MUTED_LIGHT@;
    }
    QFrame#MastheadGold {
        background: @GOLD@;
        border: none;
    }
    QFrame#MastheadLine {
        background: @BORDER_STRONG@;
        border: none;
    }
    QPushButton#NavButton {
        text-align: left;
        padding: 9px 12px 9px 14px;
        border: none;
        border-left: 2px solid transparent;
        background: transparent;
        color: @TEXT_SOFT@;
        font-size: 13px;
    }
    QPushButton#NavButton:hover {
        background: #F3EDE4;
        color: @TEXT@;
    }
    QPushButton#NavButton:checked {
        background: transparent;
        color: @PRIMARY@;
        border-left: 2px solid @PRIMARY@;
        font-weight: 600;
    }
    QLabel#SideStatus {
        font-size: 12px;
        color: @MUTED@;
    }
    /* ---------- 页面 ---------- */
    QScrollArea#PageScroll {
        background: transparent;
        border: none;
    }
    QScrollArea#PageScroll > QWidget > QWidget {
        background: transparent;
    }
    QWidget#PageBody {
        background: transparent;
    }
    QSplitter::handle {
        background: transparent;
    }
    QLabel#PageEyebrow {
        color: @MUTED_LIGHT@;
        font-size: 11px;
    }
    QLabel#PageTitle {
        font-family: "@DISPLAY_FONT@", "SimSun";
        font-size: 25px;
        color: @TEXT@;
    }
    QLabel#PageSubtitle {
        font-size: 12px;
        color: @MUTED@;
    }
    QLabel#SectionTitle {
        font-size: 13px;
        font-weight: 600;
        color: @TEXT@;
    }
    QLabel#Muted {
        color: @MUTED@;
        font-size: 12px;
    }
    QLabel#Faint {
        color: @MUTED_LIGHT@;
        font-size: 11px;
    }
    QLabel#CardLabel {
        color: @MUTED@;
        font-size: 12px;
    }
    QLabel#CardValue {
        color: @TEXT@;
        font-family: "@NUMBER_FONT@", "@UI_FONT@";
        font-size: 30px;
        font-weight: 700;
    }
    QLabel#CardHint {
        color: @MUTED_LIGHT@;
        font-size: 11px;
    }
    QLabel#StatLabel {
        color: @MUTED@;
        font-size: 11px;
    }
    QLabel#StatValue {
        color: @TEXT@;
        font-family: "@NUMBER_FONT@", "@UI_FONT@";
        font-size: 28px;
        font-weight: 600;
    }
    QLabel#StatHint {
        color: @MUTED_LIGHT@;
        font-size: 11px;
    }
    QFrame#StatDivider {
        background: @BORDER@;
        border: none;
    }
    QFrame#Card {
        background: @SURFACE@;
        border: 1px solid @BORDER@;
        border-radius: 8px;
    }
    QFrame#CardFlat {
        background: @SURFACE_ALT@;
        border: 1px solid @BORDER@;
        border-radius: 6px;
    }
    QFrame#Divider {
        background: @BORDER@;
        border: none;
        max-height: 1px;
    }
    /* ---------- 按钮 ---------- */
    QPushButton {
        font-size: 13px;
    }
    QPushButton#Primary {
        background: @PRIMARY@;
        color: #FFFFFF;
        border: none;
        border-radius: 6px;
        padding: 8px 18px;
        font-weight: 600;
    }
    QPushButton#Primary:hover {
        background: @PRIMARY_HOVER@;
    }
    QPushButton#Primary:pressed {
        background: @PRIMARY_PRESSED@;
    }
    QPushButton#Primary:disabled {
        background: #D8C6C8;
        color: #FFFFFF;
    }
    QPushButton#Secondary {
        background: @SURFACE@;
        color: @PRIMARY@;
        border: 1px solid #DCC9C4;
        border-radius: 6px;
        padding: 8px 16px;
        font-weight: 600;
    }
    QPushButton#Secondary:hover {
        background: #FBF3F3;
        border-color: @PRIMARY@;
    }
    QPushButton#Secondary:disabled {
        color: @MUTED_LIGHT@;
        border-color: @BORDER@;
    }
    QPushButton#Ghost {
        background: transparent;
        color: @TEXT_SOFT@;
        border: none;
        border-radius: 6px;
        padding: 6px 10px;
    }
    QPushButton#Ghost:hover {
        background: #F1EBE2;
    }
    QPushButton#Ghost:disabled {
        color: @MUTED_LIGHT@;
    }
    QPushButton#Mini {
        background: transparent;
        color: @TEXT_SOFT@;
        border: 1px solid @BORDER_STRONG@;
        border-radius: 4px;
        padding: 3px 12px;
        font-size: 12px;
    }
    QPushButton#Mini:hover {
        border-color: @PRIMARY@;
        color: @PRIMARY@;
        background: @SURFACE@;
    }
    QPushButton#Link {
        background: transparent;
        color: @PRIMARY@;
        border: none;
        padding: 2px 4px;
        font-size: 12px;
    }
    QPushButton#Link:hover {
        text-decoration: underline;
    }
    QPushButton#Toggle {
        background: @SURFACE@;
        color: @TEXT_SOFT@;
        border: 1px solid @BORDER_STRONG@;
        border-radius: 6px;
        padding: 7px 14px;
        font-size: 12px;
    }
    QPushButton#Toggle:hover {
        border-color: @GOLD@;
    }
    QPushButton#Toggle:checked {
        background: @PRIMARY_SOFT@;
        color: @PRIMARY@;
        border-color: #DCC9C4;
        font-weight: 600;
    }
    /* ---------- 输入 ---------- */
    QLineEdit, QComboBox, QDateEdit, QSpinBox {
        background: @SURFACE@;
        border: 1px solid @BORDER_STRONG@;
        border-radius: 6px;
        padding: 6px 10px;
        min-height: 20px;
        selection-background-color: @PRIMARY@;
        selection-color: #FFFFFF;
    }
    QLineEdit#PathValue {
        background: transparent;
        border: none;
        padding: 0;
        min-height: 18px;
        color: @TEXT_SOFT@;
        font-family: "@PATH_FONT@", "Consolas", monospace;
        font-size: 12px;
    }
    QLineEdit#PathValue:focus {
        border: none;
        color: @TEXT@;
    }
    QLineEdit:focus, QComboBox:focus, QDateEdit:focus, QSpinBox:focus {
        border-color: @GOLD@;
    }
    QComboBox::drop-down, QDateEdit::drop-down {
        border: none;
        width: 22px;
    }
    QComboBox QAbstractItemView {
        background: @SURFACE@;
        border: 1px solid @BORDER_STRONG@;
        border-radius: 6px;
        padding: 4px;
        selection-background-color: @PRIMARY_SOFT@;
        selection-color: @PRIMARY@;
        outline: none;
    }
    QSpinBox::up-button, QSpinBox::down-button {
        width: 16px;
        border: none;
        background: transparent;
    }
    /* ---------- 表格 ---------- */
    QTableView {
        background: @SURFACE@;
        border: 1px solid @BORDER@;
        border-radius: 8px;
        gridline-color: transparent;
        selection-background-color: @PRIMARY_SOFT@;
        selection-color: @TEXT@;
        outline: none;
    }
    QHeaderView {
        background: @SURFACE_ALT@;
        border: none;
    }
    QHeaderView::section {
        background: transparent;
        color: @MUTED@;
        border: none;
        border-bottom: 1px solid @BORDER_STRONG@;
        padding: 8px 10px;
        font-size: 11px;
        font-weight: 600;
    }
    QTableView::item {
        border-bottom: 1px solid @ROW_LINE@;
        padding: 0 10px;
    }
    QTableView::item:selected {
        background: @PRIMARY_SOFT@;
        color: @TEXT@;
    }
    QTableCornerButton::section {
        background: @SURFACE_ALT@;
        border: none;
    }
    /* ---------- 滚动条 ---------- */
    QScrollBar:vertical {
        background: transparent;
        width: 10px;
        margin: 2px;
    }
    QScrollBar::handle:vertical {
        background: #D8CDBE;
        border-radius: 5px;
        min-height: 30px;
    }
    QScrollBar::handle:vertical:hover {
        background: @GOLD@;
    }
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
        height: 0;
    }
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
        background: transparent;
    }
    QScrollBar:horizontal {
        background: transparent;
        height: 10px;
        margin: 2px;
    }
    QScrollBar::handle:horizontal {
        background: #D8CDBE;
        border-radius: 5px;
        min-width: 30px;
    }
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
        width: 0;
    }
    /* ---------- 其他 ---------- */
    QStatusBar {
        background: @SURFACE_ALT@;
        border-top: 1px solid @BORDER@;
        color: @MUTED@;
        font-size: 11px;
    }
    QStatusBar::item {
        border: none;
    }
    QMenu {
        background: @SURFACE@;
        border: 1px solid @BORDER@;
        border-radius: 6px;
        padding: 6px;
    }
    QMenu::item {
        padding: 7px 24px 7px 18px;
        border-radius: 5px;
    }
    QMenu::item:selected {
        background: @PRIMARY_SOFT@;
        color: @PRIMARY@;
    }
    QMenu::separator {
        height: 1px;
        background: @BORDER@;
        margin: 5px 8px;
    }
    QCheckBox {
        spacing: 8px;
        color: @TEXT_SOFT@;
    }
    QCheckBox::indicator {
        width: 16px;
        height: 16px;
        border: 1px solid @BORDER_STRONG@;
        border-radius: 4px;
        background: @SURFACE@;
    }
    QCheckBox::indicator:checked {
        background: @PRIMARY@;
        border-color: @PRIMARY@;
    }
    QPlainTextEdit#LogView {
        background: #2A2521;
        color: #E8E1D6;
        border: none;
        border-radius: 6px;
        padding: 10px;
        font-family: "@PATH_FONT@", "Consolas", monospace;
        font-size: 12px;
        selection-background-color: @PRIMARY@;
    }
    QProgressBar {
        background: #EFE8DE;
        border: none;
        border-radius: 4px;
        max-height: 8px;
        text-align: center;
    }
    QProgressBar::chunk {
        background: @PRIMARY@;
        border-radius: 4px;
    }
    QLabel[tone="red"] {
        color: @PRIMARY@;
        background: @PRIMARY_SOFT@;
    }
    QLabel[tone="gold"] {
        color: @GOLD_DEEP@;
        background: @GOLD_SOFT@;
    }
    QLabel[tone="green"] {
        color: @SUCCESS@;
        background: @SUCCESS_SOFT@;
    }
    QLabel[tone="gray"] {
        color: @MUTED@;
        background: #F0ECE5;
    }
    QLabel[tone="danger"] {
        color: @DANGER@;
        background: @DANGER_SOFT@;
    }
    """
    replacements = {
        "@BG@": BG, "@SURFACE@": SURFACE, "@SURFACE_ALT@": SURFACE_ALT,
        "@BORDER_STRONG@": BORDER_STRONG, "@BORDER@": BORDER,
        "@TEXT_SOFT@": TEXT_SOFT, "@TEXT@": TEXT, "@MUTED_LIGHT@": MUTED_LIGHT,
        "@MUTED@": MUTED, "@PRIMARY_PRESSED@": PRIMARY_PRESSED,
        "@PRIMARY_HOVER@": PRIMARY_HOVER, "@PRIMARY_SOFT@": PRIMARY_SOFT,
        "@PRIMARY@": PRIMARY, "@GOLD_DEEP@": GOLD_DEEP, "@GOLD_SOFT@": GOLD_SOFT,
        "@GOLD@": GOLD, "@SUCCESS_SOFT@": SUCCESS_SOFT, "@SUCCESS@": SUCCESS,
        "@WARNING_SOFT@": WARNING_SOFT, "@WARNING@": WARNING,
        "@DANGER_SOFT@": DANGER_SOFT, "@DANGER@": DANGER,
        "@ROW_LINE@": ROW_LINE, "@UI_FONT@": UI_FONT,
        "@DISPLAY_FONT@": DISPLAY_FONT, "@NUMBER_FONT@": NUMBER_FONT,
        "@PATH_FONT@": PATH_FONT,
    }
    for key, value in replacements.items():
        qss = qss.replace(key, value)
    return qss


ASSET_DIR = Path(__file__).resolve().parent / "assets"
_LOGO_CACHE = {}
_APP_ICON = None


def logo_mark(size: int) -> QPixmap:
    """透明底的天坛标记，等比缩放到 size 以内。"""
    cached = _LOGO_CACHE.get(size)
    if cached is not None:
        return cached
    source = QPixmap(str(ASSET_DIR / "logo_mark.png"))
    if source.isNull():
        return QPixmap()
    scaled = source.scaled(size, size, Qt.KeepAspectRatio,
                           Qt.SmoothTransformation)
    _LOGO_CACHE[size] = scaled
    return scaled


def logo_label_pixmap(size: int, ratio: float = 2.0) -> QPixmap:
    """高分屏下清晰显示的侧栏品牌标记。"""
    pm = logo_mark(int(size * ratio))
    if not pm.isNull():
        pm.setDevicePixelRatio(ratio)
    return pm


def make_app_icon(size: int = 256) -> QIcon:
    """奶白圆角底 + 天坛红标，打包多档尺寸供任务栏与托盘使用。"""
    global _APP_ICON
    if _APP_ICON is not None:
        return _APP_ICON
    master = max(256, size)
    pm = QPixmap(master, master)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    inset = master * 0.045
    p.setPen(QPen(QColor("#EADFCE"), max(1.0, master * 0.006)))
    p.setBrush(QColor("#FFFCF6"))
    p.drawRoundedRect(
        QRectF(inset, inset, master - inset * 2, master - inset * 2),
        master * 0.21, master * 0.21)
    mark = logo_mark(int(master * 0.7))
    if not mark.isNull():
        p.drawPixmap(int((master - mark.width()) / 2),
                     int((master - mark.height()) / 2 + master * 0.012),
                     mark)
    else:
        p.setPen(QPen(QColor(GOLD), master * 0.02))
        for i in range(3):
            y = master * (0.42 + i * 0.1)
            p.drawLine(int(master * 0.3), int(y),
                       int(master * 0.7), int(y))
    p.end()
    icon = QIcon()
    for s in (16, 20, 24, 32, 40, 48, 64, 128):
        icon.addPixmap(pm.scaled(s, s, Qt.KeepAspectRatio,
                                 Qt.SmoothTransformation))
    icon.addPixmap(pm)
    _APP_ICON = icon
    return icon


def make_nav_icon(name: str, size: int = 20,
                  color: str = MUTED, active: str = PRIMARY) -> QIcon:
    """绘制导航图标，提供未选中/选中两种状态。"""
    icon = QIcon()
    icon.addPixmap(_draw_nav(name, size, color), QIcon.Normal, QIcon.Off)
    icon.addPixmap(_draw_nav(name, size, active), QIcon.Normal, QIcon.On)
    icon.addPixmap(_draw_nav(name, size, active), QIcon.Active, QIcon.On)
    return icon


def _draw_nav(name: str, size: int, color: str) -> QPixmap:
    scale = 2
    pm = QPixmap(size * scale, size * scale)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(scale, scale)
    pen = QPen(QColor(color))
    pen.setWidthF(1.6)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    s = size
    if name == "dashboard":
        for x in (2.5, 10.5):
            for y in (2.5, 10.5):
                p.drawRoundedRect(QRectF(x, y, 7, 7), 1.6, 1.6)
    elif name == "news":
        p.drawRoundedRect(QRectF(3, 2, s - 6, s - 4), 2, 2)
        p.drawLine(6, 7, s - 6, 7)
        p.drawLine(6, 10.5, s - 6, 10.5)
        p.drawLine(6, 14, s - 8, 14)
    elif name == "sources":
        for y in (4, 10, 16):
            p.drawEllipse(QRectF(2.5, y - 1.5, 3, 3))
            p.drawLine(8, y, s - 3, y)
    elif name == "logs":
        p.drawRoundedRect(QRectF(2.5, 3, s - 5, s - 6), 2, 2)
        p.drawLine(6, 7.5, 9, 10)
        p.drawLine(9, 10, 6, 12.5)
        p.drawLine(11, 12.5, 14.5, 12.5)
    elif name == "settings":
        p.drawEllipse(QRectF(7, 7, 6, 6))
        import math
        for i in range(8):
            angle = math.radians(i * 45)
            x1 = s / 2 + math.cos(angle) * 6.2
            y1 = s / 2 + math.sin(angle) * 6.2
            x2 = s / 2 + math.cos(angle) * 8.2
            y2 = s / 2 + math.sin(angle) * 8.2
            p.drawLine(QRectF(x1, y1, 0, 0).topLeft(),
                       QRectF(x2, y2, 0, 0).topLeft())
    pm.setDevicePixelRatio(scale)
    p.end()
    return pm
