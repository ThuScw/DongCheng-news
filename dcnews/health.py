# -*- coding: utf-8 -*-
"""数据源健康检查模块。

对全部数据源做一次并发探测（不写库），返回每源状态，
用于运维自查：哪些源存活、哪些无产出、哪些异常。
"""
import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from itertools import chain
from urllib.parse import urlsplit

from . import net, sources
from .enrich import enrich_article

log = logging.getLogger("dcnews")
BODY_SAMPLE_SIZE = 3


def _sample_bodies(hits, items, should_stop):
    """优先抽东城候选，再用其他不同链接补足样本。"""
    readable = clips = sampled = 0
    first_error = ""
    seen = set()
    for item in chain(hits, items):
        if sampled >= BODY_SAMPLE_SIZE or (should_stop and should_stop()):
            break
        url = item["url"]
        if not url or url in seen:
            continue
        seen.add(url)
        sampled += 1
        with net.source_requests(should_stop) as status:
            try:
                detail = enrich_article(url, item["title"], retries=0, timeout=8,
                                        media=item.get("media", ""), pub_date=item.get("pub_date", ""))
                if detail.get("first_paragraph"):
                    readable += 1
                    continue
                if detail.get("verified_clip"):
                    clips += 1
                    continue
            except Exception as exc:
                status["errors"].append(type(exc).__name__)
        if not first_error:
            first_error = (status["errors"] or [
                f"{urlsplit(url).hostname} 的抽样文章未提取到首段"])[0]
    return readable, clips, sampled, first_error


def check_all(window_days=3, workers=16, should_stop=None):
    """并发探测全部数据源。

    返回 (results, summary)：
      results: [{key, count, seconds, error, kind}] 按候选数降序；
      summary: dict(alive=, degraded=, failed=, total=, window=...)
    count == -1 表示异常；count == 0 表示可达但本窗口无产出（degraded）。
    """
    date_from = (datetime.now() - timedelta(days=window_days - 1)).strftime("%Y-%m-%d")
    date_to = datetime.now().strftime("%Y-%m-%d")

    def probe(src):
        if should_stop and should_stop():
            return None
        t0 = time.time()
        kind = "search" if hasattr(src, "search") else "list"
        items, outcome = sources.collect_source(src, date_from, date_to, should_stop)
        failed = outcome["error"] and not outcome["partial"]
        hits = sources.filter_dongcheng(items)[0]
        readable, clips, sampled, body_error = _sample_bodies(hits, items, should_stop)
        return {**outcome, "key": src.key, "kind": kind,
                "count": -1 if failed else len(items),
                "undated_candidates": sum(not item.get("pub_date") for item in items),
                "hits": len(hits), "body_readable": readable,
                "verified_clips": clips, "body_sampled": sampled, "body_error": body_error,
                "seconds": round(time.time() - t0, 1)}

    raw = []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(probe, source): source.key for source in sources.ALL_SOURCES}
        for f in as_completed(futs):
            try:
                result = f.result()
                if result is not None:
                    raw.append(result)
            except Exception as e:  # 理论上 probe 已兜底
                raw.append({"key": futs[f], "kind": "?", "count": -1,
                            "seconds": 0.0, "hits": 0, "error": str(e)})

    results = sorted(raw, key=lambda r: (-r.get("body_readable", 0), -r["hits"], -r["count"], r["key"]))
    failed = [r for r in results if r["count"] < 0]
    partial = [r for r in results if r.get("partial")]
    degraded = [r for r in results if not r["error"] and r["count"] == 0]
    with_hits = [r for r in results if r.get("hits", 0) > 0]
    sampled = sum(bool(r.get("body_sampled")) for r in results)
    with_body = sum(bool(r.get("body_readable")) for r in results)
    only_video = sum(bool(r.get("verified_clips")) and not r.get("body_readable") for r in results)
    summary = {
        "total": len(results),
        "alive": len(results) - len(failed),
        "degraded": len(degraded),
        "failed": len(failed),
        "partial": len(partial),
        "with_hits": len(with_hits),
        "body_sampled": sampled,
        "with_body": with_body,
        "without_body": sampled - with_body,
        "only_video": only_video,
        "window": f"{date_from} ~ {date_to}",
    }
    log.info("SOURCE_HEALTH window=%s alive=%d degraded=%d failed=%d with_hits=%d",
             summary["window"], summary["alive"],
             summary["degraded"], summary["failed"], summary["with_hits"])
    return results, summary
