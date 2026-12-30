# -*- coding: utf-8 -*-
"""SQLite 存储层：新闻条目、运行状态（心跳）、去重。"""
import os
import re
import sqlite3
import hashlib
import threading
import time
from datetime import datetime, timedelta

from . import config, keywords, publication
from .dates import parse_date_from_url

_local = threading.local()
_VISIBLE_NEWS = "llm_decision IS NOT 0 AND source_excluded=0"


def get_conn() -> sqlite3.Connection:
    """每个线程一个连接。"""
    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = sqlite3.connect(config.DB_PATH, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=10000")
        _local.conn = conn
    return conn


def init_db():
    conn = get_conn()
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS news (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            url_hash    TEXT UNIQUE NOT NULL,
            url         TEXT,
            title       TEXT NOT NULL,
            media       TEXT,
            source_key  TEXT,
            pub_date    TEXT,
            pub_time    TEXT,
            summary     TEXT,
            keyword     TEXT,
            match_level INTEGER,
            units       TEXT,
            category    TEXT,
            publisher   TEXT NOT NULL DEFAULT '',
            original_url TEXT NOT NULL DEFAULT '',
            edition     TEXT NOT NULL DEFAULT '',
            edition_key TEXT NOT NULL DEFAULT '',
            position    TEXT NOT NULL DEFAULT '',
            source_excluded INTEGER NOT NULL DEFAULT 0,
            fetched_at  TEXT,
            title_hash  TEXT,
            enrich_attempts INTEGER DEFAULT 0,
            excluded_from_report INTEGER NOT NULL DEFAULT 0,
            llm_decision INTEGER CHECK (llm_decision IN (0, 1)),
            llm_title_only INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS idx_pub_date ON news(pub_date);
        CREATE INDEX IF NOT EXISTS idx_source  ON news(source_key);
        CREATE TABLE IF NOT EXISTS state (
            key   TEXT PRIMARY KEY,
            value TEXT
        );
        CREATE TABLE IF NOT EXISTS body_checks (
            url_hash TEXT PRIMARY KEY,
            retry_after TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS news_screening (
            url_hash TEXT PRIMARY KEY,
            source_key TEXT NOT NULL,
            candidate TEXT,
            retry_at INTEGER NOT NULL DEFAULT 0,
            news_id INTEGER,
            leased INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS idx_screening_retry
            ON news_screening(retry_at) WHERE candidate IS NOT NULL;
        """
    )
    # 序列化旧库迁移，避免多个入口同时给同一张表加列。
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        cols = {row[1] for row in conn.execute("PRAGMA table_info(news)")}
        if "title_hash" not in cols:
            conn.execute("ALTER TABLE news ADD COLUMN title_hash TEXT")
        if "enrich_attempts" not in cols:
            conn.execute(
                "ALTER TABLE news ADD COLUMN enrich_attempts INTEGER DEFAULT 0")
        if "excluded_from_report" not in cols:
            conn.execute("ALTER TABLE news ADD COLUMN excluded_from_report "
                         "INTEGER NOT NULL DEFAULT 0")
            conn.execute("UPDATE news SET enrich_attempts=0 "
                         "WHERE pub_date IS NULL OR pub_date=''")
        if "llm_decision" not in cols:
            conn.execute("ALTER TABLE news ADD COLUMN llm_decision INTEGER "
                         "CHECK (llm_decision IN (0, 1))")
        if "llm_title_only" not in cols:
            conn.execute("ALTER TABLE news ADD COLUMN llm_title_only INTEGER NOT NULL DEFAULT 0")
        _migrate_publication_fields(conn, cols)
        queue_cols = {row[1] for row in conn.execute("PRAGMA table_info(news_screening)")}
        if "news_id" not in queue_cols:
            conn.execute("ALTER TABLE news_screening ADD COLUMN news_id INTEGER")
        if "leased" not in queue_cols:
            conn.execute("ALTER TABLE news_screening ADD COLUMN leased INTEGER NOT NULL DEFAULT 0")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_unscreened_news "
                     "ON news(id) WHERE llm_decision IS NULL")
        rows = conn.execute(
            "SELECT id, title, media FROM news "
            "WHERE title_hash IS NULL OR title_hash = ''").fetchall()
        conn.executemany(
            "UPDATE news SET title_hash=? WHERE id=?",
            ((title_key(row["title"], row["media"]), row["id"]) for row in rows),
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_title_hash ON news(title_hash)")
        _repair_missing_dates(conn)


def _migrate_publication_fields(conn, columns):
    fields = {
        "publisher": "TEXT NOT NULL DEFAULT ''",
        "original_url": "TEXT NOT NULL DEFAULT ''",
        "edition": "TEXT NOT NULL DEFAULT ''",
        "edition_key": "TEXT NOT NULL DEFAULT ''",
        "position": "TEXT NOT NULL DEFAULT ''",
        "source_excluded": "INTEGER NOT NULL DEFAULT 0",
    }
    for column, definition in fields.items():
        if column not in columns:
            conn.execute(f"ALTER TABLE news ADD COLUMN {column} {definition}")
    if fields.keys() <= columns:
        return
    rows = conn.execute(
        "SELECT id,url,original_url,title,source_key,media,publisher,summary,edition,category FROM news")
    for row in rows.fetchall():
        item = dict(row)
        page = publication.edition(item)
        category = row["category"]
        if category in {"综合", "文商旅", "民生", "生态环保", "志愿服务"}:
            category = keywords.match_category(row["title"], row["summary"])
        conn.execute(
            "UPDATE news SET edition=?, edition_key=?, source_excluded=?, category=? WHERE id=?",
            (page, publication.edition_key(page), publication.excluded_publisher(item),
             category, row["id"]),
        )


def _repair_missing_dates(conn):
    migration = "url_publication_dates_v1"
    if conn.execute("SELECT 1 FROM state WHERE key=?", (migration,)).fetchone():
        return
    rows = conn.execute(
        "SELECT id, url FROM news WHERE pub_date IS NULL OR pub_date=''"
    ).fetchall()
    for row in rows:
        day, _ = parse_date_from_url(row["url"])
        if day:
            conn.execute(
                "UPDATE news SET pub_date=?, pub_time=COALESCE(NULLIF(pub_time,''), ?) WHERE id=?",
                (day, day, row["id"]),
            )
    conn.execute("INSERT INTO state(key,value) VALUES (?, '1')", (migration,))


def url_key(url: str) -> str:
    """保留学习强国文章 ID；一般链接忽略查询参数和片段。"""
    identifier = publication.study_article_id(url)
    if identifier:
        u = f"https://article.xuexi.cn/html/{identifier}.html"
    elif identifier := publication.youth_article_id(url):
        u = publication.youth_article_url(identifier)
    else:
        u = re.sub(r"[?#].*$", "", (url or "").strip())
    return hashlib.md5(u.encode("utf-8")).hexdigest()


def article_key(item):
    url = item.get("url", "")
    base = url_key(url)
    # 北京工会分享链接逐篇分配 ID，同一个链接可能先于版次被发现。
    page = "" if publication.is_union_news_url(url) else publication.edition_key(publication.edition(item))
    return f"{base}:{page}" if page else base


def normalize_title(title: str) -> str:
    """标题规整：去掉所有空白（含全角空格），用于同媒体同题去重。"""
    return re.sub(r"\s+", "", (title or "").strip())


def title_key(title: str, media: str) -> str:
    """供同媒体、同标题、同发布日期的稿件去重。

    聚合源与电子报常出现同一稿件对应多个 URL（PC/移动版），
    仅按 URL 去重会漏；跨媒体同题仍保留，因为发稿统计需要分别计数。
    """
    payload = f"{normalize_title(title)}|{(media or '').strip()}"
    return hashlib.md5(payload.encode("utf-8")).hexdigest()


def insert_news(item: dict, *, commit=True, screened=False, title_only=False) -> bool:
    """插入一条新闻；已存在返回 False。

    item 字段：url/title/media/source_key/pub_date/pub_time/summary/
               keyword/match_level/units(list)/category
    """
    if publication.excluded_publisher(item):
        return False
    conn = get_conn()
    base = url_key(item.get("url", ""))
    h2 = title_key(item.get("title", ""), item.get("media", ""))
    pub_date = item.get("pub_date") or ""
    page = publication.edition(item)
    page_key = publication.edition_key(page)
    h = article_key(item)
    publisher = item.get("publisher") or ""
    original_url = item.get("original_url") or ""
    cur = conn.execute(
        f"""
        INSERT OR IGNORE INTO news
        (url_hash, url, title, media, source_key, pub_date, pub_time,
         summary, keyword, match_level, units, category, fetched_at,
         title_hash, llm_decision, llm_title_only,
         publisher, original_url, edition, edition_key, position)
        SELECT ?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?
        WHERE NOT EXISTS (
            SELECT 1 FROM news WHERE url_hash=? AND edition_key=?
        ) AND (? = '' OR NOT EXISTS (
            SELECT 1 FROM news WHERE title_hash=? AND pub_date=? AND edition_key=?
            AND (publisher=? OR publisher='' OR ?='') AND {_VISIBLE_NEWS}
        )) AND NOT EXISTS (
            SELECT 1 FROM news_screening WHERE url_hash=?
        )
        """,
        (
            h, item.get("url", ""), item.get("title", ""),
            item.get("media", ""), item.get("source_key", ""),
            pub_date, item.get("pub_time", ""),
            item.get("summary", ""), item.get("keyword", ""),
            int(item.get("match_level", 0)),
            "、".join(item.get("units", []) or []),
            item.get("category", ""),
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            h2, 1 if screened else None, int(screened and title_only), publisher,
            original_url, page, page_key, item.get("position") or "",
            base, page_key, pub_date, h2, pub_date, page_key, publisher, publisher, h,
        ),
    )
    if commit:
        conn.commit()
    return cur.rowcount > 0


def exists_news(url: str, edition="") -> bool:
    conn = get_conn()
    key = article_key({"url": url, "edition": edition})
    row = conn.execute(
        "SELECT 1 FROM news WHERE url_hash=? OR (url_hash=? AND edition_key=?)",
        (key, url_key(url), publication.edition_key(edition)),
    ).fetchone()
    return row is not None


def is_duplicate_news(item):
    """检查 URL 或同媒体、同题、同日、同版次的稿件。"""
    publisher = item.get("publisher") or ""
    return get_conn().execute(
        "SELECT 1 FROM news WHERE url_hash=? OR (url_hash=? AND edition_key=?) OR "
        f"(title_hash=? AND pub_date=? AND edition_key=? "
        f"AND (publisher=? OR publisher='' OR ?='') AND {_VISIBLE_NEWS}) LIMIT 1",
        (article_key(item), url_key(item["url"]), publication.edition_key(publication.edition(item)),
         title_key(item["title"], item.get("media")),
         item.get("pub_date") or None, publication.edition_key(publication.edition(item)),
         publisher, publisher),
    ).fetchone() is not None


def enqueue_screening(rows):
    with get_conn() as conn:
        conn.executemany(
            "INSERT OR IGNORE INTO news_screening(url_hash,source_key,candidate) "
            "SELECT ?,?,? WHERE NOT EXISTS (SELECT 1 FROM news WHERE url_hash=?)",
            ((key, source, candidate, key) for key, source, candidate in rows))


def enqueue_historical_screening():
    """将尚无判定的已入库稿件加入队列，保留已有的重试期限。"""
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO news_screening(url_hash,source_key,candidate,news_id)
            SELECT url_hash, COALESCE(source_key,''), '{}', id
            FROM news WHERE llm_decision IS NULL AND source_excluded=0
            ON CONFLICT(url_hash) DO UPDATE SET
                news_id=excluded.news_id, candidate='{}', retry_at=0, leased=0
            WHERE news_screening.news_id IS NULL AND news_screening.candidate IS NOT NULL
            """)


def retry_historical_screening_now():
    with get_conn() as conn:
        conn.execute("UPDATE news_screening SET retry_at=0 "
                     "WHERE news_id IS NOT NULL AND candidate IS NOT NULL AND leased=0")


def due_screening(source_key=None, *, historical=False, limit=None, due_by=None):
    sql = ("SELECT url_hash, news_id FROM news_screening "
           "WHERE candidate IS NOT NULL AND retry_at<=?")
    now = int(time.time())
    params = [now if due_by is None else min(now, due_by)]
    sql += " AND news_id IS NOT NULL" if historical else " AND news_id IS NULL"
    if source_key is not None:
        sql += " AND source_key=?"
        params.append(source_key)
    sql += " ORDER BY retry_at,rowid"
    if limit is not None:
        sql += " LIMIT ?"
        params.append(limit)
    return get_conn().execute(sql, params).fetchall()


def claim_screening(key, *, historical=False):
    now = int(time.time())
    lease = now + 300
    with get_conn() as conn:
        claimed = conn.execute(
            "UPDATE news_screening SET retry_at=?, leased=1 "
            "WHERE url_hash=? AND candidate IS NOT NULL AND retry_at<=? "
            "AND (news_id IS NOT NULL)=?",
            (lease, key, now, historical),
        )
        if claimed.rowcount:
            row = conn.execute(
                "SELECT candidate FROM news_screening WHERE url_hash=?", (key,)
            ).fetchone()
            return lease, row["candidate"]
        return None


def defer_screening(key, lease, candidate, seconds, *, historical=False):
    with get_conn() as conn:
        conn.execute(
            "UPDATE news_screening SET candidate=?, retry_at=?, leased=0 "
            "WHERE url_hash=? AND retry_at=? AND (news_id IS NOT NULL)=?",
            (candidate, int(time.time()) + seconds, key, lease, historical))


def resolve_screening(key, lease, *, rejected=False, article=None):
    """拒绝仅保留 URL 哈希，录入与出队使用同一个事务。"""
    with get_conn() as conn:
        if rejected:
            conn.execute(
                "UPDATE news_screening SET candidate=NULL, retry_at=0, leased=0 "
                "WHERE url_hash=? AND retry_at=? AND news_id IS NULL", (key, lease))
            return False
        deleted = conn.execute(
            "DELETE FROM news_screening WHERE url_hash=? AND retry_at=? AND news_id IS NULL",
            (key, lease))
        if deleted.rowcount and article is not None:
            return insert_news(article, commit=False, screened=True,
                               title_only=not article.get("first_paragraph"))
        return False


def historical_screening_article(news_id):
    return get_conn().execute(
        "SELECT url, title, summary, edition, media, publisher, pub_date, source_key "
        "FROM news WHERE id=? AND llm_decision IS NULL AND source_excluded=0",
        (news_id,),
    ).fetchone()


def publisher_article_links(title, media_names, pub_date):
    hashes = [title_key(title, media) for media in media_names]
    placeholders = ",".join("?" for _ in hashes)
    return get_conn().execute(
        f"SELECT url FROM news WHERE title_hash IN ({placeholders}) AND pub_date=? "
        "ORDER BY id DESC LIMIT 8", (*hashes, pub_date)).fetchall()


def count_unscreened_news():
    return get_conn().execute(
        "SELECT COUNT(*) FROM news WHERE llm_decision IS NULL AND source_excluded=0").fetchone()[0]


def resolve_historical_screening(key, lease, news_id, decision, *, title_only=False):
    with get_conn() as conn:
        removed = conn.execute(
            "DELETE FROM news_screening WHERE url_hash=? AND retry_at=? AND news_id=?",
            (key, lease, news_id))
        if not removed.rowcount or decision is None:
            return False
        updated = conn.execute(
            "UPDATE news SET llm_decision=?, llm_title_only=? "
            "WHERE id=? AND url_hash=? AND llm_decision IS NULL",
            (decision, int(title_only), news_id, key))
        return bool(updated.rowcount)


def should_check_body(url: str, edition="") -> bool:
    base = url_key(url)
    key = article_key({"url": url, "edition": edition})
    return get_conn().execute(
        "SELECT 1 FROM news WHERE url_hash=? OR (url_hash=? AND edition_key=?) UNION ALL "
        "SELECT 1 FROM body_checks WHERE url_hash=? AND retry_after>? UNION ALL "
        "SELECT 1 FROM news_screening WHERE url_hash=? LIMIT 1",
        (key, base, publication.edition_key(edition), base, datetime.now().isoformat(), key),
    ).fetchone() is None


def remember_body_checks(unmatched, unavailable):
    if not unmatched and not unavailable:
        return
    conn = get_conn()
    now = datetime.now()
    with conn:
        conn.execute("DELETE FROM body_checks WHERE retry_after<=?", (now.isoformat(),))
        for urls, wait in ((unmatched, timedelta(days=config.BODY_SCAN_CACHE_DAYS)),
                           (unavailable, timedelta(hours=1))):
            retry_after = (now + wait).isoformat()
            conn.executemany("INSERT OR REPLACE INTO body_checks VALUES (?,?)",
                             ((url_key(url), retry_after) for url in urls))


def set_report_excluded(news_id, excluded):
    conn = get_conn()
    conn.execute("UPDATE news SET excluded_from_report=? WHERE id=?",
                 (int(excluded), news_id))
    conn.commit()


def count_news() -> int:
    return get_conn().execute(
        f"SELECT COUNT(*) c FROM news WHERE {_VISIBLE_NEWS}").fetchone()["c"]


# ---------------- 运行状态 ----------------
def set_state(key: str, value: str):
    conn = get_conn()
    conn.execute(
        "INSERT INTO state(key,value) VALUES(?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, value),
    )
    conn.commit()


def get_state(key: str, default=None):
    row = get_conn().execute(
        "SELECT value FROM state WHERE key=?", (key,)
    ).fetchone()
    return row["value"] if row else default


def update_enrichment(url: str, summary: str, units: list, category: str,
                      pub_date: str = "", pub_time: str = "", *,
                      publisher="", original_url="", edition="", position="", media="",
                      source_excluded=False):
    """文章详情富化后回写。"""
    conn = get_conn()
    base = url_key(url)
    page_key = publication.edition_key(edition)
    key = article_key({"url": url, "edition": edition})
    article_args = (key, base, page_key)
    new_title_hash = ""
    if media:
        row = conn.execute(
            "SELECT title FROM news WHERE url_hash=? OR (url_hash=? AND edition_key=?)",
            article_args).fetchone()
        if row:
            new_title_hash = title_key(row["title"], media)
    conn.execute(
        """
        UPDATE news SET summary=COALESCE(NULLIF(?,''),summary),
                        units=COALESCE(NULLIF(?,''),units),
                        category=COALESCE(NULLIF(?,''),category),
                        pub_date=COALESCE(NULLIF(?,''),pub_date),
                        pub_time=COALESCE(NULLIF(?,''),pub_time),
                        publisher=COALESCE(NULLIF(?,''),publisher),
                        original_url=COALESCE(NULLIF(?,''),original_url),
                        position=COALESCE(NULLIF(?,''),position),
                        media=COALESCE(NULLIF(?,''),media),
                        title_hash=COALESCE(NULLIF(?,''),title_hash),
                        source_excluded=MAX(source_excluded,?)
        WHERE url_hash=? OR (url_hash=? AND edition_key=?)
        """,
        (summary or "", "、".join(units or []) or "", category or "",
         pub_date or "", pub_time or "", publisher or "", original_url or "",
         position or "", media or "", new_title_hash, int(source_excluded), *article_args),
    )
    conn.commit()


def get_need_enrich(limit=40, max_attempts=None):
    """取需要详情富化的条目：缺摘要或精确发布日期的最近记录。

    限制最大尝试次数，避免死链/反爬站点在每个周期被反复请求。
    """
    max_attempts = max_attempts or config.ENRICH_MAX_ATTEMPTS
    return get_conn().execute(
        f"""
        SELECT url, title, summary, edition, media, pub_date, pub_time, source_key FROM news
        WHERE (summary='' OR summary IS NULL OR pub_date='' OR pub_date IS NULL
               OR (edition<>'' AND COALESCE(units,'')='')
               OR (publisher='' AND (source_key='bjd_app' OR url LIKE '%://peking.bjd.com.cn/%'
                   OR url LIKE '%://xinwen.bjd.com.cn/%')))
          AND {_VISIBLE_NEWS}
          AND url IS NOT NULL AND url != ''
          AND COALESCE(enrich_attempts, 0) < ?
        ORDER BY id DESC
        LIMIT ?
        """,
        (max_attempts, limit),
    ).fetchall()


def bump_enrich_attempt(url: str, *, edition=""):
    """记录一次富化尝试（成功或失败均计数）。"""
    conn = get_conn()
    conn.execute(
        "UPDATE news SET enrich_attempts = COALESCE(enrich_attempts, 0) + 1 "
        "WHERE url_hash=? OR (url_hash=? AND edition_key=?)",
        (article_key({"url": url, "edition": edition}), url_key(url), publication.edition_key(edition)))
    conn.commit()


# ---------------- GUI 查询辅助 ----------------
# 无发布日期的条目按抓取日期归档，与 exporter 的口径保持一致。
_ORDER_EXPR = "COALESCE(NULLIF(pub_time,''), NULLIF(pub_date,''), fetched_at) DESC, id DESC"


def _news_where(text="", *, date_from=None, date_to=None, media=None,
                level=None, report_only=False) -> tuple:
    """构造筛选条件；片段全部来自固定字符串，值走参数绑定。"""
    clauses, params = [_VISIBLE_NEWS], []
    if text:
        like = f"%{text.strip()}%"
        clauses.append("(title LIKE ? OR summary LIKE ? OR units LIKE ? "
                       "OR media LIKE ? OR publisher LIKE ?)")
        params.extend([like, like, like, like, like])
    if report_only:
        clauses.append("excluded_from_report = 0")
        clauses.append("NULLIF(pub_date, '') IS NOT NULL")
    if date_from:
        clauses.append("pub_date >= ?")
        params.append(date_from)
    if date_to:
        clauses.append("pub_date <= ?")
        params.append(date_to)
    if media:
        clauses.append("media = ?")
        params.append(media)
    if level:
        clauses.append("match_level = ?")
        params.append(int(level))
    where = " WHERE " + " AND ".join(clauses)
    return where, params


def report_rows(date_from, date_to, *, text="", media=None, level=None):
    where, params = _news_where(
        text, date_from=date_from, date_to=date_to, media=media,
        level=level, report_only=True)
    return [dict(row) for row in get_conn().execute(
        f"SELECT * FROM news{where} ORDER BY pub_date, media, CAST(edition_key AS INTEGER), title, id",
        params)]


def search_news(text="", *, date_from=None, date_to=None, media=None,
                level=None, limit=100, offset=0) -> list:
    """按条件分页查询新闻，返回 dict 列表（可跨线程安全传递）。"""
    where, params = _news_where(
        text, date_from=date_from, date_to=date_to, media=media, level=level)
    rows = get_conn().execute(
        f"SELECT * FROM news{where} ORDER BY {_ORDER_EXPR} LIMIT ? OFFSET ?",
        (*params, max(1, int(limit)), max(0, int(offset))),
    ).fetchall()
    return [dict(r) for r in rows]


def search_news_count(text="", *, date_from=None, date_to=None, media=None,
                      level=None) -> int:
    where, params = _news_where(
        text, date_from=date_from, date_to=date_to, media=media, level=level)
    row = get_conn().execute(
        f"SELECT COUNT(*) c FROM news{where}", params).fetchone()
    return int(row["c"]) if row else 0


def daily_counts(days=7) -> list:
    """最近 days 天（含今日）的每日条数，升序；不补零。"""
    today = datetime.now().date()
    d_from = (today - timedelta(days=max(1, days) - 1)).strftime("%Y-%m-%d")
    d_to = today.strftime("%Y-%m-%d")
    rows = get_conn().execute(
        f"""
        SELECT pub_date AS day, COUNT(*) AS c
        FROM news
        WHERE pub_date BETWEEN ? AND ? AND {_VISIBLE_NEWS}
        GROUP BY day
        ORDER BY day ASC
        """,
        (d_from, d_to),
    ).fetchall()
    return [{"day": r["day"], "count": int(r["c"])}
            for r in rows if r["day"]]


def top_media(days=7, limit=5) -> list:
    """按发布日期统计可见稿件，与概览趋势和新闻库的媒体筛选口径一致。"""
    today = datetime.now().date()
    start = today - timedelta(days=days - 1)
    rows = get_conn().execute(
        f"""
        SELECT media, COUNT(*) AS count FROM news
        WHERE pub_date BETWEEN ? AND ? AND {_VISIBLE_NEWS}
          AND NULLIF(media, '') IS NOT NULL
        GROUP BY media ORDER BY count DESC, media LIMIT ?
        """, (start.isoformat(), today.isoformat(), limit),
    ).fetchall()
    return [dict(row) for row in rows]


def dashboard_stats() -> dict:
    """概览页统计：总量、今日、近 7 天、覆盖媒体数。"""
    conn = get_conn()
    today = datetime.now().date()
    d_today = today.strftime("%Y-%m-%d")
    d_week = (today - timedelta(days=6)).strftime("%Y-%m-%d")
    row = conn.execute(
        f"""
        SELECT
          COUNT(*) AS total,
          SUM(CASE WHEN pub_date = ? THEN 1 ELSE 0 END) AS today,
          SUM(CASE WHEN pub_date BETWEEN ? AND ? THEN 1 ELSE 0 END) AS week,
          COUNT(DISTINCT NULLIF(media,'')) AS media_count
        FROM news
        WHERE {_VISIBLE_NEWS}
        """,
        (d_today, d_week, d_today),
    ).fetchone()
    return {
        "total": int(row["total"] or 0),
        "today": int(row["today"] or 0),
        "week": int(row["week"] or 0),
        "media_count": int(row["media_count"] or 0),
    }


def distinct_media() -> list:
    rows = get_conn().execute(
        "SELECT DISTINCT media FROM news "
        f"WHERE media IS NOT NULL AND media != '' AND {_VISIBLE_NEWS} ORDER BY media"
    ).fetchall()
    return [r["media"] for r in rows]


def reset_conn():
    """fork 后调用：关闭继承的连接并置空，强制线程重建新连接。"""
    conn = getattr(_local, "conn", None)
    if conn is not None:
        try:
            conn.close()
        except Exception:
            pass
    _local.conn = None
