import pytest
from scrapling import Selector
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

from dcnews import enrich, legal_history, net, pipeline, sources, tkww_history


@pytest.mark.parametrize(("source", "root", "paths", "article"), [
    (sources.ChinanewsBeijing(), "https://www.bj.chinanews.com.cn",
     ("/focus/1.html", "/focus/2.html", "/focus/3.html"), "/news/2026/1112/104001.html"),
    (sources.Ctnews(), "https://www.ctnews.com.cn",
     ("/huanqiu/node_1833.html", "/huanqiu/node_1833_2.html", "/huanqiu/node_1833_3.html"),
     "/huanqiu/content/2026-11/12/content_194281.html"),
    (sources.Gmw(), "https://difang.gmw.cn",
     ("/bj/node_12792.htm", "/bj/node_12792_2.htm", "/bj/node_12792_3.htm"),
     "/bj/2026-11/12/content_39138448.htm"),
    (sources.BeijingBusinessNews(), "https://www.bbtnews.com.cn",
     ("/chuizhipd/chanjingzx/lvyoupd/", "/chuizhipd/chanjingzx/lvyoupd/2.shtml",
      "/chuizhipd/chanjingzx/lvyoupd/3.shtml"), "/2026/1112/613086.shtml"),
])
def test_backfill_follows_native_pages_beyond_second_page(monkeypatch, source, root, paths, article):
    seen = []
    first, second, third = [root + path for path in paths]
    pages = {
        first: f'<a href="{second}">2</a>',
        second: f'<a href="{third}">下一页</a>',
        third: f'<a href="{article}">北京市东城区举办夜游活动</a>',
    }

    def get(url):
        seen.append(url)
        return Selector(url=url, content=pages.get(url, "<html></html>"))

    if isinstance(source, sources.ChinanewsBeijing):
        monkeypatch.setattr(source, "pages", [first, root + "/"])
    elif isinstance(source, sources.Gmw):
        monkeypatch.setattr(source, "pages", [root + "/bj/"])
    else:
        monkeypatch.setattr(source, "pages", [first])
    monkeypatch.setattr(source, "_get", get)
    day = "2026-11-12"
    current, _ = sources.collect_source(source, day, day)
    assert not current and third not in seen
    seen.clear()
    bounded, _ = sources.collect_source(source, day, day, max_pages=2)
    assert not bounded and third not in seen
    seen.clear()
    historical, outcome = sources.collect_source(source, day, day, max_pages=3)
    assert not outcome["error"]
    assert all(url in seen for url in (first, second, third))
    assert [(x["url"], x["pub_date"]) for x in historical] == [(root + article, day)]


def test_backfill_does_not_follow_offsite_pagination(monkeypatch):
    source = sources.Ctnews()
    first = source.pages[0]
    seen = []

    def get(url):
        seen.append(url)
        return Selector(url=url, content='<a href="https://example.com/dongtai/node_1824_2.html">下一页</a>')

    monkeypatch.setattr(source, "pages", [first])
    monkeypatch.setattr(source, "_get", get)
    assert source.fetch_history("2026-11-01", "2026-11-20", max_pages=5) == []
    assert seen == [first]


def test_bjd_backfill_checks_publish_date_news_host_and_original_text(monkeypatch, fresh_db):
    source = sources.Bjd()
    day = "2026-11-12"
    article = "https://news.bjd.com.cn/2026/11/12/12011000.shtml"
    calls = []

    def search(url, params):
        assert url == source.archive_search
        calls.append(params["page"])
        if params["page"] == 1:
            rows = [{"title": "北京市东城区刚发布消息", "issue_time": "2026-12-01",
                     "title_url": article, "source_type": "jbw"}]
        else:
            rows = [{"title": "北京市<font>东城区</font>推出文化活动", "issue_time": day,
                     "title_url": "//news.bjd.com.cn/2026/11/12/12011000.shtml", "source_type": "jbw"},
                    {"title": "外链文章", "issue_time": day,
                     "title_url": "https://example.com/2026/11/12/213.shtml", "source_type": "jbw"}]
        return {"code": 200, "data": {"data": rows}}

    monkeypatch.setattr(source, "archive_queries", ("东城区",))
    monkeypatch.setattr(source, "fetch", lambda *_: [])
    monkeypatch.setattr(net, "get_json", search)
    items, outcome = sources.collect_source(source, day, day, max_pages=2)
    assert calls == [1, 2]
    assert not outcome["error"]
    assert [(x["url"], x["title"]) for x in items] == [(article, "北京市东城区推出文化活动")]
    checked = []

    def check_body(item, _):
        checked.append(item["url"])
        return {"first_paragraph": "北京市东城区街道开展社区文化活动。", "pub_date": day}

    monkeypatch.setattr(pipeline, "_check_body", check_body)
    assert pipeline._store_items(items, date_from=day, date_to=day)[0] == 1
    assert checked == [article]


