from datetime import date, datetime, timedelta
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import pytest
import requests
from curl_cffi import CurlECode, CurlError
from openpyxl import load_workbook
from scrapling import Selector

from dcnews import config, db, enrich, exporter, health, keywords, net, pipeline, sources


def _item(url, title, day="", source="test"):
    return sources._mk(url, title, "测试媒体", day, day, "", source)


def _article_page(fragment):
    html = f"<html><body><article>{fragment}</article></body></html>"
    page = Selector(content=html)
    return SimpleNamespace(
        html_content=html, css=page.css, get_all_text=page.get_all_text,
    )


class NoResponse(sources.ListSource):
    key = "offline"
    pages = ("https://example.com/offline",)

    def _get(self, url):
        return None


class Empty(sources.ListSource):
    key = "empty"
    pages = ("https://example.com/empty",)

    def _get(self, url):
        return Selector(content="<html><p>没有新稿件</p></html>")


def test_source_checkout_keeps_existing_data_root(monkeypatch):
    monkeypatch.delenv("DCNEW_HOME")
    assert Path(config._resolve_home()) == Path(__file__).resolve().parents[1]


def test_failed_requests_do_not_refresh_monitor_checkpoint(monkeypatch, fresh_db):
    previous = "2026-01-01 12:00:00"
    fresh_db.set_state("last_heartbeat", previous)
    monkeypatch.setattr(sources, "ALL_SOURCES", [NoResponse()])
    result = pipeline.run_cycle()
    assert (result["complete"], result["failed"], result["heartbeat"]) == (0, 1, "")
    assert fresh_db.get_state("last_heartbeat") == previous

    monkeypatch.setattr(sources, "ALL_SOURCES", [NoResponse(), Empty()])
    results, summary = health.check_all()
    assert (summary["alive"], summary["degraded"], summary["failed"]) == (1, 1, 1)
    assert {r["key"]: r["count"] for r in results} == {"offline": -1, "empty": 0}


def test_partial_request_failure_preserves_candidates(monkeypatch):
    ok = Selector(content='<a href="/news/article.html">北京东城区举办文化活动</a>')
    ok.status = 200
    failed = SimpleNamespace(status=503)
    monkeypatch.setattr(net, "get_fetcher", lambda: SimpleNamespace(
        get=lambda url, **_kwargs: ok if url.endswith("ok") else failed))
    monkeypatch.setattr(net.time, "sleep", lambda _seconds: None)

    class Mixed(sources.ListSource):
        key = "mixed"
        media = "测试媒体"
        domain = "example.com"
        pages = ("https://example.com/ok", "https://example.com/offline")

    items, outcome = sources.collect_source(Mixed())
    assert len(items) == 1
    assert outcome["partial"]
    assert "HTTP 503" in outcome["error"]


def test_health_distinguishes_listing_from_readable_articles(monkeypatch):
    class Sample:
        key = "sample"

        def fetch(self, *_a):
            return [_item(f"https://example.com/{i}", f"北京市东城区文化新闻 {i}")
                    for i in range(5)]

    calls = []

    def body(url, *_args, **_kwargs):
        calls.append(url)
        return {"first_paragraph": "东城区居民今天参加展览。" if url.endswith("/1") else "",
                "verified_clip": url.endswith("/2")}

    monkeypatch.setattr(sources, "ALL_SOURCES", [Sample()])
    monkeypatch.setattr(health, "enrich_article", body)
    [result], summary = health.check_all(workers=1)
    assert (result["count"], result["hits"], result["body_readable"], result["body_sampled"]) == (5, 5, 1, 3)
    assert (result["undated_candidates"], result["verified_clips"]) == (5, 1)
    assert summary["with_body"] == 1 and len(calls) == 3


def test_text_only_sources_do_not_insert_candidates_without_a_lead(fresh_db, monkeypatch):
    good = _item("https://example.com/good", "北京市东城区举办社区展览", source="baidu")
    blocked = _item("https://example.com/blocked", "北京市东城区举办社区舞会", source="baidu")
    monkeypatch.setattr(
        pipeline, "_check_body", lambda item, _stop: {"first_paragraph": "东城区举办文化活动。"}
        if item is good else {})
    count, _, _, _, _, failed = pipeline._store_items([good, blocked])
    assert (count, failed) == (1, 1)
    assert [row["url"] for row in fresh_db.search_news()] == [good["url"]]


