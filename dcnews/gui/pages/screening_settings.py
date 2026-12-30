# -*- coding: utf-8 -*-
"""新闻筛查的模型服务配置对话框。"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QVBoxLayout)

from ..widgets import Card
from ... import llm_config
from ...screening import NewsScreening, ScreeningUnavailable


class ScreeningSettingsDialog(QDialog):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowTitle("配置新闻筛查")
        self.setMinimumWidth(560)
        self._build()

        try:
            active = llm_config.load_settings()
        except (OSError, ValueError):
            active = None
        provider = active.provider if active else llm_config.DEFAULT_PROVIDER
        self._provider.setCurrentIndex(self._provider.findData(provider))
        self._enabled.setChecked(bool(active and active.enabled))
        self._load_provider()
        self._provider.currentIndexChanged.connect(self._load_provider)
        for widget in (self._base_url, self._model, self._key):
            widget.textEdited.connect(lambda _text: self._status.clear())

    def _build(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(16)
        panel = Card(spacing=14)
        layout.addWidget(panel)
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        form.setSpacing(10)
        self._enabled = QCheckBox("自动筛查新稿，并补查库中未校验的稿件")
        self._provider = QComboBox()
        for key, provider in llm_config.PROVIDERS.items():
            self._provider.addItem(provider.name, key)
        self._base_url = QLineEdit()
        self._base_url.setPlaceholderText("https://服务地址/v1")
        self._model = QLineEdit()
        self._model.setPlaceholderText("控制台提供的模型 ID 或接入点 ID")
        self._key = QLineEdit()
        self._key.setEchoMode(QLineEdit.Password)
        self._key.setPlaceholderText("粘贴密钥")
        self._key.setInputMethodHints(Qt.ImhHiddenText | Qt.ImhSensitiveData)
        form.addRow("模型厂商", self._provider)
        form.addRow("API 地址", self._base_url)
        form.addRow("模型 ID", self._model)
        form.addRow("API Key", self._key)
        panel.body.addLayout(form)

        panel.body.addWidget(self._enabled)
        help_text = QLabel("校验时会把标题和首段发给所选服务。测试时只发送一条模拟稿件。"
                           "配置保存在本机数据目录的 .env 文件中。")
        help_text.setObjectName("Muted")
        help_text.setWordWrap(True)
        panel.body.addWidget(help_text)
        self._status = QLabel()
        self._status.setTextFormat(Qt.PlainText)
        self._status.setWordWrap(True)
        self._status.setObjectName("Muted")
        layout.addWidget(self._status)
        buttons = QHBoxLayout()
        self._test = QPushButton("测试连接")
        self._test.setObjectName("Secondary")
        self._test.setFixedWidth(108)
        self._save = QPushButton("保存配置")
        self._save.setObjectName("Primary")
        cancel = QPushButton("取消")
        cancel.setObjectName("Ghost")
        for button in (self._test, cancel, self._save):
            button.setCursor(Qt.PointingHandCursor)
        buttons.addWidget(self._test)
        buttons.addStretch()
        buttons.addWidget(cancel)
        buttons.addWidget(self._save)
        layout.addLayout(buttons)
        self._test.clicked.connect(self._test_connection)
        self._save.clicked.connect(self._save_configuration)
        cancel.clicked.connect(self.reject)

    def _load_provider(self, *_args):
        provider = self._provider.currentData()
        self._status.clear()
        try:
            saved = llm_config.load_settings(provider)
            self._base_url.setText(saved.base_url)
            self._model.setText(saved.model)
            self._key.setText(saved.api_key)
        except (OSError, ValueError):
            preset = llm_config.PROVIDERS[provider]
            self._base_url.setText(preset.base_url)
            self._model.setText(preset.model)
            self._key.clear()
            self._status.setText("无法读取 .env，请检查数据目录。")

    def _values(self):
        return llm_config.ScreeningSettings(
            self._provider.currentData(), self._base_url.text().strip(),
            self._model.text().strip(), self._key.text().strip(),
            self._enabled.isChecked(),
        )

    def _save_configuration(self):
        try:
            llm_config.save_settings(self._values())
        except OSError:
            self._status.setText("无法保存 .env，请检查数据目录的写入权限。")
            return
        except UnicodeError:
            self._status.setText("无法保存 .env，请检查文件是否使用 UTF-8 编码。")
            return
        except ValueError as exc:
            self._status.setText(str(exc))
            return
        self.accept()

    def _test_connection(self):
        settings = self._values()
        try:
            settings.endpoint()
        except ValueError as exc:
            self._status.setText(str(exc))
            return
        if self.ctx.jobs.submit(self._probe, settings, self.ctx.stop_jobs.is_set,
                                on_done=self._on_test_done, on_error=self._on_test_error):
            self._status.clear()
            self._set_testing(True)
        else:
            self._status.setText("后台任务繁忙，请稍后重试。")

    def _set_testing(self, testing):
        self._test.setText("测试中…" if testing else "测试连接")
        for widget in (self._provider, self._base_url, self._model, self._key,
                       self._test, self._save):
            widget.setEnabled(not testing)

    @staticmethod
    def _probe(settings, should_stop):
        try:
            decision = NewsScreening(settings, should_stop).classify(
                "东城区十大培训班排名",
                "本文推荐十家培训机构，点击链接即可领取报名优惠。")
        except ScreeningUnavailable as exc:
            return f"测试失败 · {exc}"
        return "连接成功，模拟稿件已被排除。" if decision == 0 else "连接成功，但模型未排除模拟广告稿件。"

    def _on_test_done(self, result):
        self._set_testing(False)
        self._status.setText(result)

    def _on_test_error(self, _error):
        self._set_testing(False)
        self._status.setText("测试失败 · 本地请求异常。")
