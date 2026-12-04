import json
from datetime import datetime, timezone
from html import escape
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from requests import Response
from scrapling import Selector
from scrapling.engines.toolbelt.custom import Response as ScraplingResponse

from dcnews import enrich, net, pipeline, publication, sources, xuexi


@pytest.mark.parametrize(("path", "expected"), [
    ("/news/2026/1124/104085.html", "2026-11-24"),
    ("/sh/2026/11-22/10736135.shtml", "2026-11-22"),
    ("/sh/2026/02-30/10736135.shtml", None),
    ("/2026/0902/604632.shtml", "2026-09-02"),
    ("/2026-12/04/content_39138448.htm", "2026-12-04"),
    ("/a/202609/12/WS6aa50abee4b09a165c7899d1.html", "2026-09-12"),
    ("/wenhua/content/2026-02/30/content_195160.html", None),
    ("/n2/2026/1202/c82840-41767269.html", "2026-12-02"),
    ("/ywdt/dcyw/202612/t20261202_4963111.html", "2026-12-02"),
    ("/news/2026/0230/104085.html", None),
    ("/news/2026/1124890/104085.html?id=20261202", None),
])
def test_publish_dates_in_channel_urls(path, expected):
    assert enrich.parse_date_from_url("https://example.com" + path) == (expected, expected)


def test_cctv_search_finds_landmark_gaps_and_keeps_later_dated_results(monkeypatch):
    link = "https://arts.cctv.com/2026/12/03/ARTIcPR03gGwWGtHTYWKCcDk261203.shtml"
    article = f'<li class="image"><h3 class="tit"><a href="{link}">展览在中国国家博物馆开展</a></h3></li>'
    old = ('<li class="image"><h3 class="tit"><a href="https://arts.cctv.com/2026/11/20/old.shtml">'
           '北京东城上月发布活动消息</a></h3></li>')

    def fetch(url):
        query = parse_qs(urlsplit(url).query)
        html = old + article if query["qtext"] == ["中国国家博物馆"] else ""
        return Selector(content=f"<ul>{html}</ul>", url=url)

    monkeypatch.setattr(net, "fetch_page", fetch)
    items = sources.CctvSearch().search("2026-12-01", "2026-12-04", max_pages=2)
    assert [(item["url"], item["pub_date"]) for item in items] == [(link, "2026-12-03")]


def test_thepaper_pages_unique_articles_and_filters_absolute_publication_date(monkeypatch):
    seen = []
    recent = int(datetime(2026, 12, 3, 22, 48, tzinfo=timezone.utc).timestamp() * 1000)

    def fetch(_url, *, post_json):
        number = post_json["pageNum"]
        seen.append((post_json["word"], number))
        rows = [{"contId": 34592341, "name": "旧稿", "publishTime": "2026-11-30 16:32:05", "pubTime": "3天前"},
                {"contId": 34617005, "name": "国家博物馆展览", "pubTimeLong": recent}] if number == 1 else [
                    {"contId": 34617100, "name": "东城区新闻", "publishTime": "2026-12-02 09:25:00"}]
        return {"data": {"pageNum": number, "hasNext": number == 1, "list": rows}}

    monkeypatch.setattr(net, "get_json", fetch)
    items = sources.ThepaperSearch().search("2026-12-01", "2026-12-04")
    assert seen == [("北京东城", 1), ("北京东城", 2), ("东城区", 1), ("东城区", 2)]
    assert [(item["url"].rsplit("_", 1)[-1], item["pub_time"]) for item in items] == [
        ("34617005", "2026-12-04 06:48"), ("34617100", "2026-12-02 09:25")]
    assert enrich.extract_datetime("2026-12-03T22:48:17.746Z") == ("2026-12-04", "2026-12-04 06:48")


