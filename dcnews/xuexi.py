"""北京学习平台公开首页和学习强国文章数据。"""
import json
import re
from html import escape
from time import monotonic
from urllib.parse import parse_qs, urlsplit

from scrapling import Selector

from . import net, publication
from .dates import publication_time


BEIJING_INDEX = "https://bj.xuexi.cn/local/bj/main/index.json"
BEIJING_HUMANITIES = "https://bj.xuexi.cn/local/bj/channel/e92bf26b-d933-4a68-be9c-0b452470dcdd.json"
_HUMANITIES_CHANNEL_ID = 1000398
_LOCAL_CHANNELS = ("古都新貌", "首善之区", "京华印迹", "人文北京", "全国文化中心建设")
_JSONP = re.compile(r"\s*callback\((.*)\)\s*;?\s*", re.S)
_humanities_cache = (0, ())


def _public_data(url, **options):
    page = net.fetch_page(url, **options)
    if page is None:
        return {}
    if publication.hostname(page.url) == publication.hostname(url):
        raw = net.decode_any(page.body)
        if match := _JSONP.fullmatch(raw):
            raw = match[1]
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
        if isinstance(data, dict):
            return data
    net.record_request(f"学习强国公开数据格式异常：{url}", replace_success=True)
    return {}


def _article_link(link, identifier):
    parsed = urlsplit(link)
    if parsed.path.rsplit("/", 1)[-1] != "detail.html":
        return ""
    data_url, *_ = parse_qs(parsed.query).get("jsonp", [""])
    if not identifier or publication.study_data_id(data_url) != identifier:
        return ""
    beijing = publication.hostname(data_url) == publication.STUDY_BEIJING_CDN
    return publication.study_article_url(identifier, beijing)


def _homepage_articles():
    data = _public_data(BEIJING_INDEX, retries=0)
    slots = data.get("slots")
    if not isinstance(slots, list) or not slots:
        if data:
            net.record_request("北京学习平台首页未识别到公开栏目", replace_success=True)
        return
    components = [component for slot in slots for component in slot.get("components", ())]
    order = {name: index for index, name in enumerate(_LOCAL_CHANNELS)}
    components.sort(key=lambda component: order.get(component.get("channelName"), len(order)))
    found = False
    for component in components:
        for item in component.get("items") or [component]:
            url = _article_link(item.get("link") or "", str(item.get("itemId") or ""))
            title = net.clean_text(item.get("title") or "")
            if url and title:
                found = True
                yield url, title
    if not found:
        net.record_request("北京学习平台首页未识别到公开文章", replace_success=True)


def _humanities_articles(date_from):
    global _humanities_cache
    expires, rows = _humanities_cache
    now = monotonic()
    if now >= expires:
        data = _public_data(BEIJING_HUMANITIES, retries=0)
        records = data.get("items")
        if isinstance(records, list) and data.get("channelId") == _HUMANITIES_CHANNEL_ID:
            rows = tuple((row.get("insertTime") or "", row.get("url") or "",
                          str(row.get("itemId") or ""), row.get("itemTitle") or "")
                         for row in records if isinstance(row, dict))
            # 频道是完整档案，一小时内复用索引。失败时下个采集周期重试。
            _humanities_cache = (now + 3600, rows)
        elif data:
            net.record_request("北京学习平台人文北京栏目未识别到公开文章", replace_success=True)
    for indexed, link, identifier, title in rows:
        # 收录时间只用于减少详情请求，发稿日期仍以逐篇原文为准。
        if indexed[:10] >= date_from and title and (url := _article_link(link, identifier)):
            yield url, net.clean_text(title)


def beijing_articles(date_from=None):
    articles = dict(_homepage_articles())
    if date_from and not net.request_cancelled():
        articles.update(_humanities_articles(date_from))
    return articles.items()


def article_page(url, **options):
    identifier = publication.study_article_id(url)
    cdn, *_ = parse_qs(urlsplit(url).query).get("cdn", [""])
    host = (publication.STUDY_BEIJING_CDN
            if cdn in ("https://region-beijing-resource", f"https://{publication.STUDY_BEIJING_CDN}")
            else publication.STUDY_DEFAULT_CDN)
    data_url = f"https://{host}/data/app/{identifier}.js"
    data = _public_data(data_url, **options)
    if not data:
        return None
    identity = data.get("identity") or {}
    title = net.clean_text(data.get("title") or "")
    day, stamp = publication_time(data.get("publish_time"))
    media = data.get("normalized_media_info") or {}
    labels = [net.clean_text(data.get("show_source") or ""),
              net.clean_text(data.get("orig_source") or ""),
              net.clean_text(media.get("media_name") or "")]
    publisher = next((label for label in labels if publication.is_district_account(label)), "")
    publisher = publisher or next((label for label in labels if label), "")
    if str(identity.get("item_id")) != identifier or not (title and day and publisher):
        net.record_request(f"学习强国公开文章缺少可核验的编号、标题、来源或时间：{url}", replace_success=True)
        return None

    body = data.get("content") or ""
    if not body and isinstance(data.get("normalized_content"), str):
        body = "".join(f"<p>{escape(line)}</p>" for line in data["normalized_content"].splitlines()
                       if line.strip())
    # 复用正文提取流程，保留已核实的署名和发稿时间。
    return Selector(url=url, content=f'<meta name="source" content="{escape(publisher)}">'
                    f'<meta name="pubdate" content="{stamp}"><h1>{escape(title)}</h1>'
                    f'<article>{body}</article>')
