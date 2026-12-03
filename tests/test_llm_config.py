import os
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from dcnews import llm_config, net, screening


def test_save_switch_and_reload_preserve_other_local_settings(dotenv_file):
    dotenv_file.write_text(
        "# 本地配置\nOTHER_SETTING='keep me'\nDEEPSEEK_API_KEY='test-existing'\n",
        encoding="utf-8",
    )
    env_state = {preset.key_name: os.environ.get(preset.key_name)
                 for preset in llm_config.PROVIDERS.values()}
    assert llm_config.load_settings().provider == "deepseek"
    settings = replace(llm_config.load_settings("qwen"), api_key="test-qwen",
                       base_url="https://workspace.example/compatible-mode/v1",
                       model="qwen-flash-custom", enabled=True)
    llm_config.save_settings(settings)

    assert llm_config.load_settings() == settings
    assert llm_config.load_settings("deepseek").api_key == "test-existing"
    assert "OTHER_SETTING='keep me'" in dotenv_file.read_text(encoding="utf-8")
    assert "# 本地配置" in dotenv_file.read_text(encoding="utf-8")
    assert "test-qwen" not in repr(settings)
    assert {name: os.environ.get(name) for name in env_state} == env_state

    llm_config.save_settings(replace(settings, enabled=False))
    assert screening.NewsScreening.configured() is None
    assert llm_config.load_settings().api_key == "test-qwen"


@pytest.mark.parametrize("provider", list(llm_config.PROVIDERS))
def test_each_provider_passes_the_selected_endpoint_model_and_key(
        provider, dotenv_file, monkeypatch):
    preset = llm_config.PROVIDERS[provider]
    settings = llm_config.ScreeningSettings(
        provider, preset.base_url or "https://compatible.example/v1/chat/completions",
        preset.model or "custom-model", "test-only-token-" + provider)
    llm_config.save_settings(settings)
    post = Mock(return_value=SimpleNamespace(
        status_code=200,
        json=lambda: {"choices": [{"finish_reason": "stop", "message": {"content": "0"}}]},
    ))
    monkeypatch.setattr(net, "get_session", lambda: SimpleNamespace(post=post))

    assert screening.NewsScreening.configured().classify("标题", "首段") == 0
    assert post.call_args.args == (settings.endpoint(),)
    assert post.call_args.kwargs["json"]["model"] == settings.model
    assert post.call_args.kwargs["headers"]["Authorization"] == "Bearer " + settings.api_key
    assert post.call_args.kwargs["allow_redirects"] is False
    for field, value in preset.options.items():
        assert post.call_args.kwargs["json"][field] == value


@pytest.mark.parametrize("base_url", [
    "http://provider.example/v1",
    "https://username:password@provider.example/v1",
    "https://provider.example/v1?key=example",
    "https://provider.example:wrong/v1",
])
def test_no_key_is_sent_to_invalid_endpoint(base_url, monkeypatch):
    settings = llm_config.ScreeningSettings("custom", base_url, "model", "test-only")
    session = Mock()
    monkeypatch.setattr(net, "get_session", session)
    with pytest.raises(screening.ScreeningUnavailable, match="API 地址"):
        screening.NewsScreening(settings).classify("标题", "首段")
    session.assert_not_called()


def test_gui_uses_the_same_dotenv_and_masks_the_key(dotenv_file, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    widgets = pytest.importorskip("PySide6.QtWidgets")
    from dcnews.gui.app import AppContext
    from dcnews.gui.pages.screening_settings import ScreeningSettingsDialog

    app = widgets.QApplication.instance() or widgets.QApplication([])
    context = AppContext()
    dialog = ScreeningSettingsDialog(context)
    assert dialog._provider.count() == len(llm_config.PROVIDERS)
    assert dialog._key.echoMode() == widgets.QLineEdit.Password
    dialog._provider.setCurrentIndex(dialog._provider.findData("ark"))
    assert dialog._base_url.text() == llm_config.PROVIDERS["ark"].base_url
    dialog._key.setText("gui-test-token")
    dialog._enabled.setChecked(True)
    dialog._save.click()
    app.processEvents()
    assert llm_config.load_settings().provider == "ark"
    assert llm_config.load_settings().api_key == "gui-test-token"
    dialog.deleteLater()
