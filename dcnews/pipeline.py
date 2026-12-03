# -*- coding: utf-8 -*-
"""流程编排：单周期监听抓取、按日期区间补爬。"""
import logging
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from . import config, db, net, sources
from .enrich import enrich_article, enrich_pending
from .keywords import match_units, match_category
from .screening import NewsScreening

log = logging.getLogger("dcnews")

# 常态监听时，搜索型源只取最近 N 天（避免把多年前的旧闻灌入库）
MONITOR_WINDOW_DAYS = 3


def _check_body(item, should_stop):
    try:
        with net.source_requests(should_stop) as requests:
            detail = enrich_article(item["url"], item["title"], item["summary"],
                                    media=item.get("media", ""), pub_date=item.get("pub_date", ""))
        if requests["errors"]:
            detail["request_error"] = requests["errors"][0]
        return detail
    except Exception:
        log.warning("正文补查失败：%s", item["url"], exc_info=True)
        return {}


def _apply_article_detail(item, detail):
    item = dict(item)
    for field in ("summary", "units", "category", "pub_date", "pub_time"):
        if detail.get(field):
            item[field] = detail[field]
    if "first_paragraph" in detail:
        item["first_paragraph"] = detail["first_paragraph"]
    if detail.get("content"):
        item["content"] = detail["content"]
    return item


def _verify_text_sources(items, should_stop):
    targets = {item["url"]: item for item in items
               if item["source_key"] in sources.BODY_REQUIRED_SOURCE_KEYS
               and not item.get("first_paragraph") and not db.exists_news(item["url"])}
    if not targets:
        return items, 0
    verified = {}
    failed = Counter()
    with ThreadPoolExecutor(max_workers=config.BODY_SCAN_WORKERS) as executor:
        for url, detail in zip(targets, executor.map(
                lambda item: _check_body(item, should_stop), targets.values())):
            if should_stop and should_stop():
                break
            if detail.get("first_paragraph"):
                verified[url] = detail
            else:
                failed[targets[url]["source_key"]] += 1
    for key, count in failed.items():
        log.info("未通过正文检查（%s）：%d 个候选未读到可用首段。", key, count)
    eligible = []
    for item in items:
        url = item["url"]
        if (item["source_key"] not in sources.BODY_REQUIRED_SOURCE_KEYS
                or item.get("first_paragraph") or url not in targets):
            eligible.append(item)
        elif url in verified:
            eligible.append(_apply_article_detail(item, verified[url]))
    return eligible, sum(failed.values())


def _in_window(item, start, end):
    day = item.get("pub_date")
    return not day or ((not start or day >= start) and (not end or day <= end))


def _store_items(items, should_stop=None, date_from=None, date_to=None,
                 screening=None, source_key=None):
    """筛选候选并在入库前执行已启用的 DeepSeek 二筛。"""
    hits, per_source = sources.filter_dongcheng(items)
    counts = Counter()
    checked = {db.url_key(it["url"]) for it in hits}
    candidates = []
    deferred = 0
    for it in items:
        if should_stop and should_stop():
            break
        url = it["url"]
        key = db.url_key(url)
        if key in checked or not db.should_check_body(url):
            continue
        checked.add(key)
        src = it["source_key"]
        if counts[src] >= config.BODY_SCAN_PER_SOURCE:
            deferred += 1
            continue
        counts[src] += 1
        candidates.append(it)

    unmatched, unavailable = [], []
    body_failed = 0
    failed_sources = Counter()
    first_errors = {}
    if candidates:
        with ThreadPoolExecutor(max_workers=config.BODY_SCAN_WORKERS) as executor:
            for it, result in zip(candidates, executor.map(
                    lambda item: _check_body(item, should_stop), candidates)):
                if should_stop and should_stop():
                    break
                if not result.get("content"):
                    unavailable.append(it["url"])
                    body_failed += 1
                    if error := result.get("request_error"):
                        failed_sources[it["source_key"]] += 1
                        first_errors.setdefault(it["source_key"], error)
                    continue
                item = _apply_article_detail(it, result)
                body_hits, _ = sources.filter_dongcheng([item], include_body=True)
                if body_hits:
                    hits.append(item)
                    per_source[item["source_key"]] = per_source.get(item["source_key"], 0) + 1
                else:
                    unmatched.append(it["url"])
    db.remember_body_checks(unmatched, unavailable)
    for key, count in failed_sources.items():
        log.warning("正文补查请求失败（%s）：%d 篇，首个错误 %s",
                    key, count, first_errors[key])

    eligible = []
    for it in hits:
        if not _in_window(it, date_from, date_to):
            continue
        # 入库即基于标题+摘要计算单位与分类（详情富化后再升级）
        it.setdefault("units", match_units(it["title"], it.get("summary", "")))
        it.setdefault("category",
                      match_category(it["title"], it.get("summary", "")))
        eligible.append(it)

    eligible, unreadable = _verify_text_sources(eligible, should_stop)
    body_failed += unreadable
    eligible = [it for it in eligible if _in_window(it, date_from, date_to)]
    if screening is not None:
        screening.enqueue(eligible, date_from, date_to)
        inserted, dup = screening.drain(source_key)
    else:
        inserted = [item for item in eligible if db.insert_news(item)]
        dup = len(eligible) - len(inserted)
    return len(inserted), dup, per_source, inserted, deferred, body_failed


