# -*- coding: utf-8 -*-
"""文章详情富化：抓取文章页 → 提取发布时间/正文 → 单位与分类。

正文提取使用 GNE（GeneralNewsExtractor，
https://github.com/GeneralNewsExtractor/GeneralNewsExtractor）。
"""
import json
import re
import logging
import threading
from functools import lru_cache
from itertools import islice
from time import monotonic
from datetime import datetime
from urllib.parse import urlsplit, urlunsplit

from scrapling import Selector

from . import config, db, net
from .dates import parse_date_from_url
from .keywords import match_units, match_category

log = logging.getLogger("dcnews")

try:
    from gne import GeneralNewsExtractor
except Exception:  # GNE 未安装时降级为纯文本提取
    GeneralNewsExtractor = None

_local = threading.local()


DATE_PATTERNS = [
    r"(20\d{2})[-/年.](\d{1,2})[-/月.](\d{1,2})[日]?[ Tt]{0,2}(\d{1,2})?[:点时]?(\d{1,2})?",
]


def extract_datetime(text: str):
    """从文本中提取首个时间：返回 (date 'YYYY-MM-DD', time 'YYYY-MM-DD HH:MM') 或 (None, None)。"""
    if not text:
        return None, None
    for pat in DATE_PATTERNS:
        m = re.search(pat, text)
        if m:
            y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
            hh = int(m.group(4)) if m.group(4) else None
            mi = int(m.group(5)) if m.group(5) else 0
            if not (2000 <= y <= 2099 and 1 <= mo <= 12 and 1 <= d <= 31):
                continue
            try:
                dt = datetime(y, mo, d)
            except ValueError:
                continue
            date_s = dt.strftime("%Y-%m-%d")
            if hh is not None and 0 <= hh <= 23 and 0 <= mi <= 59:
                time_s = f"{date_s} {hh:02d}:{mi:02d}"
            else:
                time_s = date_s
            return date_s, time_s
    return None, None


# 署名区标记：出现在页面文本或正文尾部时，其后 60 字视作署名区
_BYLINE_MARKERS = (
    "通讯员", "记者 ", "记者：", "记者:", "文/", "摄影/", "供图：",
    "供图:", "供稿：", "供稿:", "来源：", "来源:", "署名：",
)


def extract_byline(author: str, page_text: str, content: str) -> str:
    """汇总署名区文本：GNE 作者字段 + 各署名标记后的片段。

    只供 match_units 做词典命中（人名不会被词典收录，天然过滤噪音）。
    """
    parts = []
    if author:
        parts.append(author)
    for src_text in (page_text, content):
        if not src_text:
            continue
        for m in _BYLINE_MARKERS:
            start = 0
            while True:
                i = src_text.find(m, start)
                if i < 0:
                    break
                parts.append(src_text[i:i + 60])
                start = i + len(m)
    return " ".join(parts)[:400]


_ARTICLE_PARAGRAPHS = (
    "[itemprop=articleBody] p, article p, #articleContent p, #article-content p, "
    ".article-content p, .article-body p, .articleContent p, "
    ".TRS_Editor p, .trs_editor p, .articleCon p, .content-article p, "
    "#mainText p, .branch_con_text > p"
)
_PARAGRAPH_BREAK = re.compile(r"(?:<br\b[^>]*>\s*){2,}", re.IGNORECASE)
_PARAGRAPH_LABEL = re.compile(
    r"^(?:来源|原标题|作者|责编|责任编辑|编辑|校对|摄影|图片说明|供图|"
    r"发布日期|发布时间|刊发日期|日期)\s*[:：]")
_BARE_BYLINE = re.compile(r"^法治日报全媒体(?:记者|通讯员)[\u4e00-\u9fff·\s]{2,16}$")
_FANG_DESKTOP = re.compile(r"/\d{4}-\d{2}-\d{2}/(\d+)\.htm")
_LEGAL_ARTICLE = re.compile(r"/index_article/content/\d{4}-\d{2}/\d{2}/content_\d+\.html?")
_ORIGINAL_PUBLISHERS = {
    "中国新闻网": (("中国新闻网", "中新网"), "chinanews.com.cn", "chinanews"),
    "中新网": (("中国新闻网", "中新网"), "chinanews.com.cn", "chinanews"),
    "新京报": (("新京报",), "bjnews.com.cn", "bjnews"),
    "金台资讯": (("金台资讯", "人民网"), "people.com.cn", "people"),
    "北京东城": (("北京东城", "东城区人民政府网"), "bjdch.gov.cn", "bjdc_gov"),
    "北京日报": (("北京日报", "京报网"), "bjd.com.cn", "bjd"),
}
_CAPTION = re.compile(r"^(?:图[为①②③④⑤\d：:]|资料图|图片[：:])|"
                      r"^.{1,45}(?:摄|供图|制图)[。\s]*$")
