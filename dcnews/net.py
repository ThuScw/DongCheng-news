# -*- coding: utf-8 -*-
"""网络层：基于 Scrapling 的页面抓取 + requests 的 JSON API。

Scrapling 为核心抓取引擎（https://github.com/D4Vinci/Scrapling），
其自适应选择器可在页面结构微调时保持解析稳定。
"""
import json
import logging
import sys
import threading
import time
import random
from contextlib import contextmanager
from urllib.parse import urlsplit

import requests
from curl_cffi import CurlECode, CurlError, CurlOpt, ffi
from curl_cffi.requests import Session as CurlSession
from scrapling import Fetcher
from scrapling.engines.toolbelt.custom import Response

from . import config

log = logging.getLogger("dcnews")
# Scrapling 会给每次抓取失败单独写日志，最终结果由 _request 统一记录。
logging.getLogger("scrapling").setLevel(logging.CRITICAL)
logging.getLogger("curl_cffi").setLevel(logging.ERROR)

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")

_local = threading.local()

# 中新社北京分社的正文和频道采用 GBK 标准的中文编码。
_HTML_ENCODINGS = {"www.bj.chinanews.com.cn": "gb18030"}
_CA_ERRORS = (CurlECode.PEER_FAILED_VERIFICATION, CurlECode.SSL_CACERT_BADFILE)
_CURLSSLOPT_NATIVE_CA = 1 << 4


@contextmanager
def source_requests(should_stop=None):
    """Collect final request outcomes for one adapter invocation."""
    previous = getattr(_local, "source_requests", None)
    status = {"ok": 0, "errors": [], "should_stop": should_stop}
    _local.source_requests = status
    try:
        yield status
    finally:
        _local.source_requests = previous


def request_cancelled():
    status = getattr(_local, "source_requests", None)
    stop = status["should_stop"] if status else None
    return bool(stop and stop())


def record_request(error=None, *, replace_success=False):
    status = getattr(_local, "source_requests", None)
    if status is not None:
        if error:
            status["errors"].append(str(error))
            if replace_success:
                status["ok"] = max(0, status["ok"] - 1)
        else:
            status["ok"] += 1


def request_error_count():
    status = getattr(_local, "source_requests", None)
    return len(status["errors"]) if status else 0


def _request_failure(exc):
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        status = exc.response.status_code
        return f"HTTP {status}", status in (408, 425) or status >= 500
    if isinstance(exc, CurlError):
        message = {
            CurlECode.PEER_FAILED_VERIFICATION: "TLS 证书验证失败",
            CurlECode.SSL_CACERT_BADFILE: "无法读取 TLS CA 证书文件",
            CurlECode.OPERATION_TIMEDOUT: "连接或读取超时",
            CurlECode.COULDNT_CONNECT: "连接失败",
            CurlECode.COULDNT_RESOLVE_HOST: "域名解析失败",
        }.get(exc.code, f"网络请求失败（curl {exc.code}）")
        return message, exc.code not in _CA_ERRORS
    if isinstance(exc, requests.exceptions.SSLError):
        return "TLS 证书验证失败", False
    if isinstance(exc, requests.Timeout):
        return "连接或读取超时", True
    return type(exc).__name__, True


def _request(url, operation, retries):
    for attempt in range(retries + 1):
        if request_cancelled():
            return None
        try:
            result = operation()
        except Exception as exc:
            message, retry = _request_failure(exc)
            if not retry or attempt == retries:
                target = urlsplit(url)
                error = f"{message}：{target.hostname or ''}{target.path or '/'}"
                record_request(error)
                log.debug("抓取请求失败：%s", error)
                return None
            if not request_cancelled():
                time.sleep(1 + random.random())
        else:
            record_request()
            return result


def get_fetcher() -> Fetcher:
    """每线程一个 Fetcher，并发探测不共享连接或会话状态。"""
    fetcher = getattr(_local, "fetcher", None)
    if fetcher is None:
        fetcher = Fetcher()
        _local.fetcher = fetcher
    return fetcher


def _fetch_with_windows_ca(url, timeout):
    # 只用 Windows 信任库重试，避免再次加载原本无法读取的 CA 文件。
    with CurlSession(verify=True, curl_options={
        CurlOpt.CAINFO: ffi.NULL,
        CurlOpt.PROXY_CAINFO: ffi.NULL,
        CurlOpt.SSL_OPTIONS: _CURLSSLOPT_NATIVE_CA,
        CurlOpt.PROXY_SSL_OPTIONS: _CURLSSLOPT_NATIVE_CA,
    }) as session:
        response = session.get(url, timeout=timeout, headers={"User-Agent": UA},
                               allow_redirects="safe")
        return Response(response.url, response.content, response.status_code,
                        response.reason, {}, dict(response.headers), {},
                        encoding=response.encoding, _log=False)


