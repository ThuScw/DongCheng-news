import json
from html import escape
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


def test_phoenix_text_channel_uses_its_article_paragraph_after_the_photo():
    url = "https://news.ifeng.com/c/8wKgIFZ6QTt"
    page = Selector(content="""<div class="index_text_D0U1y">
        <p><img src="photo.jpg"></p><p class="textAlignCenter">观众与福豹合影打卡</p>
        <p>东城展区在服贸会上复刻隆福寺市集，推出多场文化展演。</p></div>""", url=url)
    assert enrich.first_article_paragraph(page, "北京多区秀新意") == (
        "东城展区在服贸会上复刻隆福寺市集，推出多场文化展演。")
    assert sources.Ifeng()._url_ok(url)
    assert not sources.Ifeng()._url_ok("https://ent.ifeng.com/c/8xWA5P6Kii4")


def test_legaldaily_skips_a_bare_reporter_name():
    url = "http://www.legaldaily.com.cn/index_article/content/2026-12/02/content_9501803.html"
    page = Selector(content="""<article><p>法治日报全媒体记者 张雪泓</p>
        <p>12月1日，北京市东城区启动九五普法规划。</p></article>""", url=url)
    assert sources.LegalDaily()._url_ok(url)
    assert not sources.LegalDaily()._url_ok("http://www.legaldaily.com.cn/newzt/node_111014.html")
    assert enrich.first_article_paragraph(page, "东城区开展普法工作") == (
        "12月1日，北京市东城区启动九五普法规划。")


def test_aggregation_accepts_article_links_but_not_navigation_or_verification(monkeypatch):
    assert "toutiao" in {source.key for source in sources.ALL_SOURCES}
    for url in ("https://news.fang.com/2026-10-26/55192432.htm",
                "https://www.toutiao.com/group/7699316763569979942/",
                "https://ent.ifeng.com/c/8xWA5P6Kii4"):
        assert sources.aggregate_article_allowed(url)
    assert not sources.aggregate_article_allowed("https://www.baidu.com/link?url=123")
    assert not sources.aggregate_article_allowed("https://www.toutiao.com/")
    url = "https://baijiahao.baidu.com/s?id=123"
    assert sources.aggregate_article_allowed(url)
    page = Selector(content="<title>访问验证-测试</title><article><p>请点击按钮完成访问验证。</p></article>")
    monkeypatch.setattr(net, "fetch_page", lambda *_args, **_kwargs: page)
    assert not enrich.enrich_article(url, "东城新闻")["first_paragraph"]


@pytest.mark.parametrize("same_article", [True, False])
def test_fang_mobile_body_canonical_verifies_the_same_article(monkeypatch, same_article):
    url = "https://news.fang.com/2026-10-26/55192432.htm"
    mobile = "https://m.fang.com/news/bj/0_55192432.html"
    lead = "北京市东城区本周发布新的房产专题信息。"

    def fetch(address, **_kwargs):
        if address == url:
            html = "<title>访问验证-房天下</title>"
        else:
            assert address == mobile
            canonical = url if same_article else url.replace("55192432", "11111111")
            html = (f'<link rel="canonical" href="{canonical}"><div class="conWord articleN">'
                    f'<p>[摘要] 这是一条摘要。</p><p>{lead}</p></div>')
        return html, Selector(content=html, url=address)

    monkeypatch.setattr(net, "fetch_page_with_referer", fetch)
    detail = enrich.enrich_article(url, "房产专题信息")
    assert detail["first_paragraph"] == (lead if same_article else "")
    if same_article:
        assert detail["body_url"] == mobile


def test_legaldaily_exact_https_article_uses_the_public_http_copy(monkeypatch):
    title = "北京市东城区启动普法规划"
    article = "www.legaldaily.com.cn/index_article/content/2026-12/02/content_9501803.html"
    addresses = []

    def fetch(url, **_kwargs):
        addresses.append(url)
        if url.startswith("https:"):
            return None
        return Selector(content=f"<h1>{title}</h1><div class='content-two'><p>"
                        "12月1日，北京市东城区启动普法规划。</p></div>", url=url)

    monkeypatch.setattr(net, "fetch_page", fetch)
    result = enrich.enrich_article("https://" + article, title)
    assert addresses == ["https://" + article, "http://" + article]
    assert result["first_paragraph"] == "12月1日，北京市东城区启动普法规划。"
    assert result["body_url"] == addresses[1]