_PARAGRAPH_DATE = re.compile(
    r"^20\d{2}[-/年.]\d{1,2}[-/月.]\d{1,2}日?"
    r"(?:[ T]+\d{1,2}[:时点]\d{2}(?:[:：]\d{2}|分)?)?"
    r"(?:\s*来源[:：].*)?$")


def _structured_article_data(page):
    for script in page.css('script[type="application/ld+json"]'):
        try:
            value = json.loads(script.text or "")
        except (TypeError, ValueError):
            continue
        nodes = value if isinstance(value, list) else [value]
        for node in nodes:
            if not isinstance(node, dict):
                continue
            yield node
            graph = node.get("@graph")
            if isinstance(graph, list):
                yield from (entry for entry in graph if isinstance(entry, dict))


def first_article_paragraph(page, title, extracted_html="", extracted_text=""):
    """Return the first substantive paragraph from the article body."""
    def usable(text):
        text = net.clean_text(text)
        if (len(text) < 8 or db.normalize_title(text) == db.normalize_title(title)
                or _PARAGRAPH_LABEL.match(text) or _BARE_BYLINE.fullmatch(text)
                or _CAPTION.match(text) or text.startswith(("[摘要]", "【摘要】"))
                or _PARAGRAPH_DATE.match(text)
                or not re.search(r"[\u4e00-\u9fffA-Za-z]", text)):
            return ""
        return text

    # Keep inline formatting together and treat explicit blank lines as a paragraph break.
    def select_from(paragraphs):
        for paragraph in paragraphs:
            parts = _PARAGRAPH_BREAK.split(paragraph.html_content)
            blocks = (paragraph,) if len(parts) == 1 else (
                Selector(content=part) for part in parts if part.strip())
            for block in blocks:
                if lead := usable(block.get_all_text(separator="")):
                    return lead
        return ""

    host = urlsplit(getattr(page, "url", "") or "").hostname
    specific = {
        "news.fang.com": ".news-detail-content > p",
        "m.fang.com": ".conWord.articleN > p",
        "www.legaldaily.com.cn": ".content-two p, article p",
    }.get(host)
    if host and host.endswith(".ifeng.com") and page.css("div[class^=index_text_]"):
        specific = "div[class^=index_text_] > p:not(.textAlignCenter)"
    if specific and (lead := select_from(page.css(specific))):
        return lead

    video_only = any(node.attrib.get("content", "").startswith("video")
                     for node in page.css('meta[property="og:type"]'))
    for node in _structured_article_data(page):
        kind = node.get("@type")
        heading = node.get("headline") or node.get("name")
        if (kind not in ("NewsArticle", "Article", "ReportageNewsArticle", "VideoObject")
                or not isinstance(heading, str) or db.normalize_title(heading) != db.normalize_title(title)):
            continue
        video_only = video_only or kind == "VideoObject"
        body = node.get("transcript" if kind == "VideoObject" else "articleBody")
        if isinstance(body, str):
            block = Selector(content=body)
            if lead := select_from(block.css("p")):
                return lead
            if lead := next((part for line in body.splitlines() if (part := usable(line))), ""):
                return lead
    if specific or video_only:
        return ""
    lead = select_from(page.css(_ARTICLE_PARAGRAPHS))
    if not lead and extracted_html:
        lead = select_from(Selector(content=extracted_html).css("p"))
    if lead:
        return lead
    for line in extracted_text.splitlines():
        if lead := usable(line):
            return lead
    return ""


