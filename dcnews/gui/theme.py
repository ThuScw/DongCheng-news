# -*- coding: utf-8 -*-
"""视觉主题：浅灰画布、白色内容区与东城朱红。"""
from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import (QColor, QFont, QIcon, QPainter, QPen, QPixmap)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication

BG = "#F5F6F8"
SURFACE = "#FFFFFF"
SURFACE_ALT = "#F7F8FA"
BORDER = "#E4E7EB"
BORDER_STRONG = "#D6DAE0"
TEXT = "#20252E"
TEXT_SOFT = "#454E5D"
MUTED = "#626C7B"
MUTED_LIGHT = "#717B89"
PRIMARY = "#B42333"
PRIMARY_HOVER = "#C62B3F"
PRIMARY_PRESSED = "#941525"
PRIMARY_SOFT = "#FCEDEF"
GOLD = "#CB924D"
GOLD_DEEP = "#94601E"
GOLD_SOFT = "#FEF3E3"
SUCCESS = "#14745D"
SUCCESS_SOFT = "#E6F6EF"
WARNING = "#B7791F"
WARNING_SOFT = "#FBF0DC"
DANGER = "#B42333"
DANGER_SOFT = "#FDEDEE"
ROW_LINE = "#EDF0F3"

UI_FONT = "Microsoft YaHei UI"
FALLBACK_FONTS = ["Microsoft YaHei", "Segoe UI", "PingFang SC"]
DISPLAY_FONT = "Microsoft YaHei UI"
NUMBER_FONT = "Segoe UI"
PATH_FONT = "Cascadia Mono"