def test_forbidden_search_is_not_retried_and_keeps_other_results(monkeypatch):
    calls = []

    def post(url, *, json, **_kwargs):
        calls.append(json["word"])
        response = requests.Response()
        response.url = url
        response.status_code = 403 if json["word"] == "北京东城" else 200
        response._content = b'{"data":{"list":[{"contId":123,"name":"Beijing Dongcheng"}]}}'
        return response

    monkeypatch.setattr(net, "get_session", lambda: SimpleNamespace(post=post))
    items, outcome = sources.collect_source(sources.ThepaperSearch(), max_pages=1)
    assert calls == ["北京东城", "东城区"]
    assert len(items) == 1 and outcome["partial"]
    assert "HTTP 403：api.thepaper.cn/search/web/news" in outcome["error"]


def test_missing_beijing_youth_daily_weekend_edition(monkeypatch):
    paper = sources.BjdEpaperSource("test_bjqn", "bqbdzb.bjd.com.cn", "bjqn", "北京青年报")
    checked = []

    def get(url, **_kwargs):
        checked.append(url)
        response = requests.Response()
        response.status_code = 404
        response.url = url
        return response

    monkeypatch.setattr(net, "get_session", lambda: SimpleNamespace(get=get))
    _, weekend = sources.collect_source(paper, "2026-10-31", "2026-10-31")
    _, weekday = sources.collect_source(paper, "2026-11-02", "2026-11-02")
    assert len(checked) == 2
    assert not weekend["error"]
    assert "HTTP 404：" in weekday["error"]


def test_certificate_fallback_keeps_verification_and_reports_failure(monkeypatch):
    url = "https://example.com/news?sign=private"
    options = []

    def fail(*_args, **_kwargs):
        raise CurlError("untrusted issuer", code=CurlECode.PEER_FAILED_VERIFICATION)

    class VerifiedSession:
        def __init__(self, **kwargs):
            options.append(kwargs)

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        get = fail

    monkeypatch.setattr(net.sys, "platform", "win32")
    monkeypatch.setattr(net, "CurlSession", VerifiedSession)
    monkeypatch.setattr(net, "get_fetcher", lambda: SimpleNamespace(get=fail))
    with net.source_requests() as outcome:
        assert net.fetch_page(url) is None
    assert len(options) == 1
    assert options[0]["verify"] is True
    assert options[0]["curl_options"][net.CurlOpt.SSL_OPTIONS] == 1 << 4
    assert outcome["errors"] == ["TLS 证书验证失败：example.com/news"]


@pytest.mark.parametrize("fragment", [
    "<h1>测试稿件</h1><p>发布日期：2026-10-22 09:30</p>",
    "<h1>测试稿件</h1><time datetime='2026-10-22T09:30:00+08:00'></time>",
    "<h1>测试稿件</h1><p>2026-10-22 09:30 来源：测试媒体</p>",
])
def test_article_dates_without_meta(monkeypatch, fragment):
    monkeypatch.setattr(net, "fetch_page", lambda *_args, **_kwargs: _article_page(fragment))
    result = enrich.enrich_article("https://example.com/article", "测试稿件")
    assert result["pub_time"] == "2026-10-22 09:30"


def test_body_only_match_and_no_repeat_for_unmatched(monkeypatch, fresh_db):
    today = date.today().isoformat()
    items = [_item(f"https://example.com/{n}", "居民服务方案公布") for n in (1, 2)]
    checked = []

    def fetch(url, *_args, **_kwargs):
        checked.append(url)
        text = "北京市东城区公布了居民服务方案。" if url.endswith("/2") else "居民服务方案已经公布。"
        return _article_page(f"<p>发布时间：{today}</p><p>{text}</p>")

    monkeypatch.setattr(net, "fetch_page", fetch)
    monkeypatch.setattr(sources, "run_all", lambda **_kwargs: (
        items, {"test": {"count": 2, "partial": False, "error": ""}}))
    assert pipeline.run_cycle()["new"] == 1
    assert pipeline.run_cycle()["new"] == 0
    assert len(checked) == 2
    [article] = fresh_db.search_news()
    assert article["url"].endswith("/2")
    assert article["pub_date"] == today


def test_backfill_limit_report_and_resume(monkeypatch, fresh_db):
    today = date.today()
    first = (today - timedelta(days=220)).isoformat()
    monkeypatch.setattr(sources, "ALL_SOURCES", [Empty()])
    fresh_db.set_state("last_heartbeat",
                       (datetime.now() - timedelta(days=2)).isoformat(sep=" ", timespec="seconds"))
    assert pipeline.detect_interrupt()[0]
    report = pipeline.resume_backfill(first, should_stop=lambda: True)
    assert report["cancelled"] and report["clipped"]
    assert fresh_db.get_state("pending_backfill") == first
    report = pipeline.resume_backfill(today.isoformat())
    assert report["date_from"] == (today - timedelta(days=config.MAX_BACKFILL_DAYS - 1)).isoformat()
    assert report["sources"]["empty"]["mode"] == "当前入口页"
    assert fresh_db.get_state("pending_backfill") == ""
    assert len(sources.ChinanewsScroll()._pages_for(first, today.isoformat())) == config.MAX_BACKFILL_DAYS


