# -*- coding: utf-8 -*-
"""流程编排：单周期监听抓取、按日期区间补爬。"""
import logging
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from itertools import islice, zip_longest

from . import config, db, net, publication, sources
from .enrich import enrich_article, enrich_pending, merge_article_detail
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


def _verify_text_sources(items, should_stop, *, require_date=False):
    targets = {item["url"]: item for item in items
               if (item["source_key"] in sources.BODY_REQUIRED_SOURCE_KEYS or item.get("check_lead_relevance")
                   or (require_date and not item.get("pub_date"))
                   or publication.needs_publisher_check(item["url"]))
               and not (item.get("first_paragraph") or item.get("verified_clip"))
               and not db.exists_news(item["url"], publication.edition(item))}
    if not targets:
        return items, 0
    verified = {}
    failed = Counter()
    with ThreadPoolExecutor(max_workers=config.BODY_SCAN_WORKERS) as executor:
        for url, detail in zip(targets, executor.map(
                lambda item: _check_body(item, should_stop), targets.values())):
            if should_stop and should_stop():
                break
            if detail.get("first_paragraph") or detail.get("verified_clip"):
                verified[url] = detail
            else:
                failed[targets[url]["source_key"]] += 1
    for key, count in failed.items():
        log.info("未通过正文检查（%s）：%d 个候选未读到可用首段。", key, count)
    eligible = []
    for item in items:
        url = item["url"]
        if url not in targets or item.get("first_paragraph") or item.get("verified_clip"):
            eligible.append(item)
        elif url in verified:
            updated = merge_article_detail(item, verified[url])
            if not publication.excluded_publisher(updated):
                eligible.append(updated)
    return eligible, sum(failed.values())


def _in_window(item, start, end):
    day = item.get("pub_date")
    return not day or ((not start or day >= start) and (not end or day <= end))


def _store_items(items, should_stop=None, date_from=None, date_to=None,
                 screening=None, source_key=None, *, backfill=False):
    """筛选候选并在入库前执行已启用的 DeepSeek 二筛。"""
    items = [item for item in items if not publication.excluded_publisher(item)]
    hits, per_source = sources.filter_dongcheng(items)
    checked = {db.url_key(it["url"]) for it in hits}
    pending = defaultdict(list)
    # 先补查标题明确采用「东城」简称、却缺少完整区名的候选。
    for it in sorted(items, key=lambda item: not (
            item["source_key"] in sources.BEIJING_MEDIA_KEYS and "东城" in item["title"])):
        if should_stop and should_stop():
            break
        url = it["url"]
        key = db.url_key(url)
        if (key in checked or not _in_window(it, date_from, date_to)
                or not db.should_check_body(url, publication.edition(it))):
            continue
        checked.add(key)
        pending[it["source_key"]].append(it)

    candidates = []
    for articles in pending.values():
        if backfill:
            by_day = defaultdict(list)
            for item in articles:
                by_day[item.get("pub_date") or ""].append(item)
            ordered_days = sorted(by_day, key=lambda day: (not day, day))
            rounds = zip_longest(*(by_day[day] for day in ordered_days))
            by_date = (item for group in rounds for item in group if item is not None)
            candidates.extend(islice(by_date, config.BACKFILL_BODY_SCAN_PER_SOURCE))
        else:
            candidates.extend(articles[:config.BODY_SCAN_PER_SOURCE])
    deferred = sum(map(len, pending.values())) - len(candidates)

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
                item = merge_article_detail(it, result)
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

    eligible, unreadable = _verify_text_sources(eligible, should_stop, require_date=backfill)
    body_failed += unreadable
    verified = []
    for item in eligible:
        if not _in_window(item, date_from, date_to) or (backfill and not item.get("pub_date")):
            continue
        if item.get("check_lead_relevance"):
            # 全文检索可能只在地址或尾注里命中，这里按原文有效首段复查。
            evidence = dict(item, summary=item.get("first_paragraph") or "")
            matched, _ = sources.filter_dongcheng([evidence])
            if not matched:
                continue
            item.update(keyword=evidence["keyword"], match_level=evidence["match_level"])
        verified.append(item)
    eligible = verified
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
        elif hasattr(src, "fetch_history"):
            mode = getattr(src, "backfill_mode", "栏目分页")
            max_pages = config.SEARCH_MAX_PAGES
        elif hasattr(src, "search"):
            mode = "按日期回溯"
        items, status = sources.collect_source(
            src, date_from, date_to, should_stop, max_pages=max_pages)
        new, dup, _, inserted, remaining, errors = _store_items(
            items, should_stop, date_from, date_to, screening=screening, source_key=src.key, backfill=True)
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