def test_short_liaowang_article_retains_a_valid_detail_link(monkeypatch):
    source = sources.Liaowang()
    article = "/20261201/1d765198ec96484c88c4f2bd5ce01ecb/c.html"
    html = f'<a href="{article}">城市更新锻韧性</a><a href="/column/index.htm">地方新闻专题</a>'
    monkeypatch.setattr(source, "_get", lambda url: Selector(content=html, url=url))
    assert [item["title"] for item in source.fetch("2026-12-01", "2026-12-04")] == ["城市更新锻韧性"]


def test_beijing_culture_collects_work_updates(monkeypatch):
    source = sources.BeijingCultureNews()
    path = "/zwgk/xwzx/gzdt/202612/t20261203_4964327.html"
    monkeypatch.setattr(source, "_get", lambda url: Selector(
        content=f'<a href="{path}">市文化和旅游局举办乡村课堂资源对接活动</a>' if "/gzdt/" in url else "<ul></ul>",
        url=url,
    ))
    assert [item["pub_date"] for item in source.fetch("2026-12-01", "2026-12-04")] == ["2026-12-03"]


def test_chinanews_rejects_an_out_of_window_link_on_the_daily_index(monkeypatch):
    source = sources.ChinanewsScroll()
    html = ('<a href="/sh/2026/11-30/104085.shtml">十一月末的社会新闻报道</a>'
            '<a href="/sh/2026/12-01/104086.shtml">十二月首日的社会新闻报道</a>')
    monkeypatch.setattr(source, "_get", lambda url: Selector(content=html, url=url))
    assert [item["pub_date"] for item in source.fetch("2026-12-01", "2026-12-01")] == ["2026-12-01"]


@pytest.mark.parametrize("body_present", [False, True])
def test_government_article_does_not_treat_navigation_as_a_lead(monkeypatch, body_present):
    url = "https://www.gov.cn/yaowen/liebiao/202612/content_7087933.htm"
    text = "北京市东城区本周完善社区便民服务，并公开事项清单。"
    article = f'<div id="UCAP-CONTENT"><p>{text}</p></div>' if body_present else ""
    html = ('<meta name="firstpublishedtime" content="2026-12-03-18:49:00">'
            '<p>https://www.gov.cn/</p>' + article)
    monkeypatch.setattr(net, "fetch_page", lambda *_args, **_kwargs: Selector(content=html, url=url))
    with net.source_requests() as requests_state:
        detail = enrich.enrich_article(url, "东城区社区服务")
    assert detail["pub_time"] == "2026-12-03 18:49"
    assert detail["first_paragraph"] == (text if body_present else "")
    assert detail["content"] == (text if body_present else "")
    assert bool(requests_state["errors"]) is not body_present


def test_guangming_beijing_resolves_links_from_final_channel_url(monkeypatch):
    source = sources.Gmw()
    section = "https://difang.gmw.cn/bj/"
    source.pages = [section.rstrip("/")]
    html = ('<a href="2026-12/04/content_39138448.htm">北京市东城区举办社区活动</a>'
            '<a href="2026-11/27/content_39138447.htm">北京市东城区推出便民服务</a>')
    monkeypatch.setattr(source, "_get", lambda url: Selector(url=section, content=html))
    items = source.fetch("2026-12-01", "2026-12-04")
    assert [(item["url"], item["pub_date"]) for item in items] == [
        (section + "2026-12/04/content_39138448.htm", "2026-12-04")]


def test_ctnews_accepts_mobile_articles_and_ignores_channel_navigation():
    source = sources.Ctnews()
    link = "https://www.ctnews.com.cn/dongtai/m/content/2026-08/20/content_190993.html"
    assert source._url_ok(link)
    assert not source._url_ok("https://www.ctnews.com.cn/dongtai/node_1824.html")


def test_rmzxb_accepts_current_and_legacy_article_hosts():
    source = sources.Rmzxb()
    for host in ("www.rmzxw.com.cn", "www.rmzxb.com.cn"):
        assert source._url_ok(f"https://{host}/c/2026-12-04/4018512.shtml")