def test_cross_day_title_and_reviewed_filtered_export(fresh_db):
    today = date.today()
    old = (today - timedelta(days=12)).isoformat()
    title = "东城区公告"
    assert fresh_db.insert_news(_item("https://example.com/old", title, old))
    assert fresh_db.insert_news(_item("https://example.com/new", title, today.isoformat()))
    assert not fresh_db.insert_news(_item("https://example.com/dup", title, today.isoformat()))
    assert fresh_db.insert_news(_item("https://example.com/undated", "无日期"))
    assert fresh_db.insert_news(_item("https://example.com/skip", "待复核稿件", old))
    [skip] = fresh_db.search_news("待复核")
    fresh_db.set_report_excluded(skip["id"], True)

    with TemporaryDirectory() as directory:
        path = Path(directory) / "report.xlsx"
        assert exporter.export_range(old, old, out_path=path) == path
        workbook = load_workbook(path, read_only=True)
        try:
            rows = list(workbook.active.values)
            assert len(rows) == 3
            assert rows[2][3] == title
        finally:
            workbook.close()
    assert exporter.export_range(text="无日期") is None
    assert exporter.export_range(media="其他媒体") is None
    fresh_db.set_report_excluded(skip["id"], False)
    assert len(db.report_rows(old, old)) == 2


def test_old_database_migrates_paper_pages_and_hides_district_publications(tmp_path, monkeypatch):
    path = tmp_path / "prior.db"
    day = "2023-01-01"
    title = "东城区总工会凝聚起职工干事创业强大合力"
    original = "https://ldwb.workerbj.cn/content/2023-01/01/content_123.htm"
    official = "https://www.bjdch.gov.cn/ywdt/dcyw/202301/t20230101_1234.html"
    legacy = sqlite3.connect(path)
    with legacy:
        legacy.execute(
            """CREATE TABLE news (
                 id INTEGER PRIMARY KEY, url_hash TEXT UNIQUE, url TEXT, title TEXT, media TEXT,
                 source_key TEXT, pub_date TEXT, pub_time TEXT, summary TEXT, keyword TEXT,
                 match_level INTEGER, units TEXT, category TEXT, fetched_at TEXT
               )""")
        legacy.executemany(
            "INSERT INTO news (url_hash,url,title,media,source_key,pub_date,summary) VALUES (?,?,?,?,?,?,?)",
            [(db.url_key(original), original, title, "劳动午报", "epaper_ldwb", day, "【版面】第01版·头版"),
             (db.url_key(official), official, "东城要闻", "东城区人民政府网", "bjdc_gov", day, "")],
        )
    legacy.close()
    db.reset_conn()
    monkeypatch.setattr(config, "DB_PATH", str(path))
    try:
        db.init_db()
        [old] = db.report_rows(day, day)
        assert old["edition"] == "第01版·头版"
        assert db.get_conn().execute("SELECT COUNT(*) FROM news").fetchone()[0] == 2
        assert db.dashboard_stats()["total"] == 1
        candidate = {"url": original, "title": title, "media": "劳动午报", "pub_date": day}
        assert not db.insert_news({**candidate, "edition": "第1版"})
        assert db.insert_news({**candidate, "edition": "第4版", "position": "头条"})
        assert len(db.report_rows(day, day)) == 2
        db.init_db()
        assert len(db.report_rows(day, day)) == 2
    finally:
        db.reset_conn()


def test_report_retains_two_paper_pages_and_links_titles(fresh_db, tmp_path):
    day = "2023-01-01"
    title = "东城区总工会凝聚起职工干事创业强大合力"
    article = {
        "url": "https://ldwb.workerbj.cn/content/2023-01/01/content_123.htm",
        "title": title, "media": "劳动午报", "pub_date": day, "source_key": "epaper_ldwb",
        "category": "综合", "units": ["东城区总工会"],
    }
    assert fresh_db.insert_news({**article, "edition": "第01版：头版"})
    assert fresh_db.insert_news({**article, "edition": "第04版：工会", "position": "头条"})
    assert not fresh_db.insert_news({**article, "url": article["url"] + "?share=1", "edition": "4"})
    report = exporter.export_range(day, day, out_path=tmp_path / "report.xlsx")
    workbook = load_workbook(report)
    try:
        first, fourth = list(workbook.active.iter_rows(min_row=3))
        assert [first[4].value, fourth[4].value] == [1, 4]
        assert [first[5].value, fourth[5].value] == [None, "头条"]
        assert first[6].value == "东城区总工会" and first[9].value is None
        assert all(row[3].value == title and row[3].hyperlink.target == article["url"]
                   for row in (first, fourth))
    finally:
        workbook.close()


