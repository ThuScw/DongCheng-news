import json
from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import requests
from scrapling import Selector

from dcnews import enrich, net, pipeline, screening, sources


def _response(content="", status=200, finish_reason="stop"):
    return SimpleNamespace(
        status_code=status,
        json=lambda: {"choices": [
            {"finish_reason": finish_reason, "message": {"content": content}}
        ]},
    )


def _article(url, title):
    return sources._mk(url, title, "测试媒体", date.today().isoformat(),
                       summary="列表摘要只用于关键词初筛", source_key="local")


def _page(lead):
    return Selector(content=f"""
        <html><body>
            <header><p>首页导航和其他稿件不能发给筛查 API</p></header>
            <article>
                <p>发布日期：{date.today().isoformat()} 09:00</p>
                <p>图为今天在活动现场拍摄的照片。</p>
                <p>{lead}</p>
                <p>第二段的材料不能发给筛查 API。</p>
            </article>
        </body></html>
    """)


@pytest.fixture
def api(monkeypatch, dotenv_file):
    mock = Mock()
    dotenv_file.write_text("DEEPSEEK_API_KEY=test-only-deepseek-key\n", encoding="utf-8")
    monkeypatch.setattr(net, "get_session", lambda: SimpleNamespace(post=mock))
    monkeypatch.setattr(screening.time, "sleep", lambda seconds: None)
    return mock


def test_api_payload_and_retry(api):
    api.side_effect = [requests.Timeout(), _response("录入（1）"), _response(" 1\n")]
    gate = screening.NewsScreening.configured()
    assert gate.classify("东城区社区展览开放", "居民自发举办的展览今天开幕。") == 1
    assert api.call_count == 3
    args, kwargs = api.call_args
    assert args == ("https://api.deepseek.com/chat/completions",)
    assert kwargs["headers"]["Authorization"] == "Bearer test-only-deepseek-key"
    assert kwargs["allow_redirects"] is False
    assert kwargs["json"]["model"] == "deepseek-flash"
    assert kwargs["json"]["thinking"] == {"type": "disabled"}
    assert json.loads(kwargs["json"]["messages"][1]["content"]) == {
        "标题": "东城区社区展览开放", "首段正文": "居民自发举办的展览今天开幕。",
    }


def test_invalid_response_is_not_a_decision(api):
    api.return_value = _response("1", finish_reason="length")
    with pytest.raises(screening.ScreeningUnavailable):
        screening.NewsScreening.configured().classify("标题", "首段")
    assert api.call_count == screening.ATTEMPTS


def test_verified_video_is_screened_only_by_title(api, fresh_db, monkeypatch):
    title = "东城区退役军人局开展主题党日活动"
    item = sources._mk("https://item.btime.com/248e9r73mljlgn9q9l8immm4c8p", title,
                       "北京时间", date.today().isoformat(), source_key="btime")
    fetch = Mock(return_value={"first_paragraph": "", "verified_clip": True, "publisher": "都市阳光"})
    monkeypatch.setattr(pipeline, "_check_body", fetch)
    gate = screening.NewsScreening.configured()
    api.return_value = _response("1")

    new, *_ = pipeline._store_items([item], screening=gate)
    assert new == fetch.call_count == api.call_count == 1
    [record] = fresh_db.search_news()
    assert record["llm_decision"] == 1 and record["llm_title_only"] == 1
    assert json.loads(api.call_args.kwargs["json"]["messages"][1]["content"]) == {
        "标题": title, "首段正文": "",
    }


def test_chinanews_lead_skips_caption_and_explicit_paragraph_break(monkeypatch):
    page = Selector(content="""
        <div class="substation">安徽 | 北京 | 重庆</div>
        <div class="branch_con_text">
            <div class="releimg"><p>图为东城区活动现场，记者供图。</p></div>
            <p>北京市东城区举办<span>社区展览</span>。
                <br><br>第二段介绍更多活动详情。</p>
        </div>
    """)
    monkeypatch.setattr(net, "fetch_page", lambda *_args, **_kwargs: page)
    detail = enrich.enrich_article("https://example.com/events", "社区展览举行")
    assert detail["first_paragraph"] == "北京市东城区举办社区展览。"
    assert "第二段介绍更多活动详情" in detail["content"]


