# -*- coding: utf-8 -*-
"""协作式取消钩子与源目录测试（不发起网络请求）。"""
from dcnews import enrich, sources


class _FakeSearch:
    def __init__(self, key, calls):
        self.key = key
        self._calls = calls

    def search(self, *args, **kwargs):
        self._calls.append(self.key)
        return []


class _FakeList:
    def __init__(self, key, calls):
        self.key = key
        self._calls = calls

    def fetch(self, *args, **kwargs):
        self._calls.append(self.key)
        return []


def test_run_all_stops_before_first_source(monkeypatch):
    calls = []
    monkeypatch.setattr(
        sources, "ALL_SOURCES", [_FakeSearch("a", calls)])
    out, stats = sources.run_all(should_stop=lambda: True)
    assert calls == []
    assert out == [] and stats == {}


def test_run_all_stops_between_sources(monkeypatch):
    calls = []
    monkeypatch.setattr(
        sources, "ALL_SOURCES",
        [_FakeSearch("a", calls), _FakeSearch("b", calls)])
    checks = {"n": 0}

    def stop():
        checks["n"] += 1
        return checks["n"] > 1

    out, stats = sources.run_all(should_stop=stop)
    assert calls == ["a"]
    assert stats == {"a": {"count": 0, "error": "", "partial": False}}
    assert out == []


def test_run_all_without_callback_keeps_cli_behavior(monkeypatch):
    calls = []
    monkeypatch.setattr(
        sources, "ALL_SOURCES",
        [_FakeSearch("a", calls), _FakeSearch("b", calls)])
    out, stats = sources.run_all()
    assert calls == ["a", "b"]
    assert stats == {key: {"count": 0, "error": "", "partial": False}
                     for key in ("a", "b")}


def test_run_all_list_only_stop(monkeypatch):
    calls = []
    monkeypatch.setattr(
        sources, "LIST_SOURCES", [_FakeList("l", calls)])
    out, stats = sources.run_all_list_only(should_stop=lambda: True)
    assert calls == []
    assert out == [] and stats == {}


def test_enrich_pending_stops_immediately(monkeypatch):
    called = []

    def fake_article(*args):
        called.append(args)
        return {}

    monkeypatch.setattr(enrich, "enrich_article", fake_article)
    items = [{"url": "https://example.com/1", "title": "t", "summary": ""}]
    assert enrich.enrich_pending(items, should_stop=lambda: True) == 0
    assert called == []


def test_enrich_pending_respects_limit(monkeypatch):
    calls = []

    def fake_article(url, title, summary):
        calls.append(url)
        return {"summary": "摘要", "units": [], "category": "综合",
                "pub_date": "", "pub_time": ""}

    monkeypatch.setattr(enrich, "enrich_article", fake_article)
    monkeypatch.setattr(enrich.db, "update_enrichment",
                        lambda *a, **k: None)
    monkeypatch.setattr(enrich.db, "bump_enrich_attempt",
                        lambda *a, **k: None)
    items = [{"url": f"https://example.com/{i}", "title": "t",
              "summary": ""} for i in range(3)]
    assert enrich.enrich_pending(items, limit=1) == 1
    assert calls == ["https://example.com/0"]


def test_source_catalog_integrity():
    catalog = sources.source_catalog()
    assert len(catalog) == len(sources.ALL_SOURCES) == 57
    keys = [row["key"] for row in catalog]
    assert len(keys) == len(set(keys))
    assert {row["kind"] for row in catalog} == {"search", "list", "epaper"}
    assert all(row["key"] and row["media"] for row in catalog)