def _load_article_page(url, title, options):
    parsed = urlsplit(url)
    if parsed.hostname in ("news.fang.com", "m.fang.com"):
        # 同一稿件有公开移动版。验证其 canonical 回指到请求的文章。
        _, page = net.fetch_page_with_referer(url, **options)
        if page is not None and urlsplit(page.url).hostname != parsed.hostname:
            page = None
        if page is not None and first_article_paragraph(page, title):
            return page
        match = _FANG_DESKTOP.fullmatch(parsed.path) if parsed.hostname == "news.fang.com" else None
        if match and not net.request_cancelled():
            mobile_url = f"https://m.fang.com/news/bj/0_{match[1]}.html"
            _, mobile = net.fetch_page_with_referer(mobile_url, **options)
            if mobile is not None and urlsplit(mobile.url).hostname == "m.fang.com":
                for link in mobile.css('link[rel="canonical"]'):
                    canonical = urlsplit(link.attrib.get("href", ""))
                    if (canonical.hostname, canonical.path) == (parsed.hostname, parsed.path):
                        return mobile
        return page

    if net.referer_for(url):
        return net.fetch_page_with_referer(url, **options)[1]

    if (parsed.hostname == "www.legaldaily.com.cn" and parsed.scheme == "https"
            and _LEGAL_ARTICLE.fullmatch(parsed.path)):
        page = net.fetch_page(url, **{**options, "retries": 0})
        if page is not None and first_article_paragraph(page, title):
            return page
        if not net.request_cancelled():
            # 法治网公开索引仍发布此路径的 HTTP 正文。
            public_url = urlunsplit(("http", parsed.hostname, parsed.path, "", ""))
            public = net.fetch_page(public_url, **options)
            if (public is not None and urlsplit(public.url).hostname == parsed.hostname and any(
                    db.normalize_title(node.get_all_text()) == db.normalize_title(title)
                    for node in public.css("h1"))):
                return public
        return page

    return net.fetch_page(url, **options)


@lru_cache(maxsize=64)
def _publisher_day_index(source_key, pub_date, cache_period):
    """短期复用同一发布方的公开栏目页面，供候选正文恢复。"""
    from . import sources
    source = next((entry for entry in sources.LIST_SOURCES if entry.key == source_key), None)
    if source is None:
        return ()
    return tuple((db.normalize_title(item["title"]), item["url"])
                 for item in source.fetch(pub_date, pub_date))


