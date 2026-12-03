# -*- coding: utf-8 -*-
"""从新闻链接的路径识别发布日期。"""
import re
from datetime import date
from urllib.parse import urlsplit


_PATH_DATES = (
    re.compile(r"(?<!\d)(?P<year>20\d{2})(?P<sep>[-/]?)(?P<month>\d{2})(?P=sep)(?P<day>\d{2})(?!\d)"),
    re.compile(r"/(?P<year>20\d{2})/(?P<month>\d{2})-?(?P<day>\d{2})(?=/|[._-]|$)"),
)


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