def run_cycle(should_stop=None):
    """执行一个监听周期：全部数据源 → 甄别 → 入库 → 富化 → 心跳。"""
    started = datetime.now()
    since = (started - timedelta(days=MONITOR_WINDOW_DAYS - 1)).strftime("%Y-%m-%d")
    items, stats = sources.run_all(date_from=since, should_stop=should_stop)
    screening = NewsScreening.configured(should_stop)
    new, dup, per_source, inserted, deferred, body_failed = _store_items(
        items, should_stop, date_from=since, date_to=started.date().isoformat(),
        screening=screening)

    # 收到停止请求时跳过富化，尽快结束本轮
    enriched = 0
    if not (should_stop and should_stop()):
        # 对新入库且缺摘要/日期的条目做详情页富化；顺带消化历史积压
        if screening is None:
            enriched = enrich_pending(
                [it for it in inserted if not it.get("content")],
                limit=config.ENRICH_LIMIT_PER_SOURCE,
                should_stop=should_stop)
        else:
            enriched = sum(bool(it.get("summary") or it.get("pub_date")) for it in inserted)
        try:
            backlog = db.get_need_enrich(20)
            enriched += enrich_pending(
                backlog, limit=20, should_stop=should_stop)
        except Exception:
            pass

    total = db.count_news()
    cancelled = bool(should_stop and should_stop())
    complete = sum(not s["error"] for s in stats.values())
    partial = sum(s["partial"] for s in stats.values())
    failed = len(stats) - complete - partial
    stamp = started.strftime("%Y-%m-%d %H:%M:%S")
    if complete and not cancelled:
        db.set_state("last_heartbeat", stamp)
    db.set_state("last_cycle_new", str(new))
    log.info(
        "HEARTBEAT cycle_at=%s new=%d dup=%d enriched=%d total=%d "
        "per_source=%s fetch_stats=%s",
        stamp, new, dup, enriched, total,
        per_source, stats,
    )
    return {"new": new, "dup": dup, "enriched": enriched, "total": total,
            "complete": complete, "partial": partial, "failed": failed,
            "body_deferred": deferred, "body_failed": body_failed,
            "cancelled": cancelled, "heartbeat": stamp if complete and not cancelled else ""}


def run_backfill(date_from: str, date_to: str = None, should_stop=None):
    """CLI 兼容入口，返回新增条数。"""
    return backfill_report(date_from, date_to, should_stop)["new"]


def resume_backfill(date_from, should_stop=None):
    pending = db.get_state("pending_backfill")
    date_from = min(pending, date_from) if pending else date_from
    db.set_state("pending_backfill", date_from)
    report = backfill_report(date_from, should_stop=should_stop)
    if not report["cancelled"] and any(
            not status["error"] for status in report["sources"].values()):
        db.set_state("pending_backfill", "")
    return report