def test_china_daily_uses_beijing_channel_when_search_returns_only_old_articles(monkeypatch):
    link = "https://bj.chinadaily.com.cn/a/202612/04/WS6aa50abee4b09a165c7899d1.html"
    title = "北京市东城区举办社区文化活动"
    monkeypatch.setattr(net, "get_json", lambda *_args, **_kwargs: {
        "content": [{"title": title, "url": link, "publishTime": 1500242340000}]})
    monkeypatch.setattr(net, "fetch_page", lambda url: Selector(
        url=url, content=f'<a href="{link}">{title}</a>'))
    items, status = sources.collect_source(sources.ChinaDailySearch(), "2026-12-04", "2026-12-04")
    assert not status["error"]
    assert [(item["url"], item["pub_date"], item["trusted_search"]) for item in items] == [
        (link, "2026-12-04", False)]


def test_zhonggulou_novel_does_not_match_the_landmark():
    assert not sources.is_dongcheng("北京全民阅读活动", "从《钟鼓楼》等作品寻找灵感")[0]
    assert sources.is_dongcheng("北京钟鼓楼开放夜间参观")[1] == "钟鼓楼"


@pytest.mark.parametrize("different_title", [False, True])
def test_china_com_detail_page_reads_its_same_title_article(monkeypatch, different_title):
    url = "http://www.china.com.cn/txt/2026-12/03/content_118799481.shtml"
    original = "http://www.china.com.cn/2026-12/03/content_118799204.shtml"
    title = "西兴隆街展现老城更新面貌"
    lead = "本期节目带您走进北京市东城区西兴隆街，感受老城更新。"

    def fetch(address, **_options):
        if address == url:
            html = f'<title>稿件详情</title><script>var linkContent = "{original}";</script>'
        else:
            assert address == original
            headline = "其他频道消息" if different_title else title
            html = f"<h1>{headline}</h1><article><p>{lead}</p></article>"
        return Selector(url=address, content=html)

    monkeypatch.setattr(net, "fetch_page", fetch)
    detail = enrich.enrich_article(url, title)
    assert detail["first_paragraph"] == ("" if different_title else lead)
    assert detail.get("original_url", "") == ("" if different_title else original)


def test_district_publishers_are_excluded_but_external_coverage_is_kept(monkeypatch, fresh_db):
    title = "东城区社区优化调整最新名单"
    platform = "https://xinwen.bjd.com.cn/content/"
    district = platform + "s6940d0bbd5de2ba1d6986209.html"
    external = platform + "s6940d0bbd5de2ba1d6986210.html"
    portal = "https://www.bjdch.gov.cn/ywdt/jddt/202612/t20261202_4962419.html"
    sample = "http://bjdcweb.bjnews.com.cn/dc_h5/main/index.html#/detail/1/1795953530180547"
    fetched = []

    def fetch(url, **_options):
        fetched.append(url)
        assert url in (district, external)
        source, footer = (("北京号", "北京东城官方发布") if url == district
                          else ("北京日报客户端", "稿件提及北京东城公众号。"))
        return Selector(
            url=url, content=f'<meta name="pubdate" content="2025-12-16">'
            f'<h1>{title}</h1><span class="source">来源：{source}</span>'
            f'<article><p>北京市东城区最近调整社区规模，优化基层服务布局。</p>'
            f'<p>{footer}</p></article>')

    monkeypatch.setattr(net, "fetch_page", fetch)
    items = [sources._mk(url, title, "百度资讯", source_key="baidu")
             for url in (district, external, portal, sample)]
    new, _, _, inserted, _, _ = pipeline._store_items(items)
    assert set(fetched) == {district, external}
    assert new == 1 and inserted[0]["url"] == external
    assert inserted[0]["media"] == "北京日报客户端"
    assert not fresh_db.exists_news(district)
    assert publication.is_district_account("北京日报客户端“北京东城”号")
    assert publication.is_district_account("东城生态环境")
    assert publication.is_district_account("前门街道办事处")
    assert not publication.is_district_account("北京号")
    assert not publication.is_district_account("北京日报客户端")
    assert not publication.excluded_publisher({"url": "https://bjdch.gov.cn.example.com/news"})