def fetch_page(url: str, retries: int = 2, timeout: int = None):
    """抓取页面，按站点所需编码返回 Scrapling 页面对象。"""
    encoding = _HTML_ENCODINGS.get(urlsplit(url).hostname)
    if encoding:
        return fetch_page_decoded(url, encoding, retries=retries, timeout=timeout)
    timeout = timeout or config.HTTP_TIMEOUT

    def fetch():
        # 统一由 _request 重试，使停止请求能在两次尝试之间生效。
        try:
            page = get_fetcher().get(url, timeout=timeout, retries=1)
        except CurlError as exc:
            if sys.platform != "win32" or exc.code not in _CA_ERRORS or request_cancelled():
                raise
            page = _fetch_with_windows_ca(url, timeout)
        if page.status >= 400:
            response = requests.Response()
            response.status_code = page.status
            raise requests.HTTPError(response=response)
        if not page.status:
            raise requests.ConnectionError()
        return page

    return _request(url, fetch, retries)


def fetch_page_decoded(url, encoding="gb18030", retries=1, timeout=None):
    """抓取 GBK/GB2312 编码站点：requests 拉取后按指定编码解码，
    返回 Scrapling Selector（保持一致的 CSS 解析体验）。"""
    from scrapling import Selector
    timeout = timeout or config.HTTP_TIMEOUT

    def fetch():
        response = get_session().get(url, timeout=timeout)
        response.raise_for_status()
        response.encoding = encoding
        return Selector(content=response.text, url=response.url or url)

    return _request(url, fetch, retries)


def fetch_json_page(url):
    """读取官网公开页面所用的 JSON，与正文共用网络和证书处理。"""
    page = fetch_page(url, retries=0)
    if page is None:
        return None
    try:
        raw = page.body
        return json.loads(decode_any(raw) if isinstance(raw, bytes) else raw)
    except (TypeError, ValueError):
        record_request(f"公开列表返回的内容不是 JSON：{url}", replace_success=True)
        return None


def get_session() -> requests.Session:
    """每线程一个 requests.Session（共享 Session 在并发下不安全）。"""
    session = getattr(_local, "session", None)
    if session is None:
        session = requests.Session()
        session.headers.update({
            "User-Agent": UA,
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        })
        _local.session = session
    return session


def get_json(url: str, params=None, post_json=None, retries: int = 2,
             timeout: int = None):
    """请求 JSON API，返回 dict/list 或 None。"""
    timeout = timeout or config.HTTP_TIMEOUT

    def fetch():
        if post_json is not None:
            response = get_session().post(url, json=post_json, timeout=timeout)
        else:
            response = get_session().get(url, params=params, timeout=timeout)
        response.raise_for_status()
        return response.json()

    return _request(url, fetch, retries)


def clean_text(s: str) -> str:
    """清理标题/摘要中的高亮标签与多余空白；去掉 CJK 字符间的空格。

    部分检索接口（如中国日报）会在关键词高亮边界插入空格，
    例如“北京市 东城区 首届”，此处统一规整为“北京市东城区首届”。
    """
    import re
    if not s:
        return ""
    s = re.sub(r"<[^>]+>", "", s)
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"(?<=[\u4e00-\u9fff，。、；：！？“”（）]) +(?=[\u4e00-\u9fff，。、；：！？“”（）])", "", s)
    return s.strip()


# ---------------- 电子报站点支持 ----------------
# 部分电子报站点（京报集团数字报等）要求请求携带 Referer，否则返回 403。
# 域名（URL 子串）→ Referer 值。fetch_page/enrich 均会自动附加。
REFERER_MAP = {
    "bjrbdzb.bjd.com.cn": "https://bjrbdzb.bjd.com.cn/bjrb/paperindex.htm",
    "bqbdzb.bjd.com.cn": "https://bqbdzb.bjd.com.cn/bjqn/paperindex.htm",
    "bjsbdzb.bjd.com.cn": "https://bjsbdzb.bjd.com.cn/bjsb/paperindex.htm",
    "paper.people.com.cn": "https://paper.people.com.cn/",
    "epaper.gmw.cn": "https://epaper.gmw.cn/",
}


def referer_for(url: str) -> str:
    """返回 URL 对应的 Referer；无匹配返回空字符串。"""
    for host, ref in REFERER_MAP.items():
        if host in url:
            return ref
    return ""


def fetch_page_with_referer(url: str, encoding: str = "",
                            retries: int = 2, timeout: int = None, *,
                            edition_may_be_absent: bool = False):
    """抓取需要 Referer 的电子报页面。

    返回 (html 文本, Scrapling Selector) 元组；encoding 为空时自动探测
    （UTF-8 优先，失败回退 GB18030）。任一步失败返回 (None, None)。
    """
    from scrapling import Selector
    timeout = timeout or config.HTTP_TIMEOUT
    ref = referer_for(url)

    def fetch():
        response = get_session().get(
            url, timeout=timeout, headers={"Referer": ref} if ref else {})
        if edition_may_be_absent and response.status_code == 404:
            return None, None
        response.raise_for_status()
        if encoding:
            response.encoding = encoding
            text = response.text
        else:
            text = decode_any(response.content)
        return text, Selector(content=text, url=response.url or url)

    return _request(url, fetch, retries) or (None, None)


def decode_any(raw: bytes) -> str:
    """电子报页面编码探测：BOM/UTF-8 优先，失败回退 GB18030。

    同一电子报站点不同日期模板编码可能不一致（京报集团即如此），
    统一走本函数解码。
    """
    if not raw:
        return ""
    if raw[:3] == b"\xef\xbb\xbf":
        return raw[3:].decode("utf-8", "ignore")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("gb18030", "ignore")
