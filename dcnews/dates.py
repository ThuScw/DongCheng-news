# -*- coding: utf-8 -*-
"""从新闻链接的路径识别发布日期。"""
import re
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlsplit


_PATH_DATES = (
    re.compile(r"(?<!\d)(?P<year>20\d{2})(?P<sep>[-/]?)(?P<month>\d{2})(?P=sep)(?P<day>\d{2})(?!\d)"),
    re.compile(r"/(?P<year>20\d{2})/(?P<month>\d{2})-?(?P<day>\d{2})(?=/|[._-]|$)"),
    re.compile(r"/(?P<year>20\d{2})-?(?P<month>\d{2})/(?P<day>\d{2})(?=/|[._-]|$)"),
)


def publication_time(value):
    """把公开数据中的 ISO 时间换算为北京时间。无时区的时间已是北京时间。"""
    if not isinstance(value, str):
        return "", ""
    iso = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", value).replace("Z", "+00:00")
    try:
        stamp = datetime.fromisoformat(iso)
    except ValueError:
        return "", ""
    if stamp.tzinfo is not None:
        stamp = stamp.astimezone(timezone(timedelta(hours=8)))
    return stamp.date().isoformat(), stamp.strftime("%Y-%m-%d %H:%M")


def parse_date_from_url(url: str):
    """忽略查询参数，避免把聚合链接里的文章 ID 当作日期。"""
    try:
        path = urlsplit(url or "").path
    except ValueError:
        return None, None
    for pattern in _PATH_DATES:
        for match in pattern.finditer(path):
            try:
                day = date(*(int(match[key]) for key in ("year", "month", "day")))
            except ValueError:
                continue
            return day.isoformat(), day.isoformat()
    return None, None