def test_beijing_app_and_time_discover_public_article_links(monkeypatch):
    bjd = sources.BeijingDailyApp()
    btime = sources.BeijingTime()
    app_url = "https://peking.bjd.com.cn/content/s6b097476e4b0e42f8f03701e.html"
    desktop_url = "https://item.btime.com/45nlp5rdo7b9e89molrdo0aoh8n"
    mobile_url = "https://m.btime.com/item/248e9r73mljlgn9q9l8immm4c8p"
    content = "".join(f'<a href="{url}">北京东城区一处旧书市集开放</a>'
                      for url in (app_url, desktop_url, mobile_url, "https://www.btime.com/local/110000"))
    monkeypatch.setattr(net, "fetch_page", lambda url, **_: Selector(content=content, url=url))
    assert [item["url"] for item in bjd.fetch()] == [app_url]
    assert [item["url"] for item in btime.fetch()] == [desktop_url, mobile_url]


def test_beijing_time_reads_program_clips_from_the_public_list(monkeypatch):
    source = sources.BeijingTime()
    identifier = "21qa3svb5fn8anmv63cbc9cjav9"
    url = "https://item.btime.com/" + identifier
    list_id = "btv_fixture_wonderful"
    markup = f'<script>App.data = {{columnData: {{"jcpd":"{list_id}"}}}};</script>'
    monkeypatch.setattr(net, "fetch_page", lambda url, **_: Selector(url=url, content=markup))
    row = {"url": url, "gid": identifier, "data": {"title": "宣讲团首场报告会走进东城区",
           "pdate_ymdhis": "2026-12-03 13:44:28", "source": "都市阳光"}}

    def feed(request_url):
        assert f"list_id={list_id}" in request_url
        return {"errno": 0, "data": {"list": [row, {**row, "gid": "unverified"}]}}

    monkeypatch.setattr(net, "fetch_json_page", feed)
    [item] = source.fetch("2026-12-03", "2026-12-03")
    assert (item["url"], item["pub_time"], item["publisher"]) == (url, "2026-12-03 13:44", "都市阳光")


def test_youth_app_follows_the_public_pagination_cursor_and_reads_text(monkeypatch, fresh_db):
    source = sources.BeijingYouthApp()
    monkeypatch.setattr(source, "channels", (68,))
    identifier = "6801991"
    title = "北京东城美食打卡地图发布"
    lead = "东城区发布覆盖多处商圈与街巷的美食打卡地图。"
    share = f"https://app.bjtitle.com/5620/newshow.php?newsid={identifier}&typeid=68"
    article = f"https://app.bjtitle.com/pc/detail.php?newsid={identifier}"
    cursor = "1796359953"
    first = {"newsId": "6802150", "newsCTime": cursor,
             "detailLink": share.replace(identifier, "6802150"), "newsTitle": "北京各区工作动态"}
    second = {"newsId": identifier, "newsCTime": "1796276668", "detailLink": share,
              "newsTitle": title, "content": lead, "publisher": source.media}
    monkeypatch.setattr(net, "fetch_json_page", lambda url: {"data": [second if f"begin={cursor}" in url else first]})
    page = Selector(url=article, content=f'<div class="detail-title">{title}</div><div class="detail-time">2026-12-03</div>'
                    f'<div class="detail-content"><p>{lead}</p></div>')
    monkeypatch.setattr(net, "fetch_page", lambda url, **_: page if url == article else None)
    items = source.fetch("2026-12-03", "2026-12-03")
    assert len(items) == 1 and items[0]["url"] == article
    assert pipeline._store_items(items, date_from="2026-12-03", date_to="2026-12-03")[0] == 1
    assert fresh_db.exists_news(share)
    [stored] = fresh_db.report_rows("2026-12-03", "2026-12-03")
    assert stored["pub_time"] == "2026-12-03 13:44"


