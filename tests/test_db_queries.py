# -*- coding: utf-8 -*-
"""GUI 只读查询辅助函数的行为测试。"""
from datetime import datetime, timedelta

TODAY = datetime.now().date()


def _item(index, title, *, media="央视网", level=1, days_ago=0,
          pub_date=None, source_key="cctv"):
    day = (TODAY - timedelta(days=days_ago)).strftime("%Y-%m-%d")
    return {
        "url": f"https://example.com/{index}",
        "title": title,
        "media": media,
        "source_key": source_key,
        "pub_date": day if pub_date is None else pub_date,
        "pub_time": "09:30:00",
        "summary": f"{title}的摘要",
        "keyword": "东城",
        "match_level": level,
        "units": ["东城区政府"],
        "category": "政务",
    }


def _seed(db):
    db.insert_news(_item(1, "王府井街区举办文化活动", level=1))
    db.insert_news(_item(2, "雍和宫周边环境提升", media="新京报", level=2,
                         days_ago=1, source_key="bjnews"))
    db.insert_news(_item(3, "南锣鼓巷完成改造", media="千龙网", level=3,
                         days_ago=10, source_key="qianlong"))
    db.insert_news(_item(4, "无日期新闻", media="澎湃新闻", level=1,
                         pub_date="", source_key="thepaper"))


def test_search_filters(fresh_db):
    _seed(fresh_db)
    assert len(fresh_db.search_news(text="王府井")) == 1
    assert len(fresh_db.search_news(text="不存在的关键词")) == 0
    assert len(fresh_db.search_news(media="新京报")) == 1
    assert len(fresh_db.search_news(level=2)) == 1
    assert len(fresh_db.search_news(text="王府井", media="新京报")) == 0
    assert fresh_db.search_news_count(text="王府井") == 1


def test_date_filter_does_not_treat_fetch_date_as_publish_date(fresh_db):
    _seed(fresh_db)
    d_from = (TODAY - timedelta(days=2)).strftime("%Y-%m-%d")
    d_to = TODAY.strftime("%Y-%m-%d")
    rows = fresh_db.search_news(date_from=d_from, date_to=d_to)
    assert len(rows) == 2
    assert fresh_db.search_news_count(date_from=d_from, date_to=d_to) == 2
    assert fresh_db.search_news_count(text="无日期新闻") == 1


def test_existing_unknown_dates_are_repaired_from_urls(fresh_db):
    conn = fresh_db.get_conn()
    with conn:
        conn.execute("DELETE FROM state WHERE key='url_publication_dates_v1'")
    for index, pub_date in ((10, ""), (11, "2026-11-20"), (12, "")):
        item = _item(index, f"第 {index} 篇稿件", pub_date=pub_date)
        item["url"] = (f"https://www.chinanews.com.cn/sh/2026/11-22/{index}.shtml"
                       if index != 12 else "https://example.com/news?id=20261122")
        item["pub_time"] = ""
        fresh_db.insert_news(item)
    fresh_db.init_db()
    fresh_db.init_db()
    rows = {row["title"]: row for row in fresh_db.search_news()}
    assert rows["第 10 篇稿件"]["pub_time"] == "2026-11-22"
    assert rows["第 10 篇稿件"]["pub_date"] == "2026-11-22"
    assert rows["第 11 篇稿件"]["pub_date"] == "2026-11-20"
    assert rows["第 12 篇稿件"]["pub_date"] == ""


def test_pagination(fresh_db):
    _seed(fresh_db)
    first = fresh_db.search_news(limit=2, offset=0)
    second = fresh_db.search_news(limit=2, offset=2)
    assert len(first) == 2 and len(second) == 2
    assert {r["id"] for r in first}.isdisjoint({r["id"] for r in second})


def test_text_search_is_parameterized(fresh_db):
    _seed(fresh_db)
    assert fresh_db.search_news(text="%' OR 1=1 --") == []
    assert fresh_db.search_news_count(text="%' OR 1=1 --") == 0


def test_daily_counts(fresh_db):
    _seed(fresh_db)
    data = fresh_db.daily_counts(7)
    assert data
    assert [d["day"] for d in data] == sorted(d["day"] for d in data)
    assert sum(d["count"] for d in data) == 2
    assert data[-1]["day"] == TODAY.strftime("%Y-%m-%d")
    assert data[-1]["count"] == 1


def test_dashboard_stats(fresh_db):
    _seed(fresh_db)
    stats = fresh_db.dashboard_stats()
    assert stats["total"] == 4
    assert stats["today"] == 1
    assert stats["week"] == 2
    assert stats["media_count"] == 4


def test_distinct_media_sorted(fresh_db):
    _seed(fresh_db)
    media = fresh_db.distinct_media()
    assert media == sorted(media)
    assert set(media) == {"央视网", "新京报", "千龙网", "澎湃新闻"}


def test_title_dedupe(fresh_db):
    _seed(fresh_db)
    before = fresh_db.count_news()
    assert fresh_db.insert_news(_item(99, "王府井街区举办文化活动")) is False
    assert fresh_db.count_news() == before