def test_people_uses_the_public_dongcheng_archive(monkeypatch):
    source = sources.PeopleRoot()
    base = "http://bj.people.com.cn"
    archive = base + "/GB/82838/337121/"
    old = base + "/n2/2026/0804/c82838-41658649.html"
    contents = {
        archive + "index1.html": '<a href="index2.html">2</a>',
        archive + "index2.html": f'<a href="{old}">东城龙潭街道成立邻里志愿服务队</a>',
    }
    monkeypatch.setattr(source, "_get", lambda url: Selector(url=url, content=contents.get(url, "<html></html>")))
    assert source.fetch("2026-08-04", "2026-08-04") == []
    rows = source.fetch_history("2026-08-04", "2026-08-04", max_pages=2)
    assert [(item["url"], item["pub_date"]) for item in rows] == [(old, "2026-08-04")]


def test_trs_pager_uses_the_published_page_count_without_executing_javascript(monkeypatch):
    source = sources.BeijingCultureNews()
    section = source.pages[1]
    path = "202608/t20260806_4812003.html"
    checked = []

    def page(url):
        checked.append(url)
        html = (f'<a href="{path}">北京市文化和旅游局赴东城区调研</a>'
                if url.endswith("index_1.html") else '<script>var pageCount = 2;</script>')
        return Selector(url=url, content=html)

    monkeypatch.setattr(source, "pages", [section])
    monkeypatch.setattr(source, "_get", page)
    rows = source.fetch_history("2026-08-06", "2026-08-06", max_pages=10)
    assert checked == [section, section + "index_1.html"]
    assert [item["url"] for item in rows] == [section + path]


def test_legal_daily_uses_labeled_same_date_editions(monkeypatch):
    base = legal_history.BASE + "/20261112/"
    first = base + "Page01TB.htm"
    local = base + "Page02TB.htm"
    article = base + "Articel02002GN.htm"
    checked = []
    html = {
        first: '<a href="Page02TB.htm">下一版</a><a href="Page02TB.htm">第02版：地方新闻</a>'
               '<a href="Page03TB.htm">第03版：公告</a>',
        local: f'<a href="{article}">东城区发布社区司法服务信息</a>'
               '<a href="../20261113/Articel02002GN.htm">次日稿件</a>',
    }

    def page(url, **kwargs):
        checked.append(url)
        return Selector(url=url, content=html[url])

    monkeypatch.setattr(net, "fetch_page", page)
    assert list(legal_history.fetch_issues("2026-11-12", "2026-11-12")) == [
        (article, "东城区发布社区司法服务信息", "2026-11-12", "第02版·地方新闻")]
    assert checked == [first, local]


def test_backfill_body_scan_reaches_older_days_when_recent_day_fills_the_budget(monkeypatch, fresh_db):
    items = [sources._mk(f"https://example.com/{i}", f"便民活动资讯第{i}条", "测试媒体",
                         "2026-11-15", source_key="test") for i in range(30)]
    old = sources._mk("https://example.com/old", "社区推出便民服务项目", "测试媒体",
                      "2026-11-12", source_key="test")
    items.append(old)

    def check_body(item, _):
        return {"content": "北京市东城区社区试点便民服务项目。" if item is old else "社区启动服务项目。"}

    monkeypatch.setattr(pipeline, "_check_body", check_body)
    new, _, _, _, deferred, _ = pipeline._store_items(
        items, date_from="2026-11-12", date_to="2026-11-15", backfill=True)
    assert new == 1 and deferred == 7
    assert fresh_db.search_news()[0]["url"] == old["url"]


def test_btime_archive_uses_older_public_video_pages(monkeypatch):
    source = sources.BeijingTime()
    calls = []
    gid = "277itf8s5sgo71ej7c4ig4f8vc1"
    link = f"https://item.btime.com/{gid}"

    monkeypatch.setattr(source, "pages", ["https://www.btime.com/btv/btvxw_dsyg", "https://www.btime.com/"])
    monkeypatch.setattr(net, "fetch_page", lambda url, **_: Selector(url=url, content=""))
    monkeypatch.setattr(source, "_column_lists", lambda _: ["btv_sample_wonderful"])

    def request(url):
        page = int(parse_qs(urlsplit(url).query)["refresh"][0])
        calls.append(page)
        stamp = "2026-12-04 14:48:59" if page == 1 else "2026-11-10 14:48:59"
        return {"errno": 0, "data": {"page_curret": page, "page_total": 2, "list": [
            {"gid": gid, "url": link, "data": {"pdate_ymdhis": stamp, "title": "东城区选民参加代表选举投票"}}]}}

    monkeypatch.setattr(net, "fetch_json_page", request)
    items, status = sources.collect_source(source, "2026-11-10", "2026-11-10", max_pages=5)
    assert not status["error"] and calls == [1, 2]
    assert [(x["url"], x["pub_date"]) for x in items] == [(link, "2026-11-10")]