def test_structured_video_description_is_not_treated_as_its_transcript():
    url = "https://v.ifeng.com/c/8xWA5P6Kii4"
    title = "东城区培育产城融合发展新增长极"
    lead = "发布会上，东城区介绍了下一阶段的政策和产业发展计划。"
    data = {"@graph": [{"@type": "VideoObject", "name": title, "description": lead}]}
    def page():
        return Selector(content='<script type="application/ld+json">'
                        + json.dumps(data, ensure_ascii=False) + "</script>", url=url)
    assert enrich.first_article_paragraph(page(), title, extracted_text=lead) == ""
    data["@graph"][0]["transcript"] = lead
    assert enrich.first_article_paragraph(page(), title) == lead


def test_toutiao_can_read_an_exact_dated_copy_from_the_named_publisher(monkeypatch, fresh_db):
    title = "东城区街道举办文化活动"
    day = "2026-12-03"
    original = "https://www.chinanews.com.cn/sh/2026/12-03/1234567.shtml"
    group = "https://www.toutiao.com/group/7714313423986754083/"
    lead = "北京市东城区街道开展文化活动，邀请社区居民免费参加。"
    fresh_db.insert_news({"url": original, "title": title, "pub_date": day, "media": "中新网"})
    pages = {
        group: "<html><body></body></html>",
        original: f"<h1>{title}</h1><article><p>{lead}</p></article>",
    }
    monkeypatch.setattr(net, "fetch_page",
                        lambda url, **_kwargs: Selector(content=pages[url], url=url))
    monkeypatch.setattr(enrich, "_publisher_day_index", lambda *_args: ())
    result = enrich.enrich_article(group, title, media="中国新闻网", pub_date=day)
    assert result["first_paragraph"] == lead and result["body_url"] == original
    assert not enrich.enrich_article(group, title, media="中国新闻网",
                                     pub_date="2026-12-02")["first_paragraph"]


def test_toutiao_recovers_from_the_public_publisher_list_before_it_is_in_the_library(
        monkeypatch, fresh_db):
    title = "东城区街道举办文化活动"
    day = "2026-12-03"
    group = "https://www.toutiao.com/group/7714313423986754083/"
    original = "https://www.chinanews.com.cn/sh/2026/12-03/1234567.shtml"
    lead = "北京市东城区街道开展文化活动，邀请居民参加。"
    calls = []

    def fetch(url, **_kwargs):
        html = "" if url == group else f"<h1>{title}</h1><article><p>{lead}</p></article>"
        return Selector(content=html, url=url)

    def list_fetch(_self, date_from, date_to):
        calls.append((date_from, date_to))
        return [sources._mk(original, title, "中新网", day)]

    enrich._publisher_day_index.cache_clear()
    monkeypatch.setattr(net, "fetch_page", fetch)
    monkeypatch.setattr(sources.ChinanewsScroll, "fetch", list_fetch)
    try:
        for _ in range(2):
            result = enrich.enrich_article(group, title, media="中国新闻网", pub_date=day)
            assert result["first_paragraph"] == lead and result["body_url"] == original
        assert calls == [(day, day)]
        assert fresh_db.count_news() == 0
    finally:
        enrich._publisher_day_index.cache_clear()


def test_toutiao_search_prefers_the_published_article_link(monkeypatch):
    source = sources.ToutiaoSearch()
    url = "https://www.chinanews.com.cn/sh/2026/12-03/1234567.shtml"
    entry = {"gid": "7714313423986754083", "title": "东城区街道举办文化活动", "url": url}
    text = escape(json.dumps(entry), quote=True)
    monkeypatch.setattr(net, "fetch_page", lambda *_args, **_kwargs:
                        Selector(content=f'<div cr-params="{text}"></div>'))
    [item] = source.search("2026-12-03", "2026-12-03")
    assert item["url"] == url and item["pub_date"] == "2026-12-03"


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
