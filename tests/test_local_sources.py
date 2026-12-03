from types import SimpleNamespace

import pytest
from requests import Response
from scrapling import Selector
from scrapling.engines.toolbelt.custom import Response as ScraplingResponse

from dcnews import enrich, net, sources


@pytest.mark.parametrize(("path", "expected"), [
    ("/news/2026/1124/104085.html", "2026-11-24"),
    ("/sh/2026/11-22/10736135.shtml", "2026-11-22"),
    ("/sh/2026/02-30/10736135.shtml", None),
    ("/2026/0902/604632.shtml", "2026-09-02"),
    ("/n2/2026/1202/c82840-41767269.html", "2026-12-02"),
    ("/ywdt/dcyw/202612/t20261202_4963111.html", "2026-12-02"),
    ("/news/2026/0230/104085.html", None),
    ("/news/2026/1124890/104085.html?id=20261202", None),
])
def test_publish_dates_in_channel_urls(path, expected):
    assert enrich.parse_date_from_url("https://example.com" + path) == (expected, expected)


def test_district_portal_only_accepts_its_news_sections(monkeypatch):
    source = sources.BjdcGov()
    checked = []

    def fetch(url, *_args, **_kwargs):
        checked.append(url)
        return Selector(content="""<ul>
          <li><a href="/ywdt/jddt/202612/t20261202_4962419.html">
            前门街道开展秋日环保志愿服务活动</a></li>
          <li><a href="/ywdt/jddt/202611/t20261130_4960705.html">
            东直门街道护航考点周边秩序</a></li>
          <li><a href="/ywdt/mtgz/202612/t20261202_4963111.html">
            东城区媒体转载条目</a></li>
          <li><a href="https://bjdch.gov.cn.example.com/ywdt/jddt/202612/t20261202_4962419.html">
            北京东城区的外站无效链接</a></li></ul>""")

    monkeypatch.setattr(net, "fetch_page", fetch)
    items, _ = sources.collect_source(source, "2026-12-01", "2026-12-03")
    assert checked == source.pages
    assert all(url.startswith("https://www.bjdch.gov.cn/ywdt/") for url in checked)
    [item] = items
    assert item["source_key"] == "bjdc_gov"
    assert item["pub_date"] == "2026-12-02"
    assert sources.filter_dongcheng(items)[0] == [item]


def test_chinanews_beijing_decodes_list_and_article(monkeypatch):
    article_url = "https://www.bj.chinanews.com.cn/news/2026/1124/104085.html"
    title = "北京东城举办集贤人才大会"

    def get(url, **_kwargs):
        response = Response()
        response.status_code = 200
        html = (
            f"<html><body><p>{title}，东城区发布人才创新创业生态地图。</p></body></html>"
            if url == article_url else
            f'<html><body><a href="{article_url}">{title}</a></body></html>'
        )
        response._content = html.encode("gb18030")
        return response

    monkeypatch.setattr(net, "get_session", lambda: SimpleNamespace(get=get))
    [item], status = sources.collect_source(sources.ChinanewsBeijing(), "2026-11-24")
    assert not status["error"]
    assert item["title"] == title
    assert item["media"] == sources.ChinanewsScroll.media
    detail = enrich.enrich_article(article_url, title)
    assert "东城区发布" in detail["content"]
    assert detail["pub_date"] == "2026-11-24"


def test_article_parsing_recovers_when_scrapling_cannot_decode_html(monkeypatch):
    url = "https://news.cnr.cn/dj/sz/20261203/t20261203_527891063.shtml"
    lead = "北京市东城区开展社区文化活动，居民共同参加。"
    raw = f"<html><body><article><p>{lead}</p></article></body></html>".encode("gb18030")
    page = ScraplingResponse(url, raw, 200, "OK", {}, {}, {}, _log=False)
    with pytest.raises(UnicodeDecodeError):
        _ = page.html_content
    monkeypatch.setattr(net, "fetch_page", lambda *_args, **_kwargs: page)
    result = enrich.enrich_article(url, "东城区社区文化活动")
    assert result["first_paragraph"] == lead
    assert result["pub_date"] == "2026-12-03"


@pytest.mark.parametrize(("html", "expected"), [
    ("<div>2026年11月22日 18:32:27　来源：中国新闻网</div>", "2026-11-22 18:32"),
    ("<div>2026-10-23 16:38 记者：记者甲　编辑：编辑乙</div>", "2026-10-23 16:38"),
])
def test_article_header_publication_time(monkeypatch, html, expected):
    monkeypatch.setattr(net, "fetch_page", lambda *_args, **_kwargs: Selector(content=html))
    result = enrich.enrich_article("https://example.com/article", "东城区新闻")
    assert result["pub_time"] == expected


def test_beijing_business_canonicalizes_article_links(monkeypatch):
    page = Selector(content="""<a href="http://www.bbtnews.com.cn/2026/1130/612641.shtml">
        2027年故宫博物院年票将于12月1日开售</a>""")
    monkeypatch.setattr(net, "fetch_page", lambda *_args: page)
    [item] = sources.BeijingBusinessNews().fetch("2026-11-30")
    assert item["url"].startswith("https://")
    assert item["pub_date"] == "2026-11-30"


def test_xinhua_accepts_current_article_domain():
    source = sources.XinhuaRoot()
    assert source._url_ok("http://bj.news.cn/20261203/eac40aeffd45496e906f6976060e4255/c.html")