def backfill_report(date_from, date_to=None, should_stop=None):
    """按日期回溯并记录每个来源的响应、实际候选日期和覆盖方式。"""
    today = datetime.now().date()
    end = min(datetime.strptime(date_to, "%Y-%m-%d").date(), today) if date_to else today
    start = datetime.strptime(date_from, "%Y-%m-%d").date()
    if start > end:
        raise ValueError("补爬起始日期不能晚于结束日期")
    floor = end - timedelta(days=config.MAX_BACKFILL_DAYS - 1)
    date_from = max(start, floor).isoformat()
    date_to = end.isoformat()
    log.info("BACKFILL start date_from=%s date_to=%s", date_from, date_to)
    by_source = {}
    total_new, deferred, body_failed = 0, 0, 0
    labels = {row["key"]: row["media"] for row in sources.source_catalog()}
    search_keys = {src.key for src in sources.SEARCH_SOURCES}
    screening = NewsScreening.configured(should_stop)
    for src in sources.ALL_SOURCES:
        if should_stop and should_stop():
            break
        mode = "当前入口页"
        max_pages = None
        if src.key in search_keys:
            mode = "站内检索"
            max_pages = config.SEARCH_MAX_PAGES
        elif hasattr(src, "search"):
            mode = "按日期回溯"
        items, status = sources.collect_source(
            src, date_from, date_to, should_stop, max_pages=max_pages)
        new, dup, _, inserted, remaining, errors = _store_items(
            items, should_stop, date_from, date_to, screening=screening, source_key=src.key)
        if screening is None:
            enrich_pending([it for it in inserted if not it.get("content")],
                           limit=60, should_stop=should_stop)
        dates = sorted(it["pub_date"] for it in items if it.get("pub_date"))
        by_source[src.key] = {
            **status, "media": labels.get(src.key, src.key), "mode": mode, "new": new,
            "first_date": dates[0] if dates else "", "last_date": dates[-1] if dates else "",
        }
        log.info("BACKFILL source=%s coverage=%s", src.key, by_source[src.key])
        total_new += new
        deferred += remaining
        body_failed += errors
    return {"new": total_new, "date_from": date_from, "date_to": date_to,
            "clipped": start < floor, "sources": by_source,
            "body_deferred": deferred, "body_failed": body_failed,
            "cancelled": bool(should_stop and should_stop())}


def detect_interrupt(interval_min=None):
    """通过最近有可用来源的监听周期判断是否需要继续补爬。

    返回 (中断与否, 说明, 建议补爬起点 'YYYY-MM-DD' 或 None)。
    """
    interval_min = interval_min or config.DEFAULT_INTERVAL_MIN
    now = datetime.now()
    last = None

    pending = db.get_state("pending_backfill")
    if pending:
        return True, f"上次补爬尚未完成（{pending} 起）。", pending

    hb = db.get_state("last_heartbeat")
    if hb:
        try:
            last = datetime.strptime(hb, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            pass

    if last is None:
        return False, "首次运行，无历史心跳记录。", None

    gap = (now - last).total_seconds()
    threshold = interval_min * 60 * config.INTERRUPT_FACTOR
    if gap > threshold:
        # 补爬起点：上次心跳（并限制最大回溯窗口）
        floor = now.date() - timedelta(days=config.MAX_BACKFILL_DAYS - 1)
        d = max(last.date(), floor).isoformat()
        hours = gap / 3600.0
        return True, (f"检测到运行中断：上次心跳 {last:%Y-%m-%d %H:%M:%S}，"
                      f"距现在 {hours:.1f} 小时。"), d
    return False, f"心跳正常（上次 {last:%Y-%m-%d %H:%M:%S}）。", None


def run_window(days: int = 7) -> int:
    """按最近 N 天窗口拉取数据（download 命令使用）。

    等价于以 today-(days-1) 为起点的定向补爬：
    搜索型源按日期过滤 + 列表源全量甄别 + 入库去重 + 详情富化。
    返回本轮新入库条数。
    """
    d_to = datetime.now().strftime("%Y-%m-%d")
    d_from = (datetime.now() - timedelta(days=days - 1)).strftime("%Y-%m-%d")
    log.info("WINDOW fetch days=%d date_from=%s date_to=%s",
             days, d_from, d_to)
    added = run_backfill(d_from, d_to)
    return added
