# -*- coding: utf-8 -*-
"""文章详情富化：抓取文章页 → 提取发布时间/正文 → 单位与分类。

正文提取使用 GNE（GeneralNewsExtractor，
https://github.com/GeneralNewsExtractor/GeneralNewsExtractor）。
"""
import re
import logging
import threading
from itertools import islice
from datetime import datetime

from scrapling import Selector

from . import config, db, net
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


def parse_date_from_url(url: str):
    """从 URL 路径提取日期（各门户常见模式）。

    只解析 path、不做全 URL 匹配：聚合页链接的查询串里常有长数字 ID
    （如 baijiahao 的 id=20261024…），全串匹配会造出假日期。
    年份两侧必须是非数字，避免从长 ID 中间截出 8 位数字。
    """
    if not url:
        return None, None
    from urllib.parse import urlparse
    path = urlparse(url).path or ""
    patterns = (
        r"(?<!\d)(?P<year>20\d{2})(?P<sep>[-/]?)(?P<month>\d{2})(?P=sep)(?P<day>\d{2})(?!\d)",
        r"/(?P<year>20\d{2})/(?P<month>\d{2})(?P<day>\d{2})(?=/|[._-]|$)",
    )
    for pattern in patterns:
        m = re.search(pattern, path)
        if not m:
            continue
        y, mo, d = (int(m[key]) for key in ("year", "month", "day"))
        try:
            return (datetime(y, mo, d).strftime("%Y-%m-%d"),) * 2
        except ValueError:
            continue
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
_CAPTION = re.compile(r"^(?:图[为①②③④⑤\d：:]|资料图|图片[：:])|"
                      r"^.{1,45}(?:摄|供图|制图)[。\s]*$")
_PARAGRAPH_DATE = re.compile(
    r"^20\d{2}[-/年.]\d{1,2}[-/月.]\d{1,2}日?"
    r"(?:[ T]+\d{1,2}[:时点]\d{2}(?:[:：]\d{2}|分)?)?"
    r"(?:\s*来源[:：].*)?$")


def first_article_paragraph(page, title, extracted_html="", extracted_text=""):
    """Return the first substantive paragraph from the article body."""
    def usable(text):
        text = net.clean_text(text)
        if (len(text) < 8 or db.normalize_title(text) == db.normalize_title(title)
                or _PARAGRAPH_LABEL.match(text) or _CAPTION.match(text)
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

    lead = select_from(page.css(_ARTICLE_PARAGRAPHS))
    if not lead and extracted_html:
        lead = select_from(Selector(content=extracted_html).css("p"))
    if lead:
        return lead
    for line in extracted_text.splitlines():
        if lead := usable(line):
            return lead
    return ""


def enrich_article(url: str, title: str, summary: str = ""):
    """抓取文章页，提取发布时间、正文摘要。

    返回正文、首段、提取字段和页面是否取得的标记。
    """
    out = {"summary": "", "units": [], "category": "",
           "pub_date": "", "pub_time": "", "content": "",
           "first_paragraph": "", "page_fetched": False}
    if net.referer_for(url):
        # 电子报站点（需 Referer，普通 fetch_page 会 403）
        text, page = net.fetch_page_with_referer(url, retries=1)
        if page is None:
            return out
        html = getattr(page, "html_content", "") or text or ""
        text_all = page.get_all_text() or ""
    else:
        page = net.fetch_page(url, retries=1)
        if page is None:
            return out
        html = page.html_content or ""
        text_all = page.get_all_text() or ""
    out["page_fetched"] = bool(html)

    # 1) 时间：meta 标签优先，其次全文正则，再次 URL
    d_t = (None, None)
    for meta in page.css("meta"):
        name = (meta.attrib.get("name", "") or meta.attrib.get("property", "")).lower()
        if name in ("publishdate", "publish-date", "article:published_time",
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
            # 独立日期行常紧跟标题，带有时间或来源，避免把正文中的事件日期当成发稿日。
            line = re.search(
                r"^\s*(20\d{2}[-/年.]\d{1,2}[-/月.]\d{1,2}[日]?"
                r"(?:[ T]+\d{1,2}[:时点]\d{2}分?)?)(?:[ \t]*来源[:：].*)?[ \t]*$",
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