def _publisher_links(title, pub_date, names, source_key):
    for row in db.publisher_article_links(title, names, pub_date):
        yield row["url"]
    if net.request_cancelled():
        return
    normalized = db.normalize_title(title)
    for headline, url in _publisher_day_index(source_key, pub_date, int(monotonic()) // 300):
        if headline == normalized:
            yield url


def enrich_article(url: str, title: str, summary: str = "", *, retries=1, timeout=None,
                   media="", pub_date=""):
    """读取正文。头条原页无正文时核对同标题、同日的发布方链接。"""
    detail = _enrich_article(url, title, summary, retries=retries, timeout=timeout)
    host = urlsplit(url).hostname or ""
    publisher = _ORIGINAL_PUBLISHERS.get(media)
    if (detail["first_paragraph"] or not pub_date or publisher is None
            or not (host == "toutiao.com" or host.endswith(".toutiao.com"))):
        return detail
    names, domain, source_key = publisher
    visited = set()
    for candidate in _publisher_links(title, pub_date, names, source_key):
        if net.request_cancelled() or len(visited) >= 2:
            break
        candidate_host = urlsplit(candidate or "").hostname or ""
        if candidate in visited or not (candidate_host == domain or candidate_host.endswith("." + domain)):
            continue
        visited.add(candidate)
        original = _enrich_article(candidate, title, summary, retries=0, timeout=timeout)
        original_host = urlsplit(original.get("body_url", "")).hostname or ""
        if (original["first_paragraph"]
                and (original_host == domain or original_host.endswith("." + domain))
                and db.normalize_title(original["page_title"]) == db.normalize_title(title)
                and original["pub_date"] == pub_date):
            log.info("头条正文由同题同日的发布方页面取得：%s", original_host)
            return original
    return detail


def _enrich_article(url, title, summary, *, retries, timeout):
    """抓取文章页，提取发布时间、正文摘要。

    返回正文、首段、提取字段和页面是否取得的标记。
    """
    out = {"summary": "", "units": [], "category": "",
           "pub_date": "", "pub_time": "", "content": "",
           "first_paragraph": "", "page_fetched": False, "page_title": ""}
    options = {"retries": retries}
    if timeout is not None:
        options["timeout"] = timeout
    page = _load_article_page(url, title, options)
    if page is None:
        return out
    try:
        html = page.html_content or ""
    except UnicodeDecodeError:
        # 某些网页声明 UTF-8，正文实际采用 GBK/GB18030。
        html = net.decode_any(page.body)
        page = Selector(content=html, url=url)
    text_all = page.get_all_text() or ""
    if any(net.clean_text(node.get_all_text()).startswith(("访问验证", "安全验证", "百度安全验证"))
           for node in page.css("title")):
        return out
    out["page_fetched"] = bool(html)
    out["body_url"] = getattr(page, "url", "") or url
    out["page_title"] = next((net.clean_text(node.get_all_text()) for node in page.css("h1")), "")

    # 1) 时间：meta 标签优先，其次全文正则，再次 URL
    d_t = (None, None)
    for meta in page.css("meta"):
        name = (meta.attrib.get("name", "") or meta.attrib.get("property", "")).lower()
        if name in ("publishdate", "publish-date", "pubtime", "publish_time", "article:published_time",
                    "og:release_date",
                    "pubdate", "date", "weibo:article:create_at"):
            d_t = extract_datetime(meta.attrib.get("content", ""))
            if d_t[0]:
                break
    if not d_t[0]:
        head = text_all[:3000]
        # 优先匹配明确标为发布/刊发的时间，避免把活动日期当成发稿日。
        label = re.search(r"(?:发布日期|发布时间|刊发日期|刊发时间|发表于)\s*[:：]?\s*", head)
        if label:
            d_t = extract_datetime(head[label.end():label.end() + 40])
        if not d_t[0]:
            for node in page.css("time"):
                d_t = extract_datetime(node.attrib.get("datetime") or node.get_all_text())
                if d_t[0]:
                    break
        if not d_t[0]:
            # 标题附近的日期行可以带有时间、来源或署名。
            line = re.search(
                r"^\s*(20\d{2}[-/年.]\d{1,2}[-/月.]\d{1,2}[日]?"
                r"(?:[ T]+\d{1,2}[:时点]\d{2}(?::\d{2}|分)?)?)"
                r"(?:[^\S\n]*(?:来源|记者|编辑|作者)[:：].*)?[^\S\n]*$",
                head[:600], re.MULTILINE)
            if line:
                d_t = extract_datetime(line.group(1))
    if not d_t[0]:
        d_t = parse_date_from_url(url)
    if d_t[0]:
        out["pub_date"], out["pub_time"] = d_t

    # 2) 正文：GNE 优先
    content = ""
    body_html = ""
    author = ""
    if GeneralNewsExtractor is not None:
        try:
            extractor = getattr(_local, "extractor", None)
            if extractor is None:
                extractor = _local.extractor = GeneralNewsExtractor()
            res = extractor.extract(
                html, noise_node_list=["//div[@class='comment']"], with_body_html=True)
            content = (res.get("content") or "")[:3000]
            body_html = res.get("body_html") or ""
            author = (res.get("author") or "")[:60]
        except Exception:
            content = ""
    out["first_paragraph"] = first_article_paragraph(page, title, body_html, content)
    if branch_paragraphs := page.css(".branch_con_text > p"):
        content = "\n".join(p.get_all_text(separator="") for p in branch_paragraphs)[:3000]
    elif not content:
        content = text_all[:3000]
    out["content"] = content

    # 3) 摘要：优先 meta description，其次正文前 120 字
    desc = ""
    for meta in page.css("meta"):
        if (meta.attrib.get("name", "") or "").lower() in ("description", "og:description"):
            desc = net.clean_text(meta.attrib.get("content", ""))
            break
    out["summary"] = summary or desc or content[:120]

    # 4) 单位与分类（结合正文 + 署名区）
    byline = extract_byline(author, text_all, content)
    out["units"] = match_units(title, content, byline=byline)
    out["category"] = match_category(title, content[:600] or summary)
    return out


def enrich_pending(items, limit=None, should_stop=None):
    """对已入库但缺摘要/精确时间的条目做详情页富化（带限额）。"""
    limit = limit or config.ENRICH_LIMIT_PER_SOURCE
    done = 0
    for it in islice(items, limit):
        if should_stop and should_stop():
            break
        url, title = it["url"], it["title"]
        try:
            with net.source_requests(should_stop):
                r = enrich_article(url, title, it["summary"] or "")
        except Exception:
            log.warning("详情富化失败：%s", url, exc_info=True)
            db.bump_enrich_attempt(url)
            continue
        if should_stop and should_stop():
            break
        if r["summary"] or r["pub_date"]:
            db.update_enrichment(
                url, r["summary"], r["units"], r["category"],
                r["pub_date"], r["pub_time"],
            )
            done += 1
        db.bump_enrich_attempt(url)
    return done