@pytest.mark.parametrize(("title", "body", "category"), [
    ("精品旧书展销颇受读者青睐", "王府井建管办参与筹备。", "文化"),
    ("京城元旦假日消费开门红", "报道涉及王府井和新隆福公司。", "消费"),
    ("皇城景山片区加快保护性修缮", "", "城市更新"),
    ("一周消息", "", ""),
])
def test_report_topic_uses_historical_labels(title, body, category):
    assert keywords.match_category(title, body) == category


@pytest.mark.parametrize(("title", "body", "category"), [
    ("东城区举办国际论坛", "", "重大活动"),
    ("东城区推进重点项目签约", "", "经济发展"),
    ("东城区完善公共文化服务", "", "文化建设"),
    ("胡同改造后开放", "", "城市更新"),
    ("东城区开展市容秩序整治", "", "城市管理"),
    ("一周消息", "街道通过接诉即办解决居民反映的问题。", "民生治理"),
    ("以东城故事为主题的网络微短剧上线", "", "涉区网络作品"),
    ("东城城市更新项目集中开工", "活动涉及民生治理。", "城市更新"),
    ("东城区社区举办活动并发布视频", "", ""),
])
def test_report_classifies_priority_topics(title, body, category):
    assert keywords.match_category(title, body) == category


def test_report_export_applies_priority_topics_to_existing_rows(fresh_db, tmp_path):
    day = "2026-11-12"
    title = "街道发布一周消息"
    fresh_db.insert_news({
        "url": "https://example.com/report-update", "title": title, "media": "测试媒体", "pub_date": day,
        "summary": "街道通过接诉即办解决居民反映的问题。", "category": "基层治理",
    })
    report = exporter.export_range(day, day, out_path=tmp_path / "topics.xlsx")
    workbook = load_workbook(report)
    try:
        assert workbook.active["J2"].value == "关键词1"
        assert workbook.active["J3"].value == "民生治理"
        assert workbook.active.max_column == 10
    finally:
        workbook.close()
    assert fresh_db.report_rows(day, day)[0]["category"] == "基层治理"


def test_desktop_restart_resumes_backfill_and_can_exit(monkeypatch, fresh_db):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    qt = pytest.importorskip("PySide6.QtCore")
    widgets = pytest.importorskip("PySide6.QtWidgets")
    from dcnews.gui.app import AppContext
    from dcnews.gui.main_window import MainWindow

    app = widgets.QApplication.instance() or widgets.QApplication([])
    with TemporaryDirectory() as directory:
        ctx = AppContext()
        ctx.settings = qt.QSettings(
            str(Path(directory) / "gui.ini"), qt.QSettings.Format.IniFormat)
        ctx.remember_monitoring(True)
        old = datetime.now() - timedelta(days=2)
        fresh_db.set_state("last_heartbeat", old.isoformat(sep=" ", timespec="seconds"))
        monkeypatch.setattr(sources, "ALL_SOURCES", [NoResponse()])
        window = MainWindow(ctx)
        window.show()
        cycles = []

        def stop_after_cycle(result):
            cycles.append(result)
            qt.QTimer.singleShot(0, window.quit_app)

        ctx.monitor.cycle_finished.connect(stop_after_cycle)
        app.aboutToQuit.connect(window.shutdown)
        timeout = qt.QTimer()
        timeout.setSingleShot(True)
        timeout.timeout.connect(lambda: app.exit(98))
        timeout.start(5000)
        qt.QTimer.singleShot(0, window.resume_monitoring)
        try:
            assert app.exec() == 0
            assert cycles[0]["failed"] == 1
            dashboard = window._pages["dashboard"]
            assert dashboard._backfill_report["date_from"] == old.date().isoformat()
            assert "均未成功" in dashboard._note.text()
            assert window._shutdown_done
            assert fresh_db.get_state("pending_backfill") == old.date().isoformat()
        finally:
            timeout.stop()
            app.aboutToQuit.disconnect(window.shutdown)
            window.shutdown()