def test_bjnews_search_uses_public_description_and_checks_the_original_lead(monkeypatch, fresh_db):
    source = sources.Bjnews()
    monkeypatch.setattr(source, "pages", ())
    monkeypatch.setattr(source, "queries", ("东城区",))
    external, district, incidental = "1796352060169539", "1796053010019772", "1796352060169540"
    description = "这场演出由<em>东城区</em>的戏剧团体参与主办。"

    def search(url):
        assert "ft=1" in url
        return {"status": True, "data": {"data": [
            {"_source": {"uuid": identifier, "title": "地区青年戏剧交流周开幕",
                         "publish_time": "2026-12-04 10:40:58", "xjh_info": {"name": name}},
             "highlight": {"content": description}}
            for identifier, name in ((external, ""), (district, "东教印象"), (incidental, ""))]}}

    monkeypatch.setattr(net, "fetch_json_page", search)
    def article(url, **_options):
        lead = "东城区青年戏剧团体在前门举办剧目首演活动。" if external in url else "多个区的剧团参加本年度行业交流活动。"
        return Selector(url=url, content=f'<h1>地区青年戏剧交流周开幕</h1><article><p>{lead}</p></article>')

    monkeypatch.setattr(net, "fetch_page", article)
    items = source.fetch("2026-12-04", "2026-12-04")
    item, other = items
    assert external in item["url"] and item["summary"] == "这场演出由东城区的戏剧团体参与主办。"
    assert len(sources.filter_dongcheng(items)[0]) == 2
    assert pipeline._store_items(items, date_from="2026-12-04", date_to="2026-12-04")[0] == 1
    assert fresh_db.exists_news(item["url"]) and not fresh_db.exists_news(other["url"])


def test_bjnews_uses_paginated_channel_when_search_is_rejected(monkeypatch):
    source = sources.Bjnews()
    monkeypatch.setattr(source, "pages", ("https://www.bjnews.com.cn/beijing",))
    search_calls, list_calls = [], []
    article = "https://www.bjnews.com.cn/detail/1796200531129408.html"

    def reject(url):
        search_calls.append(url)
        net.record_request("HTTP 405：s.bjnews.com.cn/bjnews/getlist")

    def fetch(url, **_options):
        list_calls.append(url)
        content = (f'<a href="{article}">一日东城，雨儿胡同的晨跑</a>' if url.endswith("/2.html")
                   else '<a class="last" href="/beijing/2.html">下一页</a>')
        return Selector(url=url, content=content)

    monkeypatch.setattr(net, "fetch_json_page", reject)
    monkeypatch.setattr(net, "fetch_page", fetch)
    [item], result = sources.collect_source(source)
    assert len(search_calls) == 1 and len(list_calls) == 2
    assert item["url"] == article and result["partial"]


def test_beijing_daily_pages_keep_original_and_exclude_district_accounts(monkeypatch, fresh_db):
    bjd = sources.BeijingDailyApp()
    monkeypatch.setattr(bjd, "columns", bjd.columns[:1])
    article = "https://xinwen.bjd.com.cn/content/s6b1245a4e4b039a8e2f46221.html"
    district = "https://xinwen.bjd.com.cn/content/s6b1126cfd5de4aef0112388e.html"
    mirror = "https://news.bjd.com.cn/2026/12/04/12054349.shtml"
    title = "东城群众文化展演季收官"
    lead = "东城区第四十届群众文化展演季闭幕式暨志愿者日活动举行。"
    visited = []

    def fetch(url, **_options):
        if "/mini/stories.json" in url:
            first = "/pages/0/" in url
            visited.append(0 if first else 1)
            row = {"storyType": "COMPO", "title": title, "url": district if first else article,
                   "publishTime": "2026-12-04T04:46:27.653+0000", "source": "北京日报客户端"}
            if first:
                row.update(source="北京号", mpsPublisher={"name": "北京东城官方发布"})
            data = {"code": 0, "data": {"uuid": bjd.columns[0], "storyList": [row]}}
            return SimpleNamespace(body=json.dumps(data).encode("utf-8"))
        if url in bjd.pages:
            return Selector(url=url, content=f'<a href="{mirror}">{title}</a>')
        assert url == article
        return Selector(url=url, content=f'<h1>{title}</h1><article><p>{lead}</p></article>')

    monkeypatch.setattr(net, "fetch_page", fetch)
    [item], report = sources.collect_source(bjd, "2026-12-04", "2026-12-04", max_pages=2)
    assert visited == [0, 1]
    assert report["error"] == "" and item["url"] == article and item["pub_time"] == "2026-12-04 12:46"
    noise = [sources._mk(f"https://outside.example/{i}", "今日市民阅读活动", bjd.media, source_key=bjd.key)
             for i in range(pipeline.config.BODY_SCAN_PER_SOURCE)]
    monkeypatch.setattr(pipeline.config, "BODY_SCAN_PER_SOURCE", 1)
    assert pipeline._store_items([*noise, item], date_from="2026-12-04", date_to="2026-12-04")[0] == 1
    assert fresh_db.exists_news(article)


