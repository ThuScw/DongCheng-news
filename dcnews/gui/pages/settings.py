# -*- coding: utf-8 -*-
"""设置页：路径、抓取参数与关于信息。"""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QScrollArea, QSizePolicy,
                               QSpinBox, QVBoxLayout, QWidget)

from ... import __version__, config, llm_config, sources
from .. import GUI_VERSION
from ..app import open_path
from ..widgets import Card, InfoRow, PageHeader, SectionTitle
from .screening_settings import ScreeningSettingsDialog

class _PathRow(QWidget):
    """只读路径行：值可选中复制，过长时让出空间，按钮始终保持完整。"""

    def __init__(self, label, path, open_target, parent=None):
        super().__init__(parent)
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(12)
        name = QLabel(label)
        name.setObjectName("Muted")
        name.setFixedWidth(96)
        h.addWidget(name)
        value = QLineEdit(path)
        value.setObjectName("PathValue")
        value.setReadOnly(True)
        value.setCursorPosition(0)
        value.setToolTip(path)
        value.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        h.addWidget(value, 1)
        btn = QPushButton("打开")
        btn.setObjectName("Mini")
        btn.setCursor(Qt.PointingHandCursor)
        btn.setToolTip(f"在文件管理器中打开：{open_target}")
        btn.clicked.connect(lambda: open_path(open_target))
        h.addWidget(btn)


class SettingsPage(QWidget):
    screening_saved = Signal()

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.setObjectName("PageBody")
        self.ctx = ctx
        self._build()

    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(self)
        scroll.setObjectName("PageScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        outer.addWidget(scroll)

        body = QWidget()
        body.setObjectName("PageBody")
        scroll.setWidget(body)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 0, 6, 12)
        lay.setSpacing(16)

        lay.addWidget(PageHeader("设置", "本地数据位置与抓取参数"))
        lay.addWidget(self._build_paths_card())
        lay.addWidget(self._build_crawl_card())
        lay.addWidget(self._build_screening_card())
        lay.addWidget(self._build_about_card())
        lay.addStretch(1)

    def _build_paths_card(self):
        card = Card()
        card.body.addWidget(SectionTitle("数据位置"))
        rows = (
            ("主目录", config.HOME, config.HOME),
            ("数据库", config.DB_PATH, config.DATA_DIR),
            ("日志文件", config.LOG_PATH, config.LOG_DIR),
            ("导出目录", config.EXPORT_DIR, config.EXPORT_DIR),
        )
        for label, path, target in rows:
            card.body.addWidget(_PathRow(label, path, target))
        note = QLabel("可通过环境变量 DCNEW_HOME 指定其他数据目录，重启后生效。")
        note.setObjectName("Faint")
        note.setWordWrap(True)
        card.body.addWidget(note)
        return card

    def _build_screening_card(self):
        card = Card()
        row = QHBoxLayout()
        row.addWidget(SectionTitle("新闻筛查"))
        self._screening_status = QLabel()
        self._screening_status.setObjectName("Muted")
        self._screening_status.setTextFormat(Qt.PlainText)
        row.addWidget(self._screening_status, 1)
        button = QPushButton("配置模型")
        button.setObjectName("Secondary")
        button.clicked.connect(self._open_screening_settings)
        row.addWidget(button)
        card.body.addLayout(row)
        note = QLabel("启用后会后台补筛库内未校验的稿件，也会筛查后续抓取和补爬的新候选。")
        note.setObjectName("Faint")
        note.setWordWrap(True)
        card.body.addWidget(note)
        self.on_activated()
        return card

    def on_activated(self):
        try:
            settings = llm_config.load_settings()
            if settings.enabled:
                settings.endpoint()
                provider = llm_config.PROVIDERS[settings.provider].name
                status = f"已启用 · {provider} · {settings.model}"
            else:
                status = "未启用"
        except (OSError, ValueError):
            status = "配置需要检查"
        self._screening_status.setText(status)

    def _open_screening_settings(self):
        dialog = ScreeningSettingsDialog(self.ctx, self)
        if dialog.exec():
            self.on_activated()
            self.screening_saved.emit()

    def _build_crawl_card(self):
        card = Card()
        card.body.addWidget(SectionTitle("抓取设置"))
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(12)
        label = QLabel("轮询间隔")
        label.setObjectName("Muted")
        label.setFixedWidth(96)
        h.addWidget(label)
        self._spin = QSpinBox()
        self._spin.setRange(5, 120)
        self._spin.setSuffix(" 分钟")
        self._spin.setValue(self.ctx.interval_min())
        self._spin.setFixedWidth(120)
        self._spin.valueChanged.connect(self.ctx.set_interval_min)
        h.addWidget(self._spin)
        self._interval_hint = QLabel(
            "修改后对下一次启动的监听生效；当前监听不受影响。")
        self._interval_hint.setObjectName("Faint")
        self._interval_hint.setWordWrap(True)
        h.addWidget(self._interval_hint, 1)
        card.body.addWidget(row)

        info = InfoRow(
            "回溯上限",
            f"最多 {config.MAX_BACKFILL_DAYS} 天（防止日志丢失后无限回溯）")
        card.body.addWidget(info)
        info2 = InfoRow(
            "富化策略",
            "GNE 正文抽取；单篇最多 "
            f"{config.ENRICH_MAX_ATTEMPTS} 次尝试，失败不阻塞下一轮")
        card.body.addWidget(info2)
        return card

    def _build_about_card(self):
        card = Card()
        card.body.addWidget(SectionTitle("关于"))
        card.body.addWidget(InfoRow("界面版本", GUI_VERSION))
        card.body.addWidget(InfoRow("命令行版本", __version__))
        card.body.addWidget(InfoRow(
            "数据来源",
            f"{len(sources.ALL_SOURCES)} 个注册源，覆盖检索、列表与电子报"))
        card.body.addWidget(InfoRow(
            "技术栈", "PySide6 · Scrapling · GNE · SQLite · openpyxl"))
        note = QLabel("新闻库和报表保存在本机。启用筛查时，所选模型仅接收标题和首段正文。"
                      "请遵守来源网站的访问条款。")
        note.setObjectName("Faint")
        note.setWordWrap(True)
        card.body.addWidget(note)
        return card
