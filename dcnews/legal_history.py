"""Public dated issue reader for 法治日报's official e-paper.

The article site and the e-paper use different URL schemes. This module reads
the issue's public Page01TB navigation and returns article links from selected
editorial sections for bounded historical backfill.
"""
from __future__ import annotations

import re
import urllib.parse
from datetime import date, datetime, timedelta

from . import config, net


HOST = "epaper.legaldaily.com.cn"
BASE = f"http://{HOST}/fzrb/content"
PAGE_PATH = re.compile(r"/fzrb/content/(\d{8})/Page(\d{2})TB\.htm", re.I)
ARTICLE_PATH = re.compile(r"/fzrb/content/(\d{8})/Articel(\d{2})(\d{3})GN\.htm", re.I)
SECTIONS = {"地方新闻", "法治", "政法", "守法普法", "法治调研", "法治经纬"}


def _day(value: str | None, fallback: date) -> date:
    if not value:
        return fallback
    return datetime.strptime(value, "%Y-%m-%d").date()


def fetch_issues(date_from: str | None, date_to: str | None):
    """Yield ``(url, title, day_iso, edition)`` from selected issue pages.

    The requested range is capped to EPAPER_MAX_BACKFILL_DAYS, matching the
    other e-paper readers. Only official same-host links within the current
    issue directory are accepted.
    """
    today = date.today()
    end = _day(date_to, today)
    start = _day(date_from, max(date(2000, 1, 1), end - timedelta(
        days=config.EPAPER_MAX_BACKFILL_DAYS - 1)))
    if start > end:
        return
    cap_start = end - timedelta(days=config.EPAPER_MAX_BACKFILL_DAYS - 1)
    start = max(start, cap_start)
    seen = set()
    current = start
    while current <= end and not net.request_cancelled():
        issue = current.strftime("%Y%m%d")
        first = f"{BASE}/{issue}/Page01TB.htm"
        page = net.fetch_page(first, retries=0)
        if page is None:
            current += timedelta(days=1)
            continue

        layouts = {first: "第01版"}
        # Page 01 navigation lists the issue's actual numbered layouts.
        for anchor in page.css("a[href]"):
            href = (anchor.attrib.get("href") or "").strip()
            candidate = urllib.parse.urljoin(first, href)
            parsed = urllib.parse.urlsplit(candidate)
            match = PAGE_PATH.fullmatch(parsed.path)
            if parsed.netloc != HOST or parsed.scheme not in ("http", "https") or not match or match[1] != issue:
                continue
            label = re.fullmatch(r"第\s*\d{1,2}\s*版\s*[:：]\s*(.+)", " ".join(anchor.get_all_text().split()))
            if label and label[1] in SECTIONS:
                layouts[candidate] = f"第{match[2]}版·{label[1]}"
        # Page01 is always examined, and selected sections are parsed in full.
        for layout_url, edition in layouts.items():
            if net.request_cancelled():
                return
            layout = page if layout_url == first else net.fetch_page(layout_url, retries=0)
            if layout is None:
                continue
            for anchor in layout.css("a[href]"):
                href = (anchor.attrib.get("href") or "").strip()
                candidate = urllib.parse.urljoin(layout_url, href)
                parsed = urllib.parse.urlsplit(candidate)
                match = ARTICLE_PATH.fullmatch(parsed.path)
                title = " ".join(anchor.get_all_text().split())
                if (parsed.netloc != HOST or parsed.scheme not in ("http", "https") or not match or match[1] != issue
                        or not title or candidate in seen):
                    continue
                seen.add(candidate)
                yield candidate, title, current.isoformat(), edition
        current += timedelta(days=1)