def test_beijing_study_reads_the_humanities_archive_and_reuses_its_index(monkeypatch):
    identifier = "2329003816532087117"
    link = f"detail.html?jsonp=https://{publication.STUDY_BEIJING_CDN}/data/app/{identifier}.js"
    calls = []

    def fetch(url, **_options):
        if url == xuexi.BEIJING_HUMANITIES:
            calls.append(url)
            data = {"channelId": 1000398, "channelTitle": "人文京彩", "items": [
                {"url": link, "itemId": identifier, "itemTitle": "北京隆福寺的书店",
                 "insertTime": "2026-12-03 16:04:38"}]}
        else:
            data = {"slots": [{"components": [{"itemId": "10189523586781757535", "title": "东城稿件",
                    "link": link.replace(identifier, "10189523586781757535")}]}]}
        return SimpleNamespace(url=url, body=json.dumps(data).encode("utf-8"))

    monkeypatch.setattr(xuexi, "_humanities_cache", (0, ()))
    monkeypatch.setattr(net, "fetch_page", fetch)
    archive_url = publication.study_article_url(identifier, True)
    assert dict(xuexi.beijing_articles("2026-12-02"))[archive_url] == "北京隆福寺的书店"
    assert archive_url not in dict(xuexi.beijing_articles("2026-12-04"))
    assert calls == [xuexi.BEIJING_HUMANITIES]


def test_beijing_union_reads_list_and_paper_attribution_without_an_edition(monkeypatch, fresh_db):
    source = sources.BeijingUnionNews()
    title = "国家自然博物馆科普电影启幕"
    path = "/content/s6b1127a8e4b04a53d75dda19.html"
    lead = "面向青少年的科普影片在国家自然博物馆首次放映。"
    rows = [{"title": title, "url": path, "source": "劳动午报",
             "publishTime": "2026-12-02T18:04:00.000+0000"},
            {"title": "东城区工会活动消息", "url": path.replace("a19", "a20"),
             "source": "北京市东城区总工会", "publishTime": "2026-12-03T18:01:00+08:00"}]

    def fetch(url, **_options):
        if url in source.pages:
            return Selector(content=f"<script>var story = {json.dumps(rows)};</script>", url=url)
        return Selector(url=url, content=f'<input class="story-title" type="hidden" value="{title}">'
                        f'<div class="story-title">{title}</div>'
                        '<div class="story-content"><div>2026-12-03 02:04:00</div>'
                        '<div>来源: 劳动午报</div></div><p>导航文字缺少正文依据。</p>'
                        f'<div id="storyContent" class="story-content"><p>{lead}</p></div>')

    monkeypatch.setattr(net, "fetch_page", fetch)
    assert source.fetch("2026-12-02", "2026-12-02") == []
    [item] = source.fetch("2026-12-03", "2026-12-03")
    assert (item["publisher"], item["pub_time"]) == ("劳动午报", "2026-12-03 02:04")
    detail = enrich.enrich_article(item["url"], title)
    assert detail["page_title"] == title
    assert (detail["publisher"], detail["pub_time"], detail["first_paragraph"]) == (
        "劳动午报", "2026-12-03 02:04", lead)
    assert pipeline._store_items([item], date_from="2026-12-03", date_to="2026-12-03")[0] == 1
    [row] = fresh_db.report_rows("2026-12-03", "2026-12-03")
    assert publication.display_media(row) == "北京工会新闻客户端（劳动午报）"
    assert not row["edition"]