def test_screening_changes_ingestion_and_reuses_rejections(
        api, fresh_db, monkeypatch, dotenv_file):
    accepted = _article("https://example.com/event", "北京东城区居民办社区展览")
    rejected = _article("https://example.com/ranking", "北京东城区十大培训班排名")
    lead = "居民自发举办的社区展览今天在东城区开幕。"
    leads = {
        accepted["url"]: lead,
        rejected["url"]: "这里整理了北京市东城区培训机构的报名优惠和推荐排名。",
    }
    fetch = Mock(side_effect=lambda url, **kwargs: _page(leads[url]))
    monkeypatch.setattr(net, "fetch_page", fetch)
    monkeypatch.setattr(sources, "run_all", lambda **kwargs: ([accepted, rejected], {}))
    api.side_effect = [_response("1"), _response("0")]

    assert pipeline.run_cycle()["new"] == 1
    [article] = fresh_db.search_news()
    assert article["url"] == accepted["url"]
    assert article["llm_decision"] == 1
    assert json.loads(api.call_args_list[0].kwargs["json"]["messages"][1]["content"]) == {
        "标题": accepted["title"], "首段正文": lead,
    }
    assert pipeline.run_cycle()["new"] == 0
    assert api.call_count == fetch.call_count == 2
    dotenv_file.unlink()
    assert pipeline.run_cycle()["new"] == 0


def test_body_keyword_hit_reuses_the_first_fetch(api, fresh_db, monkeypatch):
    item = _article("https://example.com/activities", "居民自发举办社区活动")
    fetch = Mock(return_value=_page("北京市东城区居民自发举办的社区展览今天正式开幕。"))
    monkeypatch.setattr(net, "fetch_page", fetch)
    monkeypatch.setattr(sources, "run_all", lambda **kwargs: ([item], {}))
    api.return_value = _response("1")

    assert pipeline.run_cycle()["new"] == 1
    assert api.call_count == fetch.call_count == 1


def test_pending_backfill_is_retried_when_article_leaves_feed(api, fresh_db, monkeypatch):
    item = _article("https://example.com/work", "北京东城区开展街道例行检查")
    fetch = Mock(return_value=_page("东城区街道工作人员今天开展例行检查。"))
    monkeypatch.setattr(net, "fetch_page", fetch)
    monkeypatch.setattr(screening, "API_RETRY_SECONDS", 0)
    api.side_effect = [_response(status=402), _response("1")]

    class Local:
        key = "local"

        def fetch(self, *args):
            return [item]

    monkeypatch.setattr(sources, "ALL_SOURCES", [Local()])
    report = pipeline.backfill_report(date.today().isoformat())
    assert report["new"] == fresh_db.count_news() == 0
    assert api.call_count == 1

    monkeypatch.setattr(sources, "run_all", lambda **kwargs: ([], {}))
    assert pipeline.run_cycle()["new"] == fresh_db.count_news() == 1
    assert api.call_count == 2
    assert fetch.call_count == 1


def test_fetch_failure_is_automatically_requeued(api, fresh_db, monkeypatch):
    item = _article("https://example.com/opening", "北京东城区新商场今天开业")
    fetch = Mock(side_effect=[None, _page("北京市东城区新建商场今日开始营业。")])
    monkeypatch.setattr(net, "fetch_page", fetch)
    monkeypatch.setattr(screening, "ARTICLE_RETRY_SECONDS", 0)
    monkeypatch.setattr(sources, "run_all", Mock(side_effect=[([item], {}), ([], {})]))
    api.return_value = _response("1")

    assert pipeline.run_cycle()["new"] == 0
    assert api.call_count == 0
    assert pipeline.run_cycle()["new"] == 1
    assert api.call_count == 1


