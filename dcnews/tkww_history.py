"""大公文汇公开电子报的按日新闻索引。"""
import re
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from urllib.parse import urlsplit

from . import config, net
from .dates import publication_time


_HOST = "www.tkww.hk"
_PAPERS = {"tkp": "大公報", "wwp": "香港文匯報"}
_ARCHIVE = f"https://{_HOST}/epaper/sitemap"
_ARTICLE = re.compile(r"/epaper/view/newsDetail/[0-9]+\.html")
_NS = {"site": "http://www.sitemaps.org/schemas/sitemap/0.9",
       "news": "http://www.google.com/schemas/sitemap-news/0.9"}


def fetch_issues(paper, date_from, date_to):
    """按该报电子版实际刊期读取公开稿件链接和标题。"""
    publisher = _PAPERS[paper]
    end = date.fromisoformat(date_to) if date_to else date.today()
    floor = end - timedelta(days=config.EPAPER_MAX_BACKFILL_DAYS - 1)
    day = max(date.fromisoformat(date_from), floor) if date_from else end
    while day <= end and not net.request_cancelled():
        expected = day.isoformat()
        url = f"{_ARCHIVE}/{paper}/{day:%Y%m%d}/news.xml"
        page = net.fetch_page(url, retries=0)
        day += timedelta(days=1)
        if page is None:
            continue
        try:
            issue = ET.fromstring(page.body)
        except ET.ParseError:
            net.record_request(f"{publisher}电子报未返回有效日期索引：{url}", replace_success=True)
            continue
        for record in issue.findall("site:url", _NS):
            link = record.findtext("site:loc", "", _NS)
            parsed = urlsplit(link)
            published, _ = publication_time(record.findtext("news:news/news:publication_date", "", _NS))
            name = record.findtext("news:news/news:publication/news:name", "", _NS)
            title = net.clean_text(record.findtext("news:news/news:title", "", _NS))
            if (parsed.scheme == "https" and parsed.netloc == _HOST and _ARTICLE.fullmatch(parsed.path)
                    and published == expected and name == publisher and title):
                yield link, title, expected, publisher