def test_daily_paper_index_accepts_only_the_correct_newspaper_and_date(monkeypatch):
    link = "https://www.tkww.hk/epaper/view/newsDetail/2120582228479184896.html"
    template = ('<url><loc>{url}</loc><news:news><news:publication><news:name>{media}</news:name>'
                '</news:publication><news:publication_date>{day}T00:00:00Z</news:publication_date>'
                '<news:title>東城文化活動</news:title></news:news></url>')
    html = ('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
            'xmlns:news="http://www.google.com/schemas/sitemap-news/0.9">'
            + template.format(url=link, media="大公報", day="2026-11-12")
            + template.format(url=link.replace("984896", "984897"), media="香港文匯報", day="2026-11-12")
            + template.format(url=link.replace("984896", "984898"), media="大公報", day="2026-11-13")
            + '</urlset>')
    monkeypatch.setattr(net, "fetch_page", lambda url, **_: SimpleNamespace(body=html.encode("utf-8")))
    assert list(tkww_history.fetch_issues("tkp", "2026-11-12", "2026-11-12")) == [
        (link, "東城文化活動", "2026-11-12", "大公報")]


def test_backfill_fills_dates_from_originals_and_excludes_still_undated_items(monkeypatch, fresh_db):
    items = [sources._mk(f"https://example.com/{x}", f"北京市东城区举办文化活动{x}", "测试媒体",
                         source_key="test") for x in ("dated", "unknown")]

    def details(item, _):
        return {"first_paragraph": "北京市东城区文化活动在社区开展。",
                "pub_date": "2026-11-12" if item["url"].endswith("/dated") else ""}

    monkeypatch.setattr(pipeline, "_check_body", details)
    assert pipeline._store_items(items, date_from="2026-11-12", date_to="2026-11-12", backfill=True)[0] == 1
    assert fresh_db.search_news()[0]["pub_date"] == "2026-11-12"


def test_cyol_backfill_preserves_advanced_search_dates_on_next_page(monkeypatch):
    source = sources.Cyol()
    requests = []
    link = "https://s.cyol.com/articles/2026-11/10/content_WV7Kqxc3.html"
    monkeypatch.setattr(source, "fetch", lambda *_: [])
    monkeypatch.setattr(source, "_search_terms", ("东城区",))

    def fetch(url, encoding, **_):
        query = parse_qs(urlsplit(url).query)
        requests.append(query)
        if len(requests) == 1:
            html = ('<a href="../servlet/SearchServlet.do?pageNo=2&amp;pager.offset=20&amp;op=single">下页</a>'
                    '<a href="https://s.cyol.com/articles/2026-12/04/content_invalid.html">窗口外结果 - 中国青年报</a>')
        else:
            html = f'<a href="{link}">“共享儿女”走红，孝心能不能“外包” - 中国青年报</a>'
        assert encoding == "utf-8"
        return Selector(content=html, url=url)

    monkeypatch.setattr(net, "fetch_page_decoded", fetch)
    rows = source.fetch_history("2026-11-10", "2026-11-16", max_pages=5)
    assert len(requests) == 2 and requests[-1]["pager.offset"] == ["20"]
    assert all(q["op"] == ["adv"] and q["dateFrom"] == ["2026-11-10"] and q["dateEnd"] == ["2026-11-16"]
               for q in requests)
    assert [(item["url"], item["media"], item["pub_date"]) for item in rows] == [
        (link, "中国青年报", "2026-11-10")]


def test_workercn_backfill_uses_same_issue_layout_and_ignores_masthead(monkeypatch):
    source = sources.Workercn()
    root = "https://www.workercn.cn/papers/grrb/2026/11/10/"
    article = root + "2/news-8.html"
    visit = []
    title = "社区工会助力就业服务"
    pages = {root + "1/page.html": '<a href="../2/page.html">02</a><a href="../../09/2/page.html">上一期</a>',
             root + "2/page.html": f'<a href="news-8.html">{title}</a>',
             article: '<footer>本报社址：北京市东城区安德路甲61号</footer>'
             '<div id="ccontent"><p>社区工会为职工组织公共就业服务活动。</p></div>'}
    monkeypatch.setattr(source, "fetch", lambda *_: [])

    def fetch(url, **_):
        visit.append(url)
        return Selector(content=pages[url], url=url)

    monkeypatch.setattr(net, "fetch_page", fetch)
    rows = source.fetch_history("2026-11-10", "2026-11-10", max_pages=10)
    assert [(row["url"], row["media"], row["edition"], row["pub_date"]) for row in rows] == [
        (article, "工人日报", "第02版", "2026-11-10")]
    detail = enrich.enrich_article(article, title)
    assert visit == [root + "1/page.html", root + "2/page.html", article]
    assert detail["first_paragraph"] == "社区工会为职工组织公共就业服务活动。"
    assert "东城区" not in detail["content"]