def test_upgrade_reviews_old_rows_and_hides_rejected_rows(api, fresh_db, monkeypatch):
    old = _article("https://example.com/history", "北京东城区社区展览")
    rejected = _article("https://example.com/ads", "东城区培训班排名")
    for item in (old, rejected):
        assert fresh_db.insert_news(item)
    conn = fresh_db.get_conn()
    original_id = conn.execute("SELECT id FROM news WHERE url=?", (old["url"],)).fetchone()[0]
    fresh_db.set_report_excluded(original_id, True)
    # Recreate the 1.0 columns in an otherwise populated database.
    with conn:
        conn.execute("DROP INDEX idx_unscreened_news")
        conn.execute("ALTER TABLE news DROP COLUMN llm_decision")
        conn.execute("ALTER TABLE news DROP COLUMN llm_title_only")
        conn.execute("ALTER TABLE news_screening DROP COLUMN news_id")
        conn.execute("ALTER TABLE news_screening DROP COLUMN leased")
    monkeypatch.setattr(net, "fetch_page", lambda *_a, **_kw:
                        _page("北京市东城区发生的事情，这是待审核的首段。"))
    api.side_effect = [_response("1"), _response("0")]
    gate = screening.NewsScreening.configured()
    assert gate.review_history() == screening.HistoryReviewResult(reviewed=2)
    assert gate.review_history() == screening.HistoryReviewResult()
    assert api.call_count == 2
    [kept] = fresh_db.search_news()
    assert kept["id"] == original_id and kept["llm_decision"] == 1
    assert kept["excluded_from_report"] == 1
    assert fresh_db.count_news() == fresh_db.dashboard_stats()["total"] == 1
    assert fresh_db.daily_counts()[0]["count"] == 1
    assert all(row["url"] != rejected["url"] for row in fresh_db.search_news())
    assert fresh_db.report_rows(old["pub_date"], old["pub_date"]) == []
    assert fresh_db.exists_news(rejected["url"])
    assert conn.execute("SELECT llm_decision FROM news WHERE url=?",
                        (rejected["url"],)).fetchone()[0] == 0
    assert not fresh_db.insert_news(rejected)


@pytest.mark.parametrize("lead", [
    "", "北京市东城区社区展览对公众开放。",
])
def test_history_api_failure_keeps_row_and_reuses_input(api, fresh_db, monkeypatch, lead):
    item = _article("https://example.com/history", "北京东城区社区展览")
    fresh_db.insert_news(item)
    page = Mock(return_value=_page(lead) if lead else None)
    monkeypatch.setattr(net, "fetch_page", page)
    monkeypatch.setattr(screening, "ARTICLE_RETRY_SECONDS", 0)
    monkeypatch.setattr(screening, "API_RETRY_SECONDS", 0)
    api.side_effect = [_response(status=402), _response("1")]
    gate = screening.NewsScreening.configured()
    result = gate.review_history()
    assert (result.reviewed, result.has_more) == (0, False)
    assert "HTTP 402" in result.error
    assert fresh_db.search_news()[0]["llm_decision"] is None
    assert gate.review_history() == screening.HistoryReviewResult(reviewed=1, title_only=int(not lead))
    assert page.call_count == 1
    assert api.call_count == 2
    for call in api.call_args_list:
        assert json.loads(call.kwargs["json"]["messages"][1]["content"]) == {
            "标题": item["title"], "首段正文": lead,
        }
    row = fresh_db.search_news()[0]
    assert row["llm_decision"] == 1
    assert row["llm_title_only"] == int(not lead)


def test_manual_history_retries_deferred_candidates_without_taking_active_leases(
        api, fresh_db, monkeypatch):
    for index in range(2):
        fresh_db.insert_news(_article(f"https://example.com/history/{index}", f"东城稿件 {index}"))
    fresh_db.enqueue_historical_screening()
    active, waiting = fresh_db.due_screening(historical=True)
    assert fresh_db.claim_screening(active["url_hash"], historical=True)
    waiting_key = waiting["url_hash"]
    lease, payload = fresh_db.claim_screening(waiting_key, historical=True)
    fresh_db.defer_screening(waiting_key, lease, payload, 3600, historical=True)
    monkeypatch.setattr(net, "fetch_page", lambda *_a, **_kw:
                        _page("北京市东城区社区展览对公众开放。"))
    api.return_value = _response("1")
    gate = screening.NewsScreening.configured()
    assert gate.review_history() == screening.HistoryReviewResult()
    assert gate.review_history(retry_deferred=True) == screening.HistoryReviewResult(reviewed=1)
    assert gate.review_history(retry_deferred=True) == screening.HistoryReviewResult()
    assert api.call_count == 1