# 徽章色调：tone -> (背景, 前景)
TONE = {
    "red": (PRIMARY_SOFT, PRIMARY),
    "blue": ("#EBF1FA", "#406694"),
    "gold": (GOLD_SOFT, GOLD_DEEP),
    "green": (SUCCESS_SOFT, SUCCESS),
    "gray": ("#F0F2F5", MUTED),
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
        background: @SURFACE@;
        border-right: 1px solid @BORDER@;
    }
    QLabel#BrandName {
        font-size: 17px;
        font-weight: 700;
    }
    QPushButton#NavButton {
        text-align: left;
        padding: 10px 14px;
        border-radius: 8px;
        border: 1px solid transparent;
        background: transparent;
        color: @TEXT_SOFT@;
        font-size: 14px;
    }
    QPushButton#NavButton:hover {
        background: @SURFACE_ALT@;
        color: @TEXT@;
    }
    QPushButton#NavButton:checked {
        background: @PRIMARY_SOFT@;
        color: @PRIMARY@;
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
    QSplitter::handle:hover {
        background: @BORDER@;
    }
    QLabel#PageTitle {
        font-size: 24px;
        font-weight: 700;
        color: @TEXT@;
    }
    QLabel#PageSubtitle, QLabel#Muted {
        font-size: 13px;
        color: @MUTED@;
    }
    QLabel#SectionTitle {
        font-size: 16px;
        font-weight: 600;
        color: @TEXT@;
    }
    QLabel#Faint {
        color: @MUTED_LIGHT@;
        font-size: 12px;
    }
    QLabel#StatLabel {
        color: @TEXT_SOFT@;
        font-size: 13px;
    }
    QLabel#StatValue {
        color: @TEXT@;
        font-family: "@NUMBER_FONT@", "@UI_FONT@";
        font-size: 30px;
        font-weight: 600;
    }
    QFrame#Card {
        background: @SURFACE@;
        border: 1px solid @BORDER@;
        border-radius: 9px;
    }
    QFrame#Notice {
        background: @SURFACE@;
        border: 1px solid @BORDER_STRONG@;
        border-radius: 7px;
    }
    QFrame#Divider {
        background: @BORDER@;
        border: none;
        max-height: 1px;
    }
    /* ---------- 按钮 ---------- */
    QPushButton {
        font-size: 13px;
        padding: 7px 13px;
        min-height: 20px;
        color: @TEXT_SOFT@;
        background: @SURFACE@;
        border: 1px solid @BORDER_STRONG@;
        border-radius: 7px;
    }
    QPushButton:hover {
        background: @SURFACE_ALT@;
        border-color: #AEB5C0;
        color: @TEXT@;
    }
    QPushButton:pressed {
        background: #ECEFF2;
    }
    QPushButton#Primary {
        background: @PRIMARY@;
        color: #FFFFFF;
        border-color: @PRIMARY@;
        padding: 7px 16px;
        font-weight: 600;
    }
    QPushButton#Primary:hover {
        background: @PRIMARY_HOVER@;
        border-color: @PRIMARY_HOVER@;
    }
    QPushButton#Primary:pressed {
        background: @PRIMARY_PRESSED@;
        border-color: @PRIMARY_PRESSED@;
    }
    QPushButton#Ghost, QPushButton#Link {
        background: transparent;
        border-color: transparent;
        padding: 5px 9px;
    }
    QPushButton#Ghost:hover, QPushButton#Link:hover {
        background: @PRIMARY_SOFT@;
        color: @PRIMARY@;
    }
    QPushButton#Mini {
        padding: 3px 10px;
        font-size: 12px;
        border-radius: 6px;
    }
    QPushButton#Link {
        color: @PRIMARY@;
        padding: 2px 5px;
    }
    QPushButton#SettingsRow {
        min-height: 50px;
        background: transparent;
        border: 1px solid transparent;
        padding: 0;
    }
    QPushButton#SettingsRow:hover, QPushButton#SettingsRow:focus {
        background: @SURFACE_ALT@;
    }
    QPushButton#SettingsRow:focus {
        border-color: @BORDER_STRONG@;
    }
    QPushButton#Toggle:checked {
        background: @PRIMARY_SOFT@;
        color: @PRIMARY@;
        border-color: #F0C4CA;
        font-weight: 600;
    }
    QPushButton:disabled, QPushButton#Ghost:disabled, QPushButton#Link:disabled {
        color: #929AA6;
        border-color: @BORDER@;
        background: #F4F5F7;
    }
    QPushButton#Primary:disabled {
        color: #FFFFFF;
        border-color: #C98A91;
        background: #C98A91;
    }
    QPushButton:focus, QPushButton#NavButton:focus, QPushButton#Ghost:focus,
    QPushButton#Link:focus, QPushButton#Toggle:focus {
        border-color: @PRIMARY@;
    }
    QPushButton#Primary:focus {
        border-color: @PRIMARY_PRESSED@;
    }
    QFrame#Segment {
        background: #F1F3F6;
        border-radius: 7px;
    }
    QPushButton#Range {
        font-size: 12px;
        padding: 2px 9px;
        background: transparent;
        border: 1px solid transparent;
        border-radius: 5px;
    }
    QPushButton#Range:hover {
        color: @PRIMARY@;
    }
    QPushButton#Range:checked {
        font-weight: 600;
        color: @PRIMARY@;
        background: white;
        border-color: @BORDER@;
    }
    QPushButton#Range:focus {
        border-color: @PRIMARY@;
    }
    /* ---------- 输入 ---------- */
    QLineEdit, QComboBox, QAbstractSpinBox {
        background: @SURFACE@;
        border: 1px solid @BORDER_STRONG@;
        border-radius: 6px;
        padding: 7px 10px;
        min-height: 20px;
        selection-background-color: @PRIMARY@;
        selection-color: #FFFFFF;
    }
    QLineEdit:focus, QComboBox:focus, QAbstractSpinBox:focus {
        border-color: @PRIMARY@;
    }
    QAbstractSpinBox > QLineEdit, QAbstractSpinBox > QLineEdit:focus {
        background: transparent;
        border: none;
        border-radius: 0;
        padding: 0;
        min-height: 0;
    }
    QComboBox::drop-down, QDateEdit::drop-down {
        border: none;
        width: 24px;
    }
    QComboBox::down-arrow, QDateEdit::down-arrow {
        image: url("@ASSET_DIR@/chevron.svg");
        width: 14px;
        height: 14px;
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
    QFrame#Card QTableView {
        border: none;
        border-radius: 0;
    }
    QHeaderView {
        background: @SURFACE_ALT@;
        border: none;
    }
    QHeaderView::section {
        background: transparent;
        color: @MUTED@;
        border: none;
        border-bottom: 1px solid @BORDER@;
        padding: 8px 12px;
        font-size: 12px;
        font-weight: 600;
    }
    QTableView::item {
        border-bottom: 1px solid @ROW_LINE@;
        padding: 0 10px;
    }
    QTableView::item:hover {
        background: @SURFACE_ALT@;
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
        background: #CBD0D8;
        border-radius: 5px;
        min-height: 30px;
    }
    QScrollBar::handle:vertical:hover {
        background: #AAB3BD;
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
        background: #CBD0D8;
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
    QPlainTextEdit#LogView {
        background: #202631;
        color: #ECF0F6;
        border: none;
        border-radius: 6px;
        padding: 10px;
        font-family: "@PATH_FONT@", "Consolas", monospace;
        font-size: 12px;
        selection-background-color: @PRIMARY@;
    }
    QProgressBar {
        background: #E8EBEF;
        border: none;
        border-radius: 4px;
        max-height: 8px;
        text-align: center;
    }
    QProgressBar::chunk {
        background: @PRIMARY@;
        border-radius: 4px;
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
        "@PATH_FONT@": PATH_FONT, "@ASSET_DIR@": ASSET_DIR.as_posix(),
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


# 图标共用 24 × 24 坐标，使用圆头描边，在高分屏上按设备像素比绘制。
_PATHS = {
    "dashboard": "M4 3h5q1 0 1 1v5q0 1-1 1H4q-1 0-1-1V4q0-1 1-1Z "
                 "M15 3h5q1 0 1 1v5q0 1-1 1h-5q-1 0-1-1V4q0-1 1-1Z "
                 "M4 14h5q1 0 1 1v5q0 1-1 1H4q-1 0-1-1v-5q0-1 1-1Z "
                 "M15 14h5q1 0 1 1v5q0 1-1 1h-5q-1 0-1-1v-5q0-1 1-1Z",
    "news": "M3 17V4h14v14a2 2 0 0 0 4 0V8h-4M3 17q0 3 3 3h13M7 8h6M7 12h6M7 16h3",
    "sources": "M3 6a9 3 0 1 0 18 0a9 3 0 1 0-18 0V18a9 3 0 0 0 18 0V6M3 12a9 3 0 0 0 18 0",
    "logs": "M5 4h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2Z "
            "M7 9l3 3-3 3m6 0h4",
    "settings": "M10 3l.5-1h3l1 2.3 2 .9 2.4-.9 2 2-1 2.4.9 2.1 1.2.4v3l-2 .9-.9 2.2.8 2-2 2-2.2-1-2 .7-.5 1H10l-.8-2-2-.9-2 .9-2-2 1-2-.9-2L2 13.5v-3l2-.8 1-2-1-2 2-2 2 .9 2-.9Z "
                "M15.5 12a3.5 3.5 0 1 0-7 0a3.5 3.5 0 1 0 7 0",
    "search": "M18 10.5a7.5 7.5 0 1 1-15 0a7.5 7.5 0 1 1 15 0ZM16 16l5 5",
    "download": "M12 3v12m-5-5 5 5 5-5M3 15v4q0 1 1 1h16q1 0 1-1v-4",
    "filter": "M3 5h18L14 13v6l-4 2v-8Z",
    "external": "M13 4h7v7M20 4l-10 10M10 5H5q-2 0-2 2v12q0 2 2 2h12q2 0 2-2v-5",
    "check": "M4 12l5 5L20 6",
    "reset": "M4 4v6h6M4 10a8.4 8.4 0 1 1 1 7",
    "copy": "M9 9h12v12H9zM15 5V3H3v12h2",
    "sparkles": "M10 5q1 7 8 8-7 1-8 8-1-7-8-8 7-1 8-8ZM19 2v6M16 5h6",
    "left": "M15 6l-6 6 6 6",
    "right": "M9 6l6 6-6 6",
    "pulse": "M2 12h5l3-9 4 18 3-9h5",
    "folder": "M3 7V5q0-1 1-1h6l2 3h8q1 0 1 1v11q0 1-1 1H4q-1 0-1-1V7ZM3 10h18",
    "refresh": "M3 10a9 9 0 0 1 15-4l3 3m0-6v6h-6M21 14a9 9 0 0 1-15 4l-3-3m0 6v-6h6",
    "play": "M6 4q0-1.6 1.5-.7L20 11q1.5 1 0 2L7.5 20.7Q6 21.6 6 20Z",
    "stop": "M5 5h14v14H5Z",
    "history": "M3 4v6h6M3 10a9 9 0 1 1 1 7M12 7v5l3 2",
    "calendar": "M4 5h16q1 0 1 1v14q0 1-1 1H4q-1 0-1-1V6q0-1 1-1ZM3 10h18M8 3v4m8-4v4M8 15h2m4 0h2",
    "trend": "M3 18l7-7 4 4 7-9m-6 0h6v6",
    "list": "M4 6h1m4 0h11M4 12h1m4 0h11M4 18h1m4 0h11",
    "globe": "M22 12a10 10 0 1 0-20 0a10 10 0 1 0 20 0ZM2 12h20M12 2q-8 10 0 20 8-10 0-20Z",
    "alert": "M21 12a9 9 0 1 0-18 0a9 9 0 1 0 18 0M12 7v6m0 3v.2",
    "clock": "M21 12a9 9 0 1 0-18 0a9 9 0 1 0 18 0M12 6v6l4 2",
    "arrow": "M3 12h17M14 6l6 6-6 6",
}


def icon_pixmap(name: str, size: int, color: str) -> QPixmap:
    fill = color if name in ("play", "stop") else "none"
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
           f'<path fill="{fill}" stroke="{color}" stroke-width="1.8" stroke-linecap="round" '
           f'stroke-linejoin="round" d="{_PATHS[name]}"/></svg>')
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    QSvgRenderer(svg.encode()).render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(2)
    return pixmap


def make_nav_icon(name: str, size: int = 20,
                  color: str = MUTED, active: str = PRIMARY) -> QIcon:
    icon = QIcon()
    icon.addPixmap(icon_pixmap(name, size, color), QIcon.Normal, QIcon.Off)
    icon.addPixmap(icon_pixmap(name, size, active), QIcon.Normal, QIcon.On)
    return icon


def set_button_icon(button, name, size=16):
    color = {"Primary": "#FFFFFF", "Link": PRIMARY}.get(button.objectName(), TEXT_SOFT)
    button.setIcon(QIcon(icon_pixmap(name, size, color)))
    button.setIconSize(QSize(size, size))
    button.setCursor(Qt.PointingHandCursor)