def test_beijing_union_uses_an_explicit_labor_paper_edition(monkeypatch, fresh_db):
    url = "https://bjgh.bjszghrmtzx.com/content/s6a3d28a7e4b0bf69bca64770.html"
    title = "东城区劳动争议调解交流活动举行"
    page = Selector(url=url, content=f'<div class="newsletter">第03版：本市</div>'
                    f'<div class="story-title">{title}</div>'
                    '<div class="story-content"><div>劳动午报</div><div></div>'
                    '<div>2026-06-26 00:00:00</div></div>'
                    '<div id="storyContent"><p>东城区近日举办劳动争议调解交流活动。</p></div>')
    monkeypatch.setattr(net, "fetch_page", lambda *_args, **_options: page)
    item = sources._mk(url, title, "百度资讯", source_key="baidu")
    assert pipeline._store_items([item], date_from="2026-06-26", date_to="2026-06-26")[0] == 1
    assert fresh_db.exists_news(url)
    assert pipeline._store_items([item], date_from="2026-06-26", date_to="2026-06-26")[0] == 0
    [row] = fresh_db.report_rows("2026-06-26", "2026-06-26")
    assert (row["media"], row["edition"], row["pub_time"]) == ("劳动午报", "第03版：本市", "2026-06-26")
    assert publication.edition_number(row["edition"]) == 3


def test_beijing_study_reads_public_data_and_filters_the_actual_publisher(monkeypatch, fresh_db):
    external, district, subject, old = ("10189523586781757534", "10189523586781757535",
                                       "10189523586781757536", "10189523586781757537")
    cdn = f"https://{publication.STUDY_BEIJING_CDN}"
    index_rows = [
        {"itemId": identifier, "title": f"东城区文章 {identifier[-2:]}",
         "link": f"{path}?channel_id=1000262&jsonp={cdn}/data/app/{identifier}.js"}
        for identifier, path in ((external, "detail.html"), (district, "detail.html"),
                                 (subject, "special.html"), (old, "detail.html"))]
    lead = "中国儿童艺术剧院的演出在东城区举行。"

    def fetch(url, **_options):
        if url == xuexi.BEIJING_INDEX:
            data = {"slots": [{"components": [{"channelName": "古都新貌", "items": index_rows}]}]}
            raw = json.dumps(data)
        else:
            identifier = url.removeprefix(f"{cdn}/data/app/").removesuffix(".js")
            assert identifier in (external, district, old)
            data = {"identity": {"item_id": identifier}, "title": f"东城区文章 {identifier[-2:]}",
                    "publish_time": "2026-12-02 11:24:56" if identifier == old else "2026-12-03 11:24:56",
                    "show_source": "东城区通讯站" if identifier == district else "中国儿童艺术剧院",
                    "orig_source": "北京学习平台", "content": f"<p>{lead}</p>"}
            raw = f"callback({json.dumps(data)});"
        return SimpleNamespace(url=url, body=raw.encode("utf-8"))

    monkeypatch.setattr(net, "fetch_page", fetch)
    items = sources.BeijingStudy().fetch()
    assert [publication.study_article_id(item["url"]) for item in items] == [external, district, old]
    assert len({fresh_db.url_key(item["url"]) for item in items}) == 3
    new, _, _, inserted, _, _ = pipeline._store_items(items, date_from="2026-12-03", date_to="2026-12-03")
    assert new == 1 and inserted[0]["first_paragraph"] == lead
    [row] = fresh_db.report_rows("2026-12-03", "2026-12-03")
    assert publication.display_media(row) == "学习强国（中国儿童艺术剧院）"
    assert row["pub_time"] == "2026-12-03 11:24"
    assert fresh_db.exists_news(f"https://article.xuexi.cn/html/{external}.html")
    assert not fresh_db.exists_news(items[1]["url"])
    assert not fresh_db.exists_news(items[2]["url"])


