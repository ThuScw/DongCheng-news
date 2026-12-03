# -*- coding: utf-8 -*-
"""新闻筛查服务与本机 .env 配置。"""
import os
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from dotenv import dotenv_values, set_key

from . import config


@dataclass(frozen=True)
class Provider:
    name: str
    key_name: str
    base_url: str
    model: str
    options: dict = field(default_factory=dict)


_NO_THINKING = {"thinking": {"type": "disabled"}}

PROVIDERS = {
    "deepseek": Provider("DeepSeek", "DEEPSEEK_API_KEY",
                         "https://api.deepseek.com", "deepseek-flash", _NO_THINKING),
    "qwen": Provider("阿里云百炼 · 千问", "DASHSCOPE_API_KEY",
                     "https://dashscope.aliyuncs.com/compatible-mode/v1",
                     "qwen-flash", {"enable_thinking": False}),
    "ark": Provider("火山方舟 · 豆包", "ARK_API_KEY",
                    "https://ark.cn-beijing.volces.com/api/v3",
                    "doubao-seed-2-1-lite-260915", _NO_THINKING),
    "zhipu": Provider("智谱 · GLM", "ZHIPUAI_API_KEY",
                      "https://open.bigmodel.cn/api/paas/v4", "glm-4.7-flash", _NO_THINKING),
    "kimi": Provider("月之暗面 · Kimi", "MOONSHOT_API_KEY",
                     "https://api.moonshot.cn/v1", "kimi-k3.1-pro",
                     {"reasoning_effort": "low", "max_tokens": 2048}),
    "baidu": Provider("百度千帆 · 文心", "QIANFAN_API_KEY",
                      "https://qianfan.baidubce.com/v2", "ernie-4.5-turbo-32k"),
    "tencent": Provider("腾讯云 TokenHub · 混元", "TOKENHUB_API_KEY",
                        "https://tokenhub.tencentmaas.com/v1", "hy4-flash"),
    "custom": Provider("自定义 OpenAI 兼容服务", "DCNEW_CUSTOM_API_KEY", "", ""),
}

DEFAULT_PROVIDER = "deepseek"
_CHAT_PATH = "/chat/completions"


@dataclass(frozen=True)
class ScreeningSettings:
    provider: str
    base_url: str
    model: str
    api_key: str = field(repr=False)
    enabled: bool = True

    def endpoint(self):
        if not self.api_key:
            raise ValueError("请填写 API Key。")
        if any(ord(char) < 33 or ord(char) > 126 for char in self.api_key):
            raise ValueError("API Key 含无效字符。")
        if not self.model:
            raise ValueError("请填写模型 ID。")
        try:
            url = urlsplit(self.base_url)
            host = url.hostname
            if url.port == 0:
                raise ValueError("Invalid port")
        except ValueError:
            raise ValueError("API 地址格式无效。") from None
        local = host in ("localhost", "127.0.0.1", "::1")
        if (not host or url.username is not None or url.password is not None
                or url.query or url.fragment or any(c.isspace() for c in self.base_url)
                or "\\" in self.base_url
                or (url.scheme != "https" and not (local and url.scheme == "http"))):
            raise ValueError("请填写 HTTPS API 地址，本机服务也可使用 HTTP。")
        base = self.base_url.rstrip("/")
        return base if base.endswith(_CHAT_PATH) else base + _CHAT_PATH


def dotenv_path():
    return Path(config.HOME) / ".env"


def load_settings(provider=None):
    path = dotenv_path()
    values = dotenv_values(path, encoding="utf-8-sig", interpolate=False) if path.is_file() else {}
    active = values.get("DCNEW_LLM_PROVIDER") or DEFAULT_PROVIDER
    provider = provider or active
    if provider not in PROVIDERS:
        raise ValueError(".env 中的模型厂商无法识别。")
    preset = PROVIDERS[provider]
    prefix = f"DCNEW_{provider.upper()}"
    api_key = (values.get(preset.key_name) or "").strip()
    enabled = values.get("DCNEW_LLM_ENABLED")
    return ScreeningSettings(
        provider=provider,
        base_url=(values.get(prefix + "_BASE_URL") or preset.base_url).strip(),
        model=(values.get(prefix + "_MODEL") or preset.model).strip(),
        api_key=api_key,
        enabled=enabled == "1" if enabled is not None else bool(api_key),
    )


def save_settings(settings):
    if settings.enabled:
        settings.endpoint()
    path = dotenv_path()
    try:
        previous = path.read_bytes()
    except FileNotFoundError:
        previous = b""
    prefix = f"DCNEW_{settings.provider.upper()}"
    values = {
        "DCNEW_LLM_PROVIDER": settings.provider,
        "DCNEW_LLM_ENABLED": "1" if settings.enabled else "0",
        PROVIDERS[settings.provider].key_name: settings.api_key,
        prefix + "_BASE_URL": settings.base_url,
        prefix + "_MODEL": settings.model,
    }
    # Update all fields together while retaining comments and other providers' keys.
    with TemporaryDirectory(prefix=".env.", dir=path.parent) as directory:
        staged = Path(directory) / ".env"
        staged.write_text(previous.decode("utf-8-sig"), encoding="utf-8")
        for name, value in values.items():
            set_key(staged, name, value, quote_mode="always")
        if os.name != "nt":
            staged.chmod(0o600)
        os.replace(staged, path)
