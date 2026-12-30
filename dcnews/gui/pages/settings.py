# -*- coding: utf-8 -*-
"""监听、筛查和数据文件夹。"""
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QSizePolicy, QSpinBox, QVBoxLayout, QWidget)

from ... import config, llm_config
from .. import GUI_VERSION, theme
from ..app import open_path
from ..widgets import Card, Divider, PageHeader, SectionTitle
from .screening_settings import ScreeningSettingsDialog


class _SettingsRow(QPushButton):
    """整行即按钮。文字与图标不截获鼠标，支持 Tab、空格和复制路径。"""

    def __init__(self, title, action, value="", folder=""):
        super().__init__()
        self.setObjectName("SettingsRow")
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(54)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setAccessibleName(f"{title}，{action}")
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 0, 12, 0)
        row.setSpacing(12)
        title_label = QLabel(title)
        title_label.setFixedWidth(94)
        row.addWidget(title_label)
        self._value = QLabel()
        self._value.setTextFormat(Qt.PlainText)
        self._value.setObjectName("Muted")
        self._value.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        row.addWidget(self._value, 1)
        self._action = QLabel(action)
        self._action.setObjectName("Muted")
        row.addWidget(self._action)
        icon = QLabel()
        icon.setFixedSize(18, 18)
        icon.setPixmap(theme.icon_pixmap("folder" if folder else "right", 17, theme.MUTED))
        row.addWidget(icon)
        for label in (title_label, self._value, self._action, icon):
            label.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.set_value(value)
        if folder:
            self._folder = folder
            self.clicked.connect(self._open)
            shortcut = QShortcut(QKeySequence.Copy, self, context=Qt.WidgetShortcut)
            shortcut.activated.connect(lambda: QApplication.clipboard().setText(self._text))
            self.setToolTip(f"{value}\nCtrl+C 复制路径")

    def _open(self):
        if not open_path(self._folder):
            self._value.setText("无法打开文件夹，请检查目录是否存在或可访问。")

    def set_value(self, text, *, error=False):
        self._text = text
        self.setAccessibleDescription(text)
        self.setToolTip(text)
        self._value.setStyleSheet(f"color: {theme.DANGER if error else theme.MUTED};")
        self._fit()

    def _fit(self):
        self._value.setText(self._value.fontMetrics().elidedText(
            self._text, Qt.ElideMiddle, self._value.width()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()


class SettingsPage(QWidget):
    screening_saved = Signal()

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.setObjectName("PageBody")
        self.ctx = ctx
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setObjectName("PageScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        outer.addWidget(scroll)
        body = QWidget()
        body.setObjectName("PageBody")
        scroll.setWidget(body)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)
        header = PageHeader("设置")
        version = QLabel(f"版本 {GUI_VERSION}")
        version.setObjectName("Muted")
        header.add_action(version)
        lay.addWidget(header)
        options = Card(margins=(10, 6, 10, 6), spacing=0)
        options.body.addLayout(self._build_interval())
        options.body.addWidget(Divider())
        self._screening = _SettingsRow("新闻筛查", "配置模型")
        self._screening.clicked.connect(self._open_screening_settings)
        options.body.addWidget(self._screening)
        lay.addWidget(options)
        lay.addWidget(SectionTitle("数据位置"))
        paths = Card(margins=(10, 4, 10, 4), spacing=0)
        for i, (label, path, folder) in enumerate((
            ("主目录", config.HOME, config.HOME),
            ("数据库", config.DB_PATH, config.DATA_DIR),
            ("日志文件", config.LOG_PATH, config.LOG_DIR),
            ("导出目录", config.EXPORT_DIR, config.EXPORT_DIR),
        )):
            if i:
                paths.body.addWidget(Divider())
            action = "打开所在文件夹" if path != folder else "打开文件夹"
            paths.body.addWidget(_SettingsRow(label, action, path, folder))
        lay.addWidget(paths)
        lay.addStretch(1)
        self.on_activated()

    def _build_interval(self):
        row = QHBoxLayout()
        row.setContentsMargins(12, 12, 12, 12)
        row.setSpacing(12)
        label = QLabel("抓取间隔")
        label.setFixedWidth(94)
        row.addWidget(label)
        note = QLabel("5 至 120 分钟，自动保存，下次启动监听时生效。")
        note.setObjectName("Muted")
        note.setWordWrap(True)
        row.addWidget(note, 1)
        self._spin = QSpinBox()
        self._spin.setAccessibleName("抓取间隔（分钟）")
        self._spin.setRange(5, 120)
        self._spin.setSuffix(" 分钟")
        self._spin.setValue(self.ctx.interval_min())
        # 只隐藏原生步进按钮，保留 Fusion 样式为输入文本计算的宽度。
        self._spin.setStyleSheet("QSpinBox::up-button, QSpinBox::down-button { width: 0; border: none; }")
        self._spin.setAlignment(Qt.AlignCenter)
        self._spin.setFixedWidth(90)
        self._spin.valueChanged.connect(self.ctx.set_interval_min)

        def step(text, action, name):
            button = QPushButton(text)
            button.setFixedSize(36, 36)
            button.setStyleSheet("padding: 0; font-size: 17px;")
            button.setAutoRepeat(True)
            button.setAccessibleName(name)
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(action)
            row.addWidget(button)
            return button

        minus = step("−", self._spin.stepDown, "减少一分钟")
        row.addWidget(self._spin)
        plus = step("+", self._spin.stepUp, "增加一分钟")

        def update_controls(value):
            minus.setEnabled(value > self._spin.minimum())
            plus.setEnabled(value < self._spin.maximum())

        self._spin.valueChanged.connect(update_controls)
        update_controls(self._spin.value())
        return row

    def on_activated(self):
        try:
            settings = llm_config.load_settings()
            if settings.enabled:
                settings.endpoint()
                provider = llm_config.PROVIDERS[settings.provider].name
                self._screening.set_value(f"关键词与模型 · {provider} · {settings.model}")
            else:
                self._screening.set_value("仅使用关键词")
        except (OSError, ValueError):
            self._screening.set_value("无法使用当前模型，请检查配置。", error=True)

    def _open_screening_settings(self):
        dialog = ScreeningSettingsDialog(self.ctx, self)
        if dialog.exec():
            self.on_activated()
            self.screening_saved.emit()