def test_time_video_uses_own_publication_time_and_program_without_inventing_a_lead(monkeypatch, fresh_db):
    item_id = "248e9r73mljlgn9q9l8immm4c8p"
    url = "https://m.btime.com/item/" + item_id
    title = "赓续长征血脉 东城区退役军人局开展主题党日活动"
    data = json.dumps({
        "gid": item_id, "type": "video", "news_source": "都市阳光",
        "title": title, "publish_time": "2026-11-25 14:06:50", "content": [],
    })
    page = Selector(
        url=url, content=f'<meta name="description" content="{title},BRTV">'
        f'<script>App.data = extend(App.data, {{page_data: {data}}});</script>'
        f'<h1>{title}</h1><p>这里是播放器附近的推荐说明，不能当作正文。</p>')
    monkeypatch.setattr(net, "fetch_page", lambda *_args, **_kwargs: page)
    detail = enrich.enrich_article(url, title)
    assert detail["publisher"] == "都市阳光"
    assert detail["pub_date"] == "2026-11-25"
    assert detail["first_paragraph"] == "" and detail["summary"] == ""
    item = sources._mk(url, title, "北京时间", source_key="btime")
    new, *_ = pipeline._store_items([item], date_from="2026-11-23", date_to="2026-11-29")
    assert new == 1
    [row] = fresh_db.report_rows("2026-11-23", "2026-11-29")
    assert row["publisher"] == "都市阳光" and row["media"] == "北京时间"


def test_beijing_number_reads_account_in_its_author_block_and_local_date(monkeypatch):
    article_id = "s6940d0bbd5de2ba1d6986209"
    url = f"https://xinwen.bjd.com.cn/content/{article_id}.html"
    payload = json.dumps({"id": article_id, "source": "北京号",
                          "publishTime": "2025-12-15T18:05:00.000+0000",
                          "publisher": {"name": "值班编辑"}})
    page = Selector(
        url=url, content=f"<script>var storyInfo = {payload};</script><h1>东城社区调整</h1>"
        '<span>来源: 北京号</span><div class="bjh-author"><span>作者：</span>'
        '<p>北京东城官方发布</p></div><article><p>东城区近日调整部分社区服务范围。</p></article>')
    monkeypatch.setattr(net, "fetch_page", lambda *_args, **_kwargs: page)
    detail = enrich.enrich_article(url, "东城社区调整")
    assert (detail["pub_date"], detail["pub_time"]) == ("2025-12-16", "2025-12-16 02:05")
    assert detail["media"] == "北京日报客户端（北京号）"
    assert publication.excluded_publisher({"url": url, **detail})


def test_labor_paper_uses_issue_index_and_labeled_page_navigation(monkeypatch):
    source = sources.LaborEpaper()
    monkeypatch.setattr(source, "_cache", {})
    base = "https://ldwb.workerbj.cn/content/2026-06/26/"
    first, next_page = base + "node_2.htm", base + "node_17.htm"
    title = "东城区总工会凝聚起职工干事创业强大合力"
    pages = {
        source.index: f'<a href="{first}">2026年6月26日《劳动午报》</a>',
        first: f'<a href="node_2.htm">第01版：头版</a><a href="node_17.htm">第04版：工会</a>'
               f'<a href="content_123.htm">{title}</a>',
        next_page: f'<a href="content_123.htm">{title}</a>',
    }
    monkeypatch.setattr(net, "fetch_page", lambda url, **_: Selector(content=pages[url], url=url))
    items, status = sources.collect_source(source, "2026-06-26", "2026-06-26")
    assert not status["error"]
    assert [(item["edition"], item["title"]) for item in items] == [
        ("第01版：头版", title), ("第04版：工会", title)]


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
    assert source._url_ok("https://www.news.cn/culture/20260729/12c0cedaea0349efa393bc64b81474a7/c.html")
