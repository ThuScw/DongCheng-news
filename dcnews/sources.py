# -*- coding: utf-8 -*-
"""数据源适配器：统一返回候选新闻列表 [{url,title,media,pub_date,pub_time,summary}]。

数据源按采集方式分为四类：
  A. 站内搜索型（search()，支持关键词检索与时间过滤，用于补爬）：
     - cctv        央视网（Scrapling 解析服务端渲染搜索页）
     - chinadaily  中国日报网检索 API（JSON）
     - thepaper    澎湃新闻搜索 API（JSON）
  B. 聚合搜索型（全网门户聚合检索）：
     - baidu       百度资讯搜索（Scrapling 解析）
     - toutiao     头条搜索（公开候选与原文链接）
  C. 列表型（频道/首页/按日滚动，常态监听）：
     人民网、新华网、中新网、千龙网、新京报、国际在线、光明网、央广网、
     中工网、中青在线、中国青年网、中国经济网、中国科技网、瞭望、半月谈、
     人民政协网、中国网、海外网、求是网、法治日报、健康报网、北青网、
     首都之窗、凤凰网、界面新闻、大公网、文汇网、网易、搜狐、每日经济新闻、
     人民论坛网、中评网、中国警察网、未来网、中国共产党新闻网、香港商报、
     中国妇女网、证券时报网、东方财富网、民主与法制网、文旅中国、
     中国政府网、京报网（北京日报）、21财经、中国质量新闻网、
     北京日报客户端、北京时间、北京工会、北京学习平台、中新社北京分社、
     北京商报、北京市文化和旅游局
  D. 电子报型（纸媒版面，按日期可回溯，v1.3.0 新增）：
     - epaper_bjrb / epaper_bjwb / epaper_bjqn  京报集团数字报
       （北京日报、北京晚报、北京青年报；URL 按日期组织，可回溯任意日期）
     - epaper_rmrb  人民日报电子版（人民网数字报）
     - epaper_gmrb  光明日报电子版
     - epaper_ldwb  劳动午报电子版（从北京市总工会目录定位各期）
     - takefoto     北晚在线（北京晚报官方网站）
     版次与正文摘要分别记录。
"""
import json
import re
import urllib.parse
from datetime import datetime, timedelta, timezone

from scrapling import Selector

from . import config, db, legal_history, net, publication, tkww_history, xuexi
from .dates import parse_date_from_url, publication_time
from .keywords import is_dongcheng

# ---------- 统一工具 ----------


def _mk(url, title, media, pub_date="", pub_time="", summary="",
        source_key="", *, edition="", position=""):
    channel = publication.platform_channel(url)
    return {
        "url": url.strip(), "title": net.clean_text(title),
        "media": channel or media, "pub_date": pub_date or "",
        "publisher": media if channel and publication.is_district_account(media) else "",
        "pub_time": pub_time or pub_date or "",
        "summary": net.clean_text(summary), "source_key": source_key,
        "edition": edition, "position": position,
    }


def _abs(base, href):
    return urllib.parse.urljoin(base, href)


_CJK = re.compile(r"[\u4e00-\u9fff]")
_BEIJING_TZ = timezone(timedelta(hours=8))


def _clean_title(raw: str) -> str:
    """列表锚文本规整：去掉时间/互动数字尾巴，剔除过短或无汉字的。"""
    s = net.clean_text(raw or "")
    s = re.sub(r"\s*\d+(?:评论|阅读|浏览|播放|次|人|赞|浏览量)\s*$", "", s)
    s = re.sub(r"\s*(?:\d+天前|\d+小时前|\d+分钟前|刚刚|今天|昨天|前天)\s*$", "", s)
    s = re.sub(r"^\s*(?:视频|图文|直播|专题|海报)\s*[|｜]?\s*", "", s)
    # 列表页常把排名/条数拼在标题前（如“9 东城公安…”），仅在有空格时剥离
    s = re.sub(r"^\d{1,3}\s+(?=\S)", "", s)
    if len(_CJK.findall(s)) < 4:
        return ""
    return s


# =========================================================
# A. 搜索型数据源
# =========================================================

class CctvSearch:
    """央视网（CCTV）站内搜索：服务端渲染，Scrapling 解析。"""
    key = "cctv"
    default_media = "央视网"
    base = "https://search.cctv.com/search.php"
    queries = ("东城区", "北京东城", "中国国家博物馆", "国家自然博物馆", "故宫博物院",
               "王府井", "隆福寺", "前门大街", "西兴隆街")

    def search(self, date_from=None, date_to=None, max_pages=3):
        """抓取搜索结果；date_from/date_to 为 'YYYY-MM-DD'，None 表示不限。"""
        results = {}
        for kw in self.queries:
            for page_no in range(1, max_pages + 1):
                url = (f"{self.base}?qtext={urllib.parse.quote(kw)}"
                       f"&type=web&sort=time&page={page_no}")
                page = net.fetch_page(url)
                if page is None:
                    break
                items = page.css("li.image")
                if not items:
                    break
                dates = []
                for it in items:
                    h3 = it.css("h3.tit")
                    span = h3[0].find("span") if h3 else None
                    a = (h3[0].find("a") if h3 else None) or \
                        (span.find("a") if span is not None else None)
                    if a is None:
                        continue
                    title = net.clean_text(a.get_all_text() or "")
                    href = ""
                    if span is not None:
                        href = span.attrib.get("lanmu1", "") or ""
                    if not href:
                        href = a.attrib.get("href", "") or ""
                    if href.startswith("link_p.php"):
                        q = urllib.parse.parse_qs(
                            urllib.parse.urlparse(href).query)
                        href = q.get("targetpage", [""])[0]
                    if not (href and title):
                        continue
                    d, t = "", ""
                    tim = it.css("span.tim")
                    if tim:
                        m = re.search(r"(20\d{2}-\d{2}-\d{2})"
                                      r"(?:\s+(\d{2}:\d{2}))?",
                                      tim[0].get_all_text() or "")
                        if m:
                            d = m.group(1)
                            t = (f"{m.group(1)} {m.group(2)}"
                                 if m.group(2) else m.group(1))
                    if not d:
                        d, t = parse_date_from_url(href)
                    dates.append(d)
                    if date_from and d and d < date_from:
                        continue
                    if date_to and d and d > date_to:
                        continue
                    src = ""
                    s = it.css("span.src")
                    if s:
                        src = _clean_src(s[0].get_all_text())
                    p = it.css("p.bre")
                    summary = net.clean_text(p[0].get_all_text()) if p else ""
                    results.setdefault(href, _mk(href, title, src or self.default_media,
                                                 d, t, summary, self.key))
                if date_from and dates and all(day and day < date_from for day in dates):
                    break
        return list(results.values())


_CCTV_CHANNEL_WORDS = {
    "新闻", "体育", "经济", "法治", "教育", "青少", "公益频道", "地方频道",
    "科教", "社会", "军事", "农业", "旅游", "时尚", "综艺", "电影", "电视剧",
    "纪录", "动画", "少儿", "音乐", "戏曲", "文化", "健康", "汽车", "房产",
    "央博", "央视网报", "央视新闻",
}
_MEDIA_HINTS = ("报", "网", "台", "社", "刊", "端", "讯", "视", "广播", "融媒")


def _clean_src(src: str):
    """CCTV 搜索结果的'来源'字段可能是栏目名，归一为媒体名。"""
    src = (src or "").replace("来源：", "").strip()
    if not src:
        return ""
    if src in _CCTV_CHANNEL_WORDS:
        return "央视网"
    if len(src) <= 4 and not any(h in src for h in _MEDIA_HINTS):
        return "央视网"
    return src


class ChinaDailySearch:
    """中国日报网站内检索和北京频道。"""
    key = "chinadaily"
    api = "https://newssearch.chinadaily.com.cn/rest/search"

    def search(self, date_from=None, date_to=None, max_pages=3):
        results = []
        for kw in ("东城区", "北京东城"):
            for page in range(1, max_pages + 1):
                data = net.get_json(
                    self.api,
                    params={"keywords": kw, "page": page, "size": 20,
                            "language": "zh", "type": "article"},
                )
                if not data:
                    break
                items = data.get("content") or []
                if not items:
                    break
                # 注意：该 API 按相关性排序（非时间序），不能用旧日期早停分页，
                # 只做客户端过滤；翻页上限由 max_pages 控制。
                for it in items:
                    d, t = _epoch_ms(it.get("publishTime"))
                    if date_from and d and d < date_from:
                        continue
                    if date_to and d and d > date_to:
                        continue
                    results.append(_mk(
                        it.get("url") or it.get("originUrl") or "",
                        it.get("title") or "",
                        net.clean_text(it.get("source") or "") or "中国日报",
                        d, t, it.get("summary") or it.get("leadinLine") or "",
                        self.key,
                    ))
        by_url = {item["url"]: item for item in results}
        for item in ChinaDailyBeijing().fetch(date_from, date_to):
            item["trusted_search"] = False
            by_url.setdefault(item["url"], item)
        return list(by_url.values())


def _epoch_ms(v):
    try:
        v = int(v)
        dt = datetime.fromtimestamp(v / 1000.0, _BEIJING_TZ)
        return dt.strftime("%Y-%m-%d"), dt.strftime("%Y-%m-%d %H:%M")
    except Exception:
        return "", ""


class ThepaperSearch:
    """澎湃新闻搜索 API（JSON）。"""
    key = "thepaper"
    api = "https://api.thepaper.cn/search/web/news"

    def search(self, date_from=None, date_to=None, max_pages=3):
        start = end = 0
        if date_from:
            start = int(datetime.strptime(date_from, "%Y-%m-%d")
                        .replace(tzinfo=_BEIJING_TZ).timestamp()) * 1000
        if date_to:
            end = int((datetime.strptime(date_to, "%Y-%m-%d").replace(tzinfo=_BEIJING_TZ)
                       + timedelta(days=1)).timestamp()) * 1000 - 1
        results = {}
        for kw in ("北京东城", "东城区"):
            for page in range(1, max_pages + 1):
                if net.request_cancelled():
                    return list(results.values())
                data = net.get_json(
                    self.api,
                    post_json={"word": kw, "pageNum": page, "pageSize": 20,
                               "searchType": 1, "sortType": 1,
                               "startTime": start, "endTime": end},
                )
                if not data:
                    break
                listing = data.get("data") or {}
                items = listing.get("list") or []
                if not items:
                    break
                if listing.get("pageNum") is not None and str(listing["pageNum"]) != str(page):
                    net.record_request("澎湃新闻检索未返回请求的页码", replace_success=True)
                    break
                days = []
                for it in items:
                    d, t = _epoch_ms(it.get("pubTimeLong"))
                    if not d:
                        d, t = publication_time(it.get("publishTime"))
                    days.append(d)
                    if date_from and d and d < date_from:
                        continue
                    if date_to and d and d > date_to:
                        continue
                    cont_id = str(it.get("contId") or "")
                    if not cont_id.isdecimal() or cont_id in results:
                        continue
                    url = f"https://www.thepaper.cn/newsDetail_forward_{cont_id}"
                    summary = net.clean_text(
                        re.sub(r"<[^>]+>", "", str(it.get("summary") or "")))
                    results[cont_id] = _mk(url, it.get("name") or "", "澎湃新闻", d, t, summary, self.key)
                if listing.get("hasNext") is False or (date_from and all(day and day < date_from for day in days)):
                    break
        return list(results.values())


def _parse_pub_time(v):
    """解析中文时间文本：绝对日期、相对时间（刚刚/N分钟前/昨天21:36）。"""
    v = str(v or "").strip()
    if not v:
        return "", ""

    # 绝对日期：2026-10-22 09:23:16 / 2026年10月22日 09:23
    m = re.match(
        r"^\s*(20\d{2})[-/年.](\d{1,2})[-/月.](\d{1,2})日?"
        r"(?:[ T](\d{1,2}):(\d{2}))?", v)
    if m:
        try:
            dt = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)),
                          int(m.group(4) or 0), int(m.group(5) or 0))
        except ValueError:
            return "", ""
        return dt.strftime("%Y-%m-%d"), dt.strftime("%Y-%m-%d %H:%M")

    # epoch 秒/毫秒（头条 publish_time）
    if re.match(r"^\d{10,13}$", v):
        try:
            ts = int(v)
            dt = datetime.fromtimestamp(ts / (1000.0 if ts > 10 ** 12 else 1.0))
            return dt.strftime("%Y-%m-%d"), dt.strftime("%Y-%m-%d %H:%M")
        except (ValueError, OSError):
            return "", ""

    now = datetime.now()
    if "刚刚" in v:
        return now.strftime("%Y-%m-%d"), now.strftime("%Y-%m-%d %H:%M")

    m = re.search(r"(\d+)\s*分钟前", v)
    if m:
        dt = now - timedelta(minutes=int(m.group(1)))
        return dt.strftime("%Y-%m-%d"), dt.strftime("%Y-%m-%d %H:%M")

    m = re.search(r"(\d+)\s*小时前", v)
    if m:
        dt = now - timedelta(hours=int(m.group(1)))
        return dt.strftime("%Y-%m-%d"), dt.strftime("%Y-%m-%d %H:%M")

    m = re.search(r"(\d+)\s*天前", v)
    if m:
        dt = now - timedelta(days=int(m.group(1)))
        return dt.strftime("%Y-%m-%d"), dt.strftime("%Y-%m-%d %H:%M")

    days = 1 if "昨天" in v else (2 if "前天" in v else (0 if "今天" in v else None))
    if days is not None:
        hm = re.search(r"(\d{1,2}):(\d{2})", v)
        dt = now - timedelta(days=days)
        if hm:
            try:
                dt = dt.replace(hour=int(hm.group(1)), minute=int(hm.group(2)))
            except ValueError:
                pass
        return dt.strftime("%Y-%m-%d"), dt.strftime("%Y-%m-%d %H:%M")
    return "", ""


# =========================================================
# B. 聚合搜索型数据源
# =========================================================

def aggregate_article_allowed(url):
    """聚合结果只接收可直接请求的公开稿件链接。"""
    try:
        parsed = urllib.parse.urlsplit(url)
    except ValueError:
        return False
    host = (parsed.hostname or "").rstrip(".")
    if parsed.scheme not in ("https", "http") or not host or parsed.username is not None:
        return False
    if host == "toutiao.com" or host.endswith(".toutiao.com"):
        return bool(re.fullmatch(r"/(?:group|article)/\d+/?", parsed.path))
    return not (host in ("www.baidu.com", "baidu.com") and parsed.path == "/link")


_LOCAL_SEARCH_TERMS = ("王府井 商圈", "隆福寺", "南锣鼓巷 文化", "前门大街")


def _aggregate_queries(queries, date_to, offset):
    if date_to:
        return (*queries, *_LOCAL_SEARCH_TERMS)
    index = (datetime.now().toordinal() + offset) % len(_LOCAL_SEARCH_TERMS)
    return (*queries, _LOCAL_SEARCH_TERMS[index])


class BaiduSearch:
    """百度资讯搜索：全网新闻聚合（requests 拉取 + Selector 解析）。

    百度对 Scrapling 的浏览器指纹会弹验证码，故这里复用 requests 会话；
    结果块中可读到“新闻来源：XXX”与“发布于：N小时前”，据此回填
    原始媒体与发布时间（不再统一写成“百度资讯聚合”）。
    """
    key = "baidu"
    base = "https://www.baidu.com/s"
    queries = ["北京东城", "东城区"]

    def search(self, date_from=None, date_to=None, max_pages=3):
        results, seen = [], set()
        for kw in _aggregate_queries(self.queries, date_to, offset=0):
            if net.request_cancelled():
                break
            url = (f"{self.base}?wd={urllib.parse.quote(kw)}"
                   f"&tn=news&rtt=4&bsst=1&cl=2")
            page = net.fetch_page_decoded(url, encoding="utf-8", retries=1)
            if page is None:
                continue
            if "百度安全验证" in page.html_content:
                net.record_request("百度资讯返回安全验证页", replace_success=True)
                continue
            blocks = page.css("div.result-op")
            if blocks:
                for blk in blocks:
                    h3s = blk.css("h3")
                    a = h3s[0].find("a") if h3s else None
                    if a is None:
                        continue
                    it = self._parse_block(blk, a)
                    if it is None or it["url"] in seen:
                        continue
                    d = it["pub_date"]
                    if date_from and d and d < date_from:
                        continue
                    if date_to and d and d > date_to:
                        continue
                    seen.add(it["url"])
                    results.append(it)
            else:
                # 旧版结构兜底：h3 锚点直接解析
                for h3 in page.css("h3"):
                    a = h3.find("a")
                    if a is None:
                        continue
                    title = net.clean_text(a.get_all_text() or "")
                    href = a.attrib.get("href", "") or ""
                    if not (title and href and len(title) > 8):
                        continue
                    if not aggregate_article_allowed(href):
                        continue
                    if href in seen:
                        continue
                    d, t = parse_date_from_url(href)
                    if date_from and d and d < date_from:
                        continue
                    if date_to and d and d > date_to:
                        continue
                    seen.add(href)
                    results.append(_mk(href, title, "百度资讯聚合",
                                       d, t, title, self.key))
        return results

    def _parse_block(self, blk, a):
        title = net.clean_text(a.get_all_text() or "")
        href = a.attrib.get("href", "") or ""
        if not (title and href and len(title) > 8):
            return None
        if not aggregate_article_allowed(href):
            return None
        media = ""
        for s in blk.css("span.c-color-gray"):
            label = (s.attrib.get("aria-label") or "").strip()
            if label.startswith("新闻来源"):
                media = net.clean_text(label.split("：", 1)[-1])
                break
        time_label = ""
        for s in blk.css("span.c-color-gray2"):
            label = (s.attrib.get("aria-label") or "").strip()
            if label.startswith("发布于"):
                time_label = label.split("：", 1)[-1]
                break
        d, t = _parse_pub_time(time_label)
        if not d:
            d, t = parse_date_from_url(href)
        summary = ""
        for s in blk.css("span.c-color-text"):
            summary = net.clean_text(s.get_all_text() or "")
            break
        return _mk(href, title, media or "百度资讯聚合",
                   d, t, summary, self.key)


class ToutiaoSearch:
    """今日头条搜索（so.toutiao.com）：cr-params 卡片解析 + zlink 解码。

    页面同时内嵌每张卡片的数据脚本，含 media_name / publish_time /
    datetime；解析为 gid → (原始媒体, 发布时间) 映射后回填，
    避免所有条目都记成“今日头条聚合”。
    """
    key = "toutiao"
    base = "https://so.toutiao.com/search"
    queries = ["北京东城", "东城区"]

    def search(self, date_from=None, date_to=None, max_pages=3):
        results = []
        seen = set()
        for kw in _aggregate_queries(self.queries, date_to, offset=2):
            if net.request_cancelled():
                break
            url = (f"{self.base}?keyword={urllib.parse.quote(kw)}"
                   f"&pd=information")
            page = net.fetch_page(url)
            if page is None:
                continue
            meta = _toutiao_meta(page.html_content or "")
            for card in page.css("[cr-params]"):
                try:
                    entry = json.loads(card.attrib["cr-params"])
                except (TypeError, ValueError):
                    continue
                if not isinstance(entry, dict):
                    continue
                title = net.clean_text(str(entry.get("title") or ""))
                gid = str(entry.get("gid") or "")
                links = [entry.get("url"), card.attrib.get("href")]
                links.extend(link.attrib.get("href") for link in card.css("h3 a[href]"))
                real = next((target for link in links if (target := self._article_link(link))), "")
                if not real and re.fullmatch(r"\d{10,25}", gid):
                    real = f"https://www.toutiao.com/group/{gid}/"
                if not (title and real) or real in seen:
                    continue
                seen.add(real)
                media, time_val = meta.get(gid, ("", ""))
                d, t_s = _parse_pub_time(time_val)
                if not d:
                    d, t_s = _parse_pub_time(entry.get("createTime"))
                if not d:
                    d, t_s = parse_date_from_url(real)
                if date_from and d and d < date_from:
                    continue
                if date_to and d and d > date_to:
                    continue
                results.append(_mk(real, title, media or "今日头条聚合",
                                   d, t_s, title, self.key))
        return results

    @staticmethod
    def _article_link(link):
        if not isinstance(link, str) or not link:
            return ""
        try:
            parsed = urllib.parse.urlsplit(link)
            if parsed.path == "/search/jump" and parsed.hostname in (None, "so.toutiao.com"):
                link = urllib.parse.parse_qs(parsed.query).get("url", [""])[0]
                parsed = urllib.parse.urlsplit(link)
            if parsed.hostname == "article.zlink.toutiao.com":
                link = urllib.parse.parse_qs(parsed.query).get("h5_url", [""])[0]
        except ValueError:
            return ""
        return link if aggregate_article_allowed(link) else ""


def _toutiao_meta(html: str):
    """从头条数据脚本中提取 gid → (media_name, 发布时间) 映射。"""
    meta = {}
    for _bid, body in re.findall(
            r'<script[^>]*data-id="([^"]+)"[^>]*>(.*?)</script>',
            html or "", re.S):
        mm = re.search(r'"media_name":"([^"]{1,40})"', body)
        if not mm:
            continue
        media = net.clean_text(mm.group(1))
        dt = re.search(r'"datetime":"([^"]{4,25})"', body)
        ts = re.search(r'"publish_time":"?(\d{10,13})"?', body)
        time_val = dt.group(1) if dt else (ts.group(1) if ts else "")
        gids = re.findall(
            r'"(?:gid|group_id|item_id)":"?(\d{10,25})"?', body)
        for g in gids:
            meta.setdefault(g, (media, time_val))
    return meta


# =========================================================
# C. 列表型数据源（Scrapling CSS 锚点解析）
# =========================================================

GENERIC_ART = re.compile(
    r"\.(?:s?html?|htm)(?:\?|#|$)|/a/\d|/c/\d|/detail/\d|/content_?\d|"
    r"/group/\d|/doc/\d|/article/|/dy/|/news/20")


class ListSource:
    """列表型源基类：Scrapling 解析页面 <a> 锚点，按域名/正则过滤文章链接。

    子类属性：
      key / media / pages    源标识、媒体名、入口页列表
      domain                 URL 必须包含的域名（必填）
      art                    额外的 URL 过滤正则（可选）
    """

    key = ""
    media = ""
    pages = []
    domain = ""
    extra_domains = ()
    art = None
    encoding = ""  # 非 UTF-8 站点（如 GBK）填写编码，走 requests 解码
    https_articles = False
    min_title_length = 8
    skip_title_prefix = ("更多", "图片", "视频专题", "点击", "查看", "详情",
                         "[", "专题", "热线", "关于", "登录", "注册")

    def _url_ok(self, url):
        parsed = urllib.parse.urlsplit(url)
        host = parsed.hostname or ""
        if parsed.scheme not in ("http", "https"):
            return False
        if self.domain and not any(host == domain or host.endswith("." + domain)
                                   for domain in (self.domain, *self.extra_domains)):
            return False
        if self.art is not None:
            return bool(self.art.search(url))
        return bool(GENERIC_ART.search(url))

    def _get(self, page_url):
        if self.encoding:
            return net.fetch_page_decoded(page_url, self.encoding)
        return net.fetch_page(page_url)

    def fetch(self, date_from=None, date_to=None):
        return self._fetch_pages(self.pages, date_from, date_to)

    def _fetch_pages(self, pages, date_from=None, date_to=None):
        items, seen = [], set()
        for page_url in pages:
            if net.request_cancelled():
                break
            if (page := self._open_listing(page_url)) is not None:
                items.extend(self._page_items(page, page_url, seen, date_from, date_to))
        return items

    def _open_listing(self, url):
        before = net.request_error_count()
        page = self._get(url)
        if page is None and net.request_error_count() == before and not net.request_cancelled():
            net.record_request(f"入口页无响应：{url}")
        return page

    def _fetch_linked_pages(self, pages, date_from, date_to, max_pages, numbered_path, *, declared_count=None):
        """使用原栏目公布的链接或页数逐页读取。"""
        items = {}
        for start in pages:
            origin = urllib.parse.urlsplit(start)
            current = start
            for number in range(1, max_pages + 1):
                if net.request_cancelled():
                    return list(items.values())
                page = self._open_listing(current)
                if page is None:
                    break
                rows = list(self._page_items(page, current, set(), None, None))
                for item in rows:
                    day = item["pub_date"]
                    if (date_from and day and day < date_from) or (date_to and day and day > date_to):
                        continue
                    items.setdefault(item["url"], item)
                if number == max_pages or (date_from and rows and
                                           all(it["pub_date"] and it["pub_date"] < date_from for it in rows)):
                    break
                path = numbered_path(origin.path, number + 1)
                if not path:
                    break
                total = declared_count(page) if declared_count else 0
                if total < number + 1:
                    base = getattr(page, "url", None) or current
                    if not any(
                        (parsed.scheme in ("http", "https") and parsed.netloc.lower() == origin.netloc.lower()
                         and parsed.path == path)
                        for anchor in page.css("a[href]")
                        for parsed in (urllib.parse.urlsplit(_abs(base, anchor.attrib["href"])),)
                    ):
                        break
                current = _abs(start, path)
        return list(items.values())

    def _page_items(self, page, page_url, seen, date_from, date_to):
        base_url = getattr(page, "url", "") or page_url
        for a in page.css("a"):
            href = (a.attrib.get("href") or "").strip()
            if not href or href.startswith(("#", "javascript", "mailto")):
                continue
            url = _abs(base_url, href)
            if self.https_articles and url.startswith("http://"):
                url = "https://" + url[len("http://"):]
            if url in seen:
                continue
            title = _clean_title(a.get_all_text() or "")
            if len(title) < self.min_title_length or title.startswith(self.skip_title_prefix):
                continue
            if not self._url_ok(url):
                continue
            seen.add(url)
            d, t = parse_date_from_url(url)
            if date_from and d and d < date_from:
                continue
            if date_to and d and d > date_to:
                continue
            yield _mk(url, title, self.media, d, t, "", self.key)


def _news_node_path(path, number):
    match = re.fullmatch(r"(.*/node_\d+)(\.html?)", path)
    return f"{match[1]}_{number}{match[2]}" if match else ""


def _trs_archive_path(path, number):
    if path.endswith("/"):
        return f"{path}index_{number - 1}.html"
    match = re.fullmatch(r"(.*/index)(\.s?html?)", path)
    return f"{match[1]}_{number - 1}{match[2]}" if match else ""


def _trs_archive_count(page):
    script = page.html_content or ""
    patterns = (
        r"\bvar\s+pageCount\s*=\s*(\d+)\s*;",
        r"""\bPager\(\{\s*size\s*:\s*(\d+)\s*,\s*current\s*:\s*\d+\s*,\s*prefix\s*:\s*['"]index['"]""",
        r"""\bcreatePageHTML\(\s*(\d+)\s*,\s*\d+\s*,\s*['"]index['"]""",
    )
    for pattern in patterns:
        if result := re.search(pattern, script):
            return int(result[1])
    return 0


def _people_archive_path(path, number):
    return f"{path.rsplit('/', 1)[0]}/index{number}.html"


class ChinanewsScroll(ListSource):
    """中新网滚动新闻：按日期可回溯，支持补爬。"""
    key = "chinanews"
    media = "中新网"
    domain = "chinanews.com.cn"
    art = re.compile(r"/\w+/20\d{2}/\d{2}-\d{2}/\d+\.shtml")

    def _pages_for(self, date_from, date_to):
        days = []
        if date_from:
            d0 = datetime.strptime(date_from, "%Y-%m-%d")
            d1 = datetime.strptime(date_to, "%Y-%m-%d")
            d0 = max(d0, d1 - timedelta(days=config.MAX_BACKFILL_DAYS - 1))
            while d0 <= d1:
                days.append(d0)
                d0 += timedelta(days=1)
        else:
            days = [datetime.now() - timedelta(days=1), datetime.now()]
        return [f"https://www.chinanews.com.cn/scroll-news/"
                f"{d.strftime('%Y')}/{d.strftime('%m%d')}/news.shtml"
                for d in days]

    def fetch(self, date_from=None, date_to=None):
        date_to = date_to or datetime.now().strftime("%Y-%m-%d")
        return self._fetch_pages(self._pages_for(date_from, date_to), date_from, date_to)

    def search(self, date_from=None, date_to=None):
        return self.fetch(date_from, date_to)


class ChinanewsBeijing(ListSource):
    """中新社北京分社网页，与全国滚动新闻共用媒体名去重。"""

    key = "chinanews_bj"
    media = "中新网"
    default_media = "中新社北京分社"
    pages = ["https://www.bj.chinanews.com.cn/focus/1.html",
             "https://www.bj.chinanews.com.cn/"]
    domain = "bj.chinanews.com.cn"
    art = re.compile(r"/news/20\d{2}/\d{4}/\d+\.html$")

    def fetch_history(self, date_from, date_to, *, max_pages):
        """补爬东城区专栏和分社焦点新闻的公开分页。"""
        start = self.pages[0]
        archive = self._fetch_linked_pages(
            [start], date_from, date_to, max_pages,
            lambda path, number: f"/focus/{number}.html",
        )
        entries = self._fetch_pages(
            ["https://www.bj.chinanews.com.cn/focus/dc.html", self.pages[1]], date_from, date_to)
        return list({item["url"]: item for item in [*entries, *archive]}.values())


class MzyfzSource(ListSource):
    """民主与法制网：站点为 GBK 编码，使用 requests 手动解码。"""
    key = "mzyfz"
    media = "民主与法制网"
    pages = ["http://www.mzyfz.com/"]
    domain = "mzyfz.com"

    def fetch(self, date_from=None, date_to=None):
        items, seen = [], set()
        for page_url in self.pages:
            page = net.fetch_page_decoded(page_url)
            if page is None:
                continue
            for m in re.finditer(
                    r'<a[^>]+href="([^"]+)"[^>]*>([^<]{8,80})', page.html_content):
                href, raw = m.group(1), m.group(2)
                url = _abs(page_url, href)
                title = _clean_title(raw)
                if url in seen or len(title) < 8:
                    continue
                if not self._url_ok(url):
                    continue
                seen.add(url)
                d, tm = parse_date_from_url(url)
                if date_from and d and d < date_from:
                    continue
                if date_to and d and d > date_to:
                    continue
                items.append(_mk(url, title, self.media, d, tm, "", self.key))
        return items


# ---------- 列表源定义 ----------

class PeopleRoot(ListSource):
    """人民网：主站 + 北京频道。"""
    key = "people"
    media = "人民网"
    pages = ["http://bj.people.com.cn/GB/82838/", "http://www.people.com.cn/",
             "http://bj.people.com.cn/"]
    domain = "people.com.cn"
    art = re.compile(r"/n\d+/20\d{2}/\d{4}/c\d+-\d+\.html?")

    def fetch_history(self, date_from, date_to, *, max_pages):
        pages = ("http://bj.people.com.cn/GB/82838/337121/index1.html",
                 "http://bj.people.com.cn/GB/82838/index.html")
        archived = self._fetch_linked_pages(pages, date_from, date_to, max_pages, _people_archive_path)
        return list({item["url"]: item for item in [*archived, *self.fetch(date_from, date_to)]}.values())


class ChinaDailyBeijing(ListSource):
    """中国日报网北京新闻和本网专稿。"""
    key = "chinadaily"
    media = "中国日报"
    pages = ["https://bj.chinadaily.com.cn/5bd58386a3101a87ca8ff718",
             "https://bj.chinadaily.com.cn/"]
    domain = "bj.chinadaily.com.cn"
    art = re.compile(r"/a/20\d{4}/\d{2}/WS[0-9a-f]+\.html?(?:[?#]|$)")


class XinhuaRoot(ListSource):
    """新华网：主站 + 北京频道。"""
    key = "xinhua"
    media = "新华网"
    pages = ["http://www.bj.news.cn/wl/index.htm", "http://www.bj.news.cn/jz/index.htm",
             "http://www.bj.news.cn/", "https://www.news.cn/"]
    domain = "xinhuanet.com"
    extra_domains = ("news.cn",)
    art = re.compile(r"xinhuanet\.com/.+\.s?html?$|"
                     r"news\.cn/(?:[a-z0-9_-]+/)*20\d{6}/[0-9a-f]{16,}/c\.html$")


class Qianlong(ListSource):
    """千龙网（北京市官方新闻网站）：首页 + 北京频道。"""
    key = "qianlong"
    media = "千龙网"
    pages = ["https://www.qianlong.com/", "https://beijing.qianlong.com/"]
    domain = "qianlong.com"


class Bjnews(ListSource):
    """新京报公开全文检索、北京知道频道及主页。"""
    key = "bjnews"
    media = "新京报"
    pages = ["https://www.bjnews.com.cn/beijing", "https://www.bjnews.com.cn/education",
             "https://www.bjnews.com.cn/"]
    domain = "bjnews.com.cn"
    search_endpoint = "https://s.bjnews.com.cn/bjnews/getlist"
    queries = ("东城区", "王府井", "隆福寺", "前门大街")

    def fetch(self, date_from=None, date_to=None):
        return self.fetch_history(date_from, date_to, max_pages=2)

    def fetch_history(self, date_from, date_to, *, max_pages):
        items = {}
        excluded_links = set()
        search_unavailable = False
        for word in self.queries:
            if search_unavailable:
                break
            for page_no in range(1, max_pages + 1):
                if net.request_cancelled():
                    return list(items.values())
                query = urllib.parse.urlencode({"from": "bw", "page": page_no, "orderby": 1,
                                                "bwsk": word, "ft": 1})
                payload = net.fetch_json_page(f"{self.search_endpoint}?{query}")
                if payload is None:
                    search_unavailable = True
                    break
                data = payload.get("data") if isinstance(payload, dict) else None
                rows = data.get("data") if isinstance(data, dict) else None
                if not isinstance(rows, list) or payload.get("status") is not True:
                    net.record_request("新京报全文检索未返回预期的稿件列表", replace_success=True)
                    search_unavailable = True
                    break
                days = []
                for wrapper in rows:
                    row = wrapper.get("_source") or {}
                    day, stamp = publication_time(row.get("publish_time"))
                    if day:
                        days.append(day)
                    identifier = str(row.get("uuid") or "")
                    title = _clean_title(row.get("title") or "")
                    if (not re.fullmatch(r"[0-9]{10,22}", identifier) or not title or not day
                            or (date_from and day < date_from) or (date_to and day > date_to)):
                        continue
                    link = f"https://www.bjnews.com.cn/detail/{identifier}.html"
                    highlight = wrapper.get("highlight") or {}
                    summary = " ".join(net.clean_text(highlight.get(field) or "")[:600]
                                       for field in ("desc", "content")).strip()
                    item = _mk(link, title, self.media, day, stamp, summary, self.key)
                    item["publisher"] = net.clean_text((row.get("xjh_info") or {}).get("name") or "")
                    item["check_lead_relevance"] = True
                    if publication.excluded_publisher(item):
                        excluded_links.add(link)
                    else:
                        items.setdefault(link, item)
                if not rows or (days and date_from and max(days) < date_from):
                    break
        seen = set(items) | excluded_links
        for start in self.pages:
            url = start
            section = urllib.parse.urlsplit(start).path
            for _ in range(max_pages):
                if net.request_cancelled():
                    return [item for link, item in items.items() if link not in excluded_links]
                page = net.fetch_page(url, retries=0)
                if page is None:
                    break
                for item in self._page_items(page, url, seen, date_from, date_to):
                    items[item["url"]] = item
                link = page.css("a.last::attr(href)").get() or ""
                next_url = _abs(url, link)
                if (section not in ("/beijing", "/education") or next_url == url
                        or publication.hostname(next_url) != publication.hostname(start)
                        or not re.fullmatch(rf"{section}/[0-9]+\.html", urllib.parse.urlsplit(next_url).path)):
                    break
                url = next_url
        return [item for link, item in items.items() if link not in excluded_links]


class Cri(ListSource):
    """国际在线。"""
    key = "cri"
    media = "国际在线"
    pages = ["https://www.cri.cn/"]
    domain = "cri.cn"
    art = re.compile(r"cri\.cn/20\d{6}/[0-9a-f-]{20,}\.html")


class Gmw(ListSource):
    """光明网首页和地方频道的北京新闻。"""
    key = "gmw"
    media = "光明网"
    pages = ["https://difang.gmw.cn/bj/", "https://www.gmw.cn/"]
    domain = "gmw.cn"
    art = re.compile(r"gmw\.cn/(?:bj/)?20\d{2}-\d{2}/\d{2}/content_\d+\.html?(?:[?#]|$)")

    def fetch_history(self, date_from, date_to, *, max_pages):
        archive = "https://difang.gmw.cn/bj/node_12792.htm"
        return self._fetch_linked_pages([archive, *self.pages], date_from, date_to, max_pages, _news_node_path)


class Cnr(ListSource):
    """央广网（中央人民广播电台，GBK 编码）：总站 + 北京频道。"""
    key = "cnr"
    media = "央广网"
    pages = ["https://www.cnr.cn/", "https://www.cnr.cn/bj/"]
    domain = "cnr.cn"
    encoding = "gb18030"


class Workercn(ListSource):
    """中工网首页及其民生、工会、文旅栏目。"""
    key = "workercn"
    media = "中工网"
    pages = ["https://www.workercn.cn/society/", "https://www.workercn.cn/acftu/",
             "https://www.workercn.cn/ent/", "https://www.workercn.cn/"]
    domain = "workercn.cn"
    art = re.compile(r"(?:/c/20\d{2}-\d{2}-\d{2}/\d+\.shtml|"
                     r"/papers/grrb/20\d{2}/\d{2}/\d{2}/\d+/news-\d+\.html)(?:[?#]|$)")
    backfill_mode = "按日期回溯"

    def fetch_history(self, date_from, date_to, *, max_pages):
        items = {item["url"]: item for item in self.fetch(date_from, date_to)}
        today = datetime.now(_BEIJING_TZ).date()
        end = datetime.fromisoformat(date_to).date() if date_to else today
        floor = end - timedelta(days=config.EPAPER_MAX_BACKFILL_DAYS - 1)
        start = max(datetime.fromisoformat(date_from).date(), floor) if date_from else end
        for offset in range((end - start).days + 1):
            if net.request_cancelled():
                break
            day = start + timedelta(days=offset)
            issue = f"/papers/grrb/{day:%Y/%m/%d}/"
            front = f"https://www.workercn.cn{issue}1/page.html"
            first = self._open_listing(front)
            if first is None:
                continue
            layouts = {front: "1"}
            for anchor in first.css("a[href]"):
                url = _abs(front, anchor.attrib["href"])
                parsed = urllib.parse.urlsplit(url)
                if (parsed.scheme == "https" and parsed.netloc == "www.workercn.cn"
                        and (match := re.fullmatch(issue + r"(\d{1,2})/page\.html", parsed.path))):
                    layouts.setdefault(url, match[1])
            for url, number in layouts.items():
                if net.request_cancelled():
                    return list(items.values())
                layout = first if url == front else self._open_listing(url)
                if layout is None:
                    continue
                prefix = f"https://www.workercn.cn{issue}{number}/news-"
                for item in self._page_items(layout, url, set(), day.isoformat(), day.isoformat()):
                    if item["url"].startswith(prefix):
                        item.update(media="工人日报", edition=f"第{int(number):02d}版")
                        items[item["url"]] = item
        return list(items.values())


class Cyol(ListSource):
    """中青在线（中国青年报）。"""
    key = "cyol"
    media = "中青在线"
    pages = ["https://www.cyol.com/"]
    domain = "cyol.com"
    backfill_mode = "站内检索"
    _search_url = "https://sou.cyol.com/servlet/SearchServlet.do"
    _search_article = re.compile(r"/(?:gb/)?articles/20\d{2}-\d{2}/\d{2}/content_[\w-]+\.html")
    _search_terms = ("东城区", "北京东城", "王府井", "隆福寺", "前门大街", "北京中轴线", "中国国家博物馆")

    def fetch_history(self, date_from, date_to, *, max_pages):
        items = {item["url"]: item for item in self.fetch(date_from, date_to)}
        search_path = urllib.parse.urlsplit(self._search_url)
        for term in self._search_terms:
            params = {"op": "adv", "isall": "0", "contentKey": term, "sort": "date",
                      "dateFrom": date_from or "", "dateEnd": date_to or ""}
            for number in range(1, max_pages + 1):
                if net.request_cancelled():
                    return list(items.values())
                url = f"{self._search_url}?{urllib.parse.urlencode(params)}"
                page = net.fetch_page_decoded(url, "utf-8", retries=0)
                if page is None:
                    break
                next_page = None
                for anchor in page.css("a[href]"):
                    href = _abs(url, anchor.attrib["href"])
                    path = urllib.parse.urlsplit(href)
                    if path.netloc == search_path.netloc and path.path == search_path.path:
                        query = urllib.parse.parse_qs(path.query)
                        offset = query.get("pager.offset", [""])[0]
                        if query.get("pageNo") == [str(number + 1)] and offset.isdecimal():
                            next_page = {"pageNo": str(number + 1), "pager.offset": offset}
                        continue
                    if (path.scheme != "https" or not path.netloc.endswith(".cyol.com")
                            or not self._search_article.fullmatch(path.path)):
                        continue
                    headline, _, publisher = net.clean_text(anchor.get_all_text()).rpartition(" - ")
                    day, stamp = parse_date_from_url(href)
                    if (not _clean_title(headline) or publisher not in {"中青在线", "中国青年报"} or not day
                            or (date_from and day < date_from) or (date_to and day > date_to)):
                        continue
                    items.setdefault(href, _mk(href, headline, publisher, day, stamp, source_key=self.key))
                if not next_page:
                    break
                params.update(next_page)
        return list(items.values())


class YouthCn(ListSource):
    """中国青年网（GBK 编码）。"""
    key = "youth"
    media = "中国青年网"
    pages = ["https://www.youth.cn/"]
    domain = "youth.cn"
    encoding = "gb18030"


class CeCn(ListSource):
    """中国经济网（经济日报）。"""
    key = "ce"
    media = "中国经济网"
    pages = ["http://www.ce.cn/"]
    domain = "ce.cn"

    def fetch_history(self, date_from, date_to, *, max_pages):
        archive = "http://www.ce.cn/2021sy/gd/index.shtml"
        return self._fetch_linked_pages([archive, *self.pages], date_from, date_to, max_pages, _trs_archive_path,
                                        declared_count=_trs_archive_count)


class Stdaily(ListSource):
    """中国科技网（科技日报）。"""
    key = "stdaily"
    media = "中国科技网"
    pages = ["https://www.stdaily.com/"]
    domain = "stdaily.com"

    def fetch_history(self, date_from, date_to, *, max_pages):
        archive = "https://www.stdaily.com/web/gdxw/node_324.html"
        return self._fetch_linked_pages([archive, *self.pages], date_from, date_to, max_pages, _news_node_path)


class Liaowang(ListSource):
    """瞭望（新华社刊物）。"""
    key = "lw"
    media = "瞭望"
    pages = ["http://lw.xinhuanet.com/"]
    domain = "lw.xinhuanet.com"
    art = re.compile(r"/(?:20\d{6}/[0-9a-f]{32}/c\.html|"
                     r"20\d{2}-\d{2}/\d{2}/c_\d+\.html?)(?:[?#]|$)")
    min_title_length = 4


class Banyuetan(ListSource):
    """半月谈。"""
    key = "banyuetan"
    media = "半月谈"
    pages = ["http://www.banyuetan.org/"]
    domain = "banyuetan.org"


class Rmzxb(ListSource):
    """人民政协网（人民政协报）。"""
    key = "rmzxb"
    media = "人民政协网"
    pages = ["https://www.rmzxw.com.cn/"]
    domain = "rmzxw.com.cn"
    extra_domains = ("rmzxb.com.cn",)


class ChinaCom(ListSource):
    """中国网（国务院新闻办公室对外门户）。"""
    key = "chinacom"
    media = "中国网"
    pages = ["http://www.china.com.cn/"]
    domain = "china.com.cn"

    def fetch_history(self, date_from, date_to, *, max_pages):
        archive = "http://news.china.com.cn/node_7247300.htm"
        return self._fetch_linked_pages([archive, *self.pages], date_from, date_to, max_pages, _news_node_path)


class Haiwainet(ListSource):
    """海外网（人民日报海外版）。"""
    key = "haiwainet"
    media = "海外网"
    pages = ["http://www.haiwainet.cn/"]
    domain = "haiwainet.cn"


class Qstheory(ListSource):
    """求是网（求是杂志）。"""
    key = "qstheory"
    media = "求是网"
    pages = ["http://www.qstheory.cn/"]
    domain = "qstheory.cn"


class LegalDaily(ListSource):
    """法治日报：使用原站公开索引，只收录文章详情链接。"""
    key = "legaldaily"
    media = "法治日报"
    pages = ["http://www.legaldaily.com.cn/"]
    domain = "legaldaily.com.cn"
    art = re.compile(r"/content/\d{4}-\d{2}/\d{2}/content_\d+\.html?(?:[?#]|$)")
    backfill_mode = "按日期回溯"

    def fetch_history(self, date_from, date_to, *, max_pages):
        items = self.fetch(date_from, date_to)
        for url, title, day, edition in legal_history.fetch_issues(date_from, date_to):
            items.append(_mk(url, title, self.media, day, day, source_key=self.key, edition=edition))
        return items


class Jkb(ListSource):
    """健康报网（健康报）。"""
    key = "jkb"
    media = "健康报网"
    pages = ["http://www.jkb.com.cn/"]
    domain = "jkb.com.cn"


class Ynet(ListSource):
    """北青网（北京青年报）。"""
    key = "ynet"
    media = "北青网"
    pages = ["https://www.ynet.com/"]
    domain = "ynet.com"


class BeijingYouthApp:
    """北京青年报客户端网页版公开频道，以新闻 ID 与北青网、数字报区分。"""
    key = "beijing_youth_app"
    media = "北京青年报客户端"
    channels = (68, 20, 3, 99)  # 北京、教育、文娱、人文

    def fetch(self, date_from=None, date_to=None):
        return self.fetch_history(date_from, date_to, max_pages=2)

    def fetch_history(self, date_from, date_to, *, max_pages):
        items = {}
        for channel in self.channels:
            cursor = 0
            for page_no in range(1, max_pages + 1):
                if net.request_cancelled():
                    return list(items.values())
                url = (f"https://app.bjtitle.com/pc/list.php?channel={channel}"
                       f"&opt=getdata&begin={cursor}&page={page_no}")
                payload = net.fetch_json_page(url)
                if payload is None:
                    break
                rows = payload.get("data") if isinstance(payload, dict) else None
                if not isinstance(rows, list):
                    net.record_request("北京青年报频道数据格式异常", replace_success=True)
                    break
                if not rows:
                    break
                days = []
                for row in rows:
                    raw_stamp = str(row.get("newsCTime") or "")
                    if not re.fullmatch(r"[0-9]{9,10}", raw_stamp):
                        continue
                    day, stamp = publication_time(datetime.fromtimestamp(int(raw_stamp), timezone.utc).isoformat())
                    days.append(day)
                    identifier = publication.youth_article_id(row.get("detailLink") or "")
                    title = _clean_title(row.get("newsTitle") or "")
                    if (not identifier or identifier != str(row.get("newsId")) or not title
                            or (date_from and day < date_from) or (date_to and day > date_to)):
                        continue
                    link = publication.youth_article_url(identifier)
                    item = _mk(link, title, self.media, day, stamp, row.get("content") or "", self.key)
                    item["publisher"] = net.clean_text(row.get("publisher") or "")
                    if not publication.excluded_publisher(item):
                        items.setdefault(link, item)
                following = str(rows[-1].get("newsCTime") or "")
                if (not following.isdigit() or int(following) == cursor
                        or (days and date_from and max(days) < date_from)):
                    break
                cursor = int(following)
        return list(items.values())


class BeijingGov(ListSource):
    """首都之窗（北京市人民政府门户网站）。"""
    key = "beijing_gov"
    media = "首都之窗"
    pages = ["https://www.beijing.gov.cn/ywdt/gqrd/", "https://www.beijing.gov.cn/"]
    domain = "beijing.gov.cn"

    def fetch_history(self, date_from, date_to, *, max_pages):
        archived = self._fetch_linked_pages(self.pages[:1], date_from, date_to, max_pages, _trs_archive_path,
                                            declared_count=_trs_archive_count)
        front = self._fetch_pages(self.pages[1:], date_from, date_to)
        return list({item["url"]: item for item in [*archived, *front]}.values())


class Ifeng(ListSource):
    """凤凰资讯文字频道。"""
    key = "ifeng"
    media = "凤凰网"
    pages = ["https://news.ifeng.com/"]
    domain = "news.ifeng.com"
    art = re.compile(r"/(?:c|a)/[A-Za-z0-9]+/?(?:[?#]|$)")


class Jiemian(ListSource):
    """界面新闻。"""
    key = "jiemian"
    media = "界面新闻"
    pages = ["https://www.jiemian.com/"]
    domain = "jiemian.com"


def _tkww_archive_items(source, paper, date_from, date_to):
    items = source.fetch(date_from, date_to)
    seen = {item["url"] for item in items}
    for link, title, day, publisher in tkww_history.fetch_issues(paper, date_from, date_to):
        if link in seen:
            continue
        item = _mk(link, title, publisher, day, day, source_key=source.key)
        item["check_lead_relevance"] = True
        items.append(item)
        seen.add(link)
    return items


class Takungpao(ListSource):
    """大公网（香港大公报，已迁移至 tkww.hk）。"""
    key = "takungpao"
    media = "大公网"
    pages = ["https://www.tkww.hk/"]
    domain = "tkww.hk"
    backfill_mode = "按日期回溯"

    def fetch_history(self, date_from, date_to, *, max_pages):
        return _tkww_archive_items(self, "tkp", date_from, date_to)
    art = re.compile(r"tkww\.hk/a/\d{6}/\d{2}/AP[0-9a-f]+\.html")


class Wenweipo(ListSource):
    """文汇网（香港文汇报）。"""
    key = "wenweipo"
    media = "文汇网"
    pages = ["https://www.wenweipo.com/"]
    domain = "wenweipo.com"
    backfill_mode = "按日期回溯"

    def fetch_history(self, date_from, date_to, *, max_pages):
        return _tkww_archive_items(self, "wwp", date_from, date_to)


class NetEase(ListSource):
    """网易新闻：总站 + 北京频道（区级稿更常出现在地方频道）。"""
    key = "163"
    media = "网易"
    pages = ["https://www.163.com/", "https://bj.news.163.com/"]
    domain = "163.com"
    art = re.compile(r"163\.com/[a-z]+/(?:dy/)?article/[0-9A-Z]+\.html")


class Sohu(ListSource):
    """搜狐新闻。"""
    key = "sohu"
    media = "搜狐"
    pages = ["https://www.sohu.com/"]
    domain = "sohu.com"
    art = re.compile(r"sohu\.com/a/\d+")


class Nbd(ListSource):
    """每日经济新闻。"""
    key = "nbd"
    media = "每日经济新闻"
    pages = ["https://www.nbd.com.cn/"]
    domain = "nbd.com.cn"


class Rmlt(ListSource):
    """人民论坛网（人民论坛杂志）。"""
    key = "rmlt"
    media = "人民论坛网"
    pages = ["http://www.rmlt.com.cn/"]
    domain = "rmlt.com.cn"


class Crntt(ListSource):
    """中评网（中国评论通讯社）。"""
    key = "crntt"
    media = "中评网"
    pages = ["https://www.crntt.com/"]
    domain = "crntt.com"


class Cpd(ListSource):
    """中国警察网（人民公安报）。"""
    key = "cpd"
    media = "中国警察网"
    pages = ["http://www.cpd.com.cn/"]
    domain = "cpd.com.cn"


class K618(ListSource):
    """未来网（共青团中央网络影视中心）。"""
    key = "k618"
    media = "未来网"
    pages = ["https://www.k618.cn/"]
    domain = "k618.cn"


class CpcPeople(ListSource):
    """中国共产党新闻网（人民网承办）。"""
    key = "cpc_people"
    media = "中国共产党新闻网"
    pages = ["http://cpc.people.com.cn/"]
    domain = "cpc.people.com.cn"

    def fetch_history(self, date_from, date_to, *, max_pages):
        archive = "http://cpc.people.com.cn/GB/87228/index.html"
        archived = self._fetch_linked_pages([archive], date_from, date_to, max_pages, _people_archive_path)
        return list({item["url"]: item for item in [*archived, *self.fetch(date_from, date_to)]}.values())


class Hkcd(ListSource):
    """香港商报。"""
    key = "hkcd"
    media = "香港商报"
    pages = ["https://www.hkcd.com/"]
    domain = "hkcd.com"


class Cnwomen(ListSource):
    """中国妇女网（中国妇女报）。"""
    key = "cnwomen"
    media = "中国妇女网"
    pages = ["http://www.cnwomen.com.cn/"]
    domain = "cnwomen.com.cn"


class Stcn(ListSource):
    """证券时报网。"""
    key = "stcn"
    media = "证券时报网"
    pages = ["https://www.stcn.com/"]
    domain = "stcn.com"


class Eastmoney(ListSource):
    """东方财富网。"""
    key = "eastmoney"
    media = "东方财富网"
    pages = ["https://finance.eastmoney.com/"]
    domain = "eastmoney.com"


class Ctnews(ListSource):
    """中国旅游新闻网的国内动态、文化和入境游报道。"""
    key = "ctnews"
    media = "文旅中国"
    pages = ["https://www.ctnews.com.cn/dongtai/node_1824.html",
             "https://www.ctnews.com.cn/jujiao/node_1823.html",
             "https://www.ctnews.com.cn/wenhua/node_1827.html",
             "https://www.ctnews.com.cn/huanqiu/node_1833.html",
             "https://www.ctnews.com.cn/"]
    domain = "ctnews.com.cn"
    art = re.compile(r"ctnews\.com\.cn/[a-z]+/(?:m/)?content/20\d{2}-\d{2}/"
                     r"\d{2}/content_\d+\.html?(?:[?#]|$)")

    def fetch_history(self, date_from, date_to, *, max_pages):
        return self._fetch_linked_pages(self.pages, date_from, date_to, max_pages, _news_node_path)


class GovCn(ListSource):
    """中国政府网（国务院）。"""
    key = "gov_cn"
    media = "中国政府网"
    pages = ["https://www.gov.cn/"]
    domain = "gov.cn"
    art = re.compile(r"gov\.cn/(?:yaowen|zhengce|gongbao|xinwen)/.+"
                     r"content_\d+\.htm")


class Bjd(ListSource):
    """京报网（北京日报）。"""
    key = "bjd"
    media = "京报网"
    pages = ["https://www.bjd.com.cn/jbw/news/", "https://www.bjd.com.cn/"]
    domain = "bjd.com.cn"
    archive_search = "https://s.bjd.com.cn/api/search/get"
    backfill_mode = "站内检索"
    archive_queries = ("东城区", "隆福寺", "前门大街", "王府井")
    archive_article = re.compile(r"/(?:web)?20\d{2}/\d{2}/\d{2}/\d+\.shtml")

    def fetch_history(self, date_from, date_to, *, max_pages):
        """京报网公开站内检索按页提供稿件与发布日期。"""
        items = {item["url"]: item for item in self.fetch(date_from, date_to)}
        for keyword in self.archive_queries:
            for number in range(1, max_pages + 1):
                if net.request_cancelled():
                    return list(items.values())
                payload = net.get_json(self.archive_search, params={
                    "keyboard": keyword, "page": number, "soucre": "bjd",
                })
                if payload is None:
                    return list(items.values())
                data = payload.get("data") if isinstance(payload, dict) else None
                rows = data.get("data") if isinstance(data, dict) else None
                if not isinstance(rows, list) or payload.get("code") != 200:
                    net.record_request("京报网公开检索未返回稿件列表", replace_success=True)
                    return list(items.values())
                days = []
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    day, stamp = publication_time(row.get("issue_time"))
                    days.append(day)
                    if not day or (date_from and day < date_from) or (date_to and day > date_to):
                        continue
                    link = _abs("https://news.bjd.com.cn/", row.get("title_url") or "")
                    parsed = urllib.parse.urlsplit(link)
                    if (row.get("source_type") != "jbw" or parsed.netloc != "news.bjd.com.cn"
                            or parsed.scheme not in ("http", "https")
                            or not self.archive_article.fullmatch(parsed.path)):
                        continue
                    title = _clean_title(re.sub(r"<[^>]+>", "", row.get("title") or ""))
                    if not title:
                        continue
                    summary = re.sub(r"<[^>]+>", "", row.get("smalltext") or "")
                    item = _mk(link, title, self.media, day, stamp, summary, self.key)
                    item["publisher"] = net.clean_text(row.get("befrom") or "")
                    item["check_lead_relevance"] = True
                    if not publication.excluded_publisher(item):
                        items.setdefault(link, item)
                if not rows or (date_from and all(day and day < date_from for day in days)):
                    break
        return list(items.values())


class BeijingDailyApp(ListSource):
    """北京日报客户端公开网页，包含媒体自采和北京号发布的内容。"""

    key = "bjd_app"
    media = "北京日报客户端"
    pages = ["https://www.bjd.com.cn/app/bbdg/chengshi/", "https://www.bjd.com.cn/app/"]
    domain = "bjd.com.cn"
    art = re.compile(r"/content/(?:[0-9a-f]{24}/)?s[0-9a-f]{24}\.html$", re.I)
    web_art = re.compile(r"/(?:web)?20\d{2}/\d{2}/\d{2}/\d+\.shtml$")
    # 北京日报桌面官网的城事、文娱、京味栏目所用的逐页公开列表。
    columns = ("5b1a1310e4b03aa54d764015", "5b21d73be4b02439500383f1", "5b21da4ee4b0243950038412")

    def _url_ok(self, url):
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme not in ("http", "https"):
            return False
        return ((publication.platform_channel(url) == self.media and bool(self.art.fullmatch(parsed.path)))
                or (parsed.hostname == "news.bjd.com.cn" and bool(self.web_art.fullmatch(parsed.path))))

    def fetch(self, date_from=None, date_to=None):
        return self.fetch_history(date_from, date_to, max_pages=3)

    def _column_rows(self, column, page_no):
        url = f"https://xinwen.bjd.com.cn/columns/{column}/pages/{page_no}/mini/stories.json"
        page = net.fetch_page(url, retries=0)
        if page is None:
            return []
        try:
            raw = page.body
            payload = json.loads(net.decode_any(raw) if isinstance(raw, bytes) else raw)
            data = payload["data"]
            if payload["code"] == 0 and data["uuid"] == column and isinstance(data["storyList"], list):
                return data["storyList"]
        except (KeyError, TypeError, ValueError):
            pass
        net.record_request(f"北京日报栏目数据格式异常：{url}", replace_success=True)
        return []

    def fetch_history(self, date_from, date_to, *, max_pages):
        items = {}
        excluded_links = set()
        for column in self.columns:
            for page_no in range(max_pages):
                if net.request_cancelled():
                    return list(items.values())
                rows = self._column_rows(column, page_no)
                if not rows:
                    break
                days = []
                for row in rows:
                    if not isinstance(row, dict) or row.get("storyType") not in {"COMPO", "VIDEO"}:
                        continue
                    day, stamp = publication_time(row.get("publishTime"))
                    if day:
                        days.append(day)
                    link = row.get("url") or ""
                    title = _clean_title(row.get("title") or "")
                    if (not day or not title or not self._url_ok(link) or not publication.platform_channel(link)
                            or (date_from and day < date_from) or (date_to and day > date_to)):
                        continue
                    account = row.get("mpsPublisher") or {}
                    publisher = net.clean_text(account.get("name") or row.get("source") or "")
                    item = _mk(link, title, self.media, day, stamp, source_key=self.key)
                    item["publisher"] = publisher
                    if row.get("source") == "北京号":
                        item["media"] += "（北京号）"
                    if publication.excluded_publisher(item):
                        excluded_links.add(link)
                    else:
                        items.setdefault(link, item)
                if date_from and days and max(days) < date_from:
                    break
        indexed = {(db.normalize_title(item["title"]), item["pub_date"]) for item in items.values()}
        for item in super().fetch(date_from, date_to):
            if not publication.platform_channel(item["url"]):
                if (db.normalize_title(item["title"]), item["pub_date"]) in indexed:
                    continue
                item["media"] = "京报网"
            items.setdefault(item["url"], item)
        return [item for link, item in items.items() if link not in excluded_links]


class BeijingTime(ListSource):
    """采集北京时间首页和电视栏目的公开「精彩片段」「资讯」。"""

    key = "btime"
    media = "北京时间"
    pages = ["https://www.btime.com/btv/btvxw_dsyg",
             "https://www.btime.com/btv/btvxw_bjnz",
             "https://www.btime.com/"]
    domain = "btime.com"
    _column = re.compile(r"\bcolumnData\s*:\s*(?=\{)")

    def _url_ok(self, url):
        parsed = urllib.parse.urlsplit(url)
        prefix = "/item/" if parsed.hostname == "m.btime.com" else "/"
        return (parsed.scheme in ("http", "https") and publication.platform_channel(url) == self.media
                and bool(re.fullmatch(prefix + r"[0-9a-z]{20,32}/?", parsed.path)))

    def _column_lists(self, page):
        for script in page.css("script:not([src])"):
            raw = script.text or ""
            if match := self._column.search(raw):
                try:
                    data, _ = json.JSONDecoder().raw_decode(raw, match.end())
                except ValueError:
                    continue
                for key in ("jcpd", "zx"):
                    value = data.get(key)
                    if isinstance(value, str) and re.fullmatch(r"(?:btv|news)_[a-z0-9_]{10,80}", value):
                        yield value
                return

    def fetch(self, date_from=None, date_to=None):
        return self._fetch_columns(date_from, date_to, max_pages=1)

    def fetch_history(self, date_from, date_to, *, max_pages):
        return self._fetch_columns(date_from, date_to, max_pages=max_pages)

    def _fetch_columns(self, date_from, date_to, *, max_pages):
        items = {}
        for channel in self.pages[:-1]:
            if net.request_cancelled():
                return list(items.values())
            page = net.fetch_page(channel, retries=0)
            if page is None:
                continue
            for list_id in self._column_lists(page):
                for number in range(1, max_pages + 1):
                    if net.request_cancelled():
                        return list(items.values())
                    query = urllib.parse.urlencode({"list_id": list_id, "refresh": number, "count": 20,
                                                    "expands": "pageinfo"})
                    payload = net.fetch_json_page(f"https://pc.api.btime.com/btimeweb/infoFlow?{query}")
                    if payload is None:
                        break
                    data = payload.get("data") if isinstance(payload, dict) else None
                    rows = data.get("list") if isinstance(data, dict) else None
                    if not isinstance(rows, list) or payload.get("errno") != 0:
                        net.record_request("北京时间栏目未返回预期的片段列表", replace_success=True)
                        break
                    if data.get("page_curret") is not None and str(data["page_curret"]) != str(number):
                        net.record_request("北京时间栏目未返回请求页码", replace_success=True)
                        break
                    if not rows:
                        break
                    days = []
                    for row in rows:
                        info = row.get("data") or {}
                        title = _clean_title(info.get("title") or "")
                        day, stamp = publication_time(info.get("pdate_ymdhis"))
                        if day:
                            days.append(day)
                        link, identifier = row.get("url") or "", row.get("gid") or ""
                        if (row.get("is_ad") or not title or not day or not self._url_ok(link)
                                or urllib.parse.urlsplit(link).path.rstrip("/").rsplit("/", 1)[-1] != identifier
                                or (date_from and day < date_from) or (date_to and day > date_to)):
                            continue
                        item = _mk(link, title, self.media, day, stamp, info.get("summary") or "", self.key)
                        item["publisher"] = net.clean_text(info.get("source") or "")
                        if not publication.excluded_publisher(item):
                            items.setdefault(link, item)
                    total_pages = str(data.get("page_total", ""))
                    if ((total_pages.isdecimal() and number >= int(total_pages))
                            or (date_from and days and max(days) < date_from)):
                        break
        fallback = self.pages[-1:] if items else self.pages
        for item in self._fetch_pages(fallback, date_from, date_to):
            items.setdefault(item["url"], item)
        return list(items.values())


class BeijingUnionNews:
    """北京工会新闻客户端的公开栏目，包含劳动午报社发稿。"""

    key = "beijing_union"
    media = "北京工会新闻客户端"
    pages = ("https://bjgh.bjszghrmtzx.com/tradeUnion", "https://bjgh.bjszghrmtzx.com/shenghuo")
    _stories = re.compile(r"\bvar\s+story\s*=\s*(?=\[)")

    def fetch(self, date_from=None, date_to=None):
        items = {}
        for url in self.pages:
            if net.request_cancelled():
                break
            page = net.fetch_page(url, retries=0)
            if page is None:
                continue
            for script in page.css("script:not([src])"):
                raw = script.text or ""
                if match := self._stories.search(raw):
                    try:
                        rows, _ = json.JSONDecoder().raw_decode(raw, match.end())
                    except ValueError:
                        continue
                    break
            else:
                net.record_request(f"北京工会公开栏目未识别到稿件列表：{url}", replace_success=True)
                continue
            for row in rows:
                if not isinstance(row, dict):
                    continue
                link = _abs(url, row.get("url") or "")
                title = _clean_title(row.get("title") or "")
                day, stamp = publication_time(row.get("publishTime"))
                if (not title or not day or not publication.is_union_news_url(link)
                        or (date_from and day < date_from) or (date_to and day > date_to)):
                    continue
                account = row.get("mpsPublisher") or {}
                publisher = net.clean_text(account.get("name") or row.get("source") or "")
                summary = row.get("summary") or ""
                if not summary and isinstance(row.get("content"), str) and row["content"].strip():
                    summary = Selector(content=f'<article>{row["content"]}</article>').get_all_text(separator=" ")[:600]
                item = _mk(link, title, self.media, day, stamp, summary, self.key)
                item["publisher"] = publisher
                if not publication.excluded_publisher(item):
                    items.setdefault(link, item)
        return list(items.values())


class BeijingStudy:
    """从北京学习平台公开首页发现学习强国文章。"""

    key = "beijing_study"
    media = "学习强国"

    def fetch(self, date_from=None, date_to=None):
        # 首页未列出发稿时间。读取逐篇数据后按实际日期筛选。
        return [_mk(url, title, self.media, source_key=self.key)
                for url, title in xuexi.beijing_articles(date_from)]


class BeijingCultureNews(ListSource):
    """北京市文化和旅游局新闻中心。"""

    key = "beijing_culture"
    media = "北京市文化和旅游局"
    pages = ["https://whlyj.beijing.gov.cn/zwgk/xwzx/hycz/",
             "https://whlyj.beijing.gov.cn/zwgk/xwzx/gzdt/"]
    domain = "whlyj.beijing.gov.cn"
    art = re.compile(r"/zwgk/xwzx/(?:hycz|gzdt)/20\d{4}/t20\d{6}_\d+\.html$")

    def fetch_history(self, date_from, date_to, *, max_pages):
        return self._fetch_linked_pages(self.pages, date_from, date_to, max_pages, _trs_archive_path,
                                        declared_count=_trs_archive_count)


class BeijingBusinessNews(ListSource):
    """北京商报的旅游与餐饮频道。"""

    key = "beijing_business"
    media = "北京商报"
    pages = ["https://www.bbtnews.com.cn/chuizhipd/chanjingzx/lvyoupd/",
             "https://www.bbtnews.com.cn/chuizhipd/shangyexinwenzhongxi/canyinpd/"]
    domain = "bbtnews.com.cn"
    art = re.compile(r"/20\d{2}/\d{4}/\d+\.shtml$")
    https_articles = True

    def fetch_history(self, date_from, date_to, *, max_pages):
        return self._fetch_linked_pages(self.pages, date_from, date_to, max_pages,
                                        lambda path, number: f"{path}{number}.shtml")


class Jj21(ListSource):
    """21财经（21世纪经济报道）。"""
    key = "21jingji"
    media = "21财经"
    pages = ["https://www.21jingji.com/"]
    domain = "21jingji.com"


class Cqn(ListSource):
    """中国质量新闻网（中国质量报）。"""
    key = "cqn"
    media = "中国质量新闻网"
    pages = ["http://www.cqn.com.cn/"]
    domain = "cqn.com.cn"


# =========================================================
# D. 电子报型数据源（纸媒版面，按日期可回溯）
# =========================================================
# 入口均经搜索验证（2026-10）：
#   京报集团数字报  bjrbdzb.bjd.com.cn/bjrb  北京日报
#                   bjrbdzb.bjd.com.cn/bjwb  北京晚报
#                   bqbdzb.bjd.com.cn/bjqn  北京青年报
#     版面页 URL：/mobile/{年}/{YYYYMMDD}/{YYYYMMDD}_m.html（含全部版面与
#     文章列表，静态 HTML；需带 Referer，否则 403）
#   人民日报电子版  paper.people.com.cn/rmrb/pc/layout/{YYYYMM}/{DD}/node_NN.html
#   光明日报电子版  epaper.gmw.cn/gmrb/html/layout/{YYYYMM}/{DD}/node_NN.html
#     （休刊日返回“该日无报纸”提示页，自动跳过）
#   北晚在线        takefoto.cn（北京晚报官网，文章 URL 自带日期）
# 上述电子报均按日期组织 URL，search() 支持任意日期区间的历史补爬。

_ANCHOR_RE = re.compile(r'<a\b[^>]*?href="([^"]+)"[^>]*>(.*?)</a>',
                        re.S | re.I)
_EDITION_RE = re.compile(r"content_(20\d{6})_\d{3}_\d+\.htm", re.I)

# 京报系数字报结构：
#   <div class="nav-panel-heading" pdf_href="...">第2版 要闻时事</div>
#     <ul><li><a data-href="./20261024_002/content_20261024_002_1.htm">标题</a>
# 版面为 div（非锚点），文章锚点用 data-href 属性。
_BJD_SECTION_RE = re.compile(
    r'<div\s+class="nav-panel-heading"[^>]*>\s*(第\d+版[^<]*)</div>(.*?)(?=<div\s+class="nav-panel-heading"|<div\s+class="elec|$)',
    re.S)

# 版面名含以下关键词时，抓正文页做摘要预览（东城区常出现在正文而非标题）
_BJD_PREVIEW_PAGES = ("北京", "要闻", "头版", "民生", "都市", "社会", "文化",
                      "经济", "时政", "生活")
_BJD_PREVIEW_LIMIT = 12  # 单个版面组最多预览的文章数（控制请求量）


class BjdEpaperSource:
    """京报集团数字报（北京日报/北京晚报/北京青年报）。

    单页即整份报纸：版面块（nav-panel-heading div，"第N版 版名"）内为
    该版文章列表（data-href 锚点）。摘要写入版面信息；北京本地版面
    的文章额外抓正文页取首段作摘要预览（东城区常出现在正文首段，
    仅靠标题会漏报）。同一日期版面进程内缓存（报纸内容不变），
    空结果不缓存（等待当日版上线后自动重试）。
    """

    _cache = {}  # (key, ymd) → items

    def __init__(self, key, host, paper, media):
        self.key = key
        self.media = media
        self._host = host
        self._paper = paper

    def _edition_url(self, d):
        return (f"https://{self._host}/{self._paper}/mobile/"
                f"{d:%Y}/{d:%Y%m%d}/{d:%Y%m%d}_m.html")

    def _body_preview(self, art_url):
        """抓正文页，返回首段文本（约 160 字）；失败返回空。"""
        html, _ = net.fetch_page_with_referer(art_url, retries=1)
        if not html:
            return ""
        text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html, flags=re.S)
        text = re.sub(r"<[^>]+>", " ", text)
        text = text.replace("&nbsp;", " ").replace("&amp;", "&")
        text = net.clean_text(text)
        # 正文起点：报头署名区“媒体名 | 2026年10月24日”之后
        m = re.search(rf"{self.media}\s*[|｜]\s*20\d{{2}}年", text)
        if m:
            seg = text[m.end():m.end() + 260]
        else:
            seg = text[100:360]
        return seg[:160]

    def _edition(self, d):
        ck = (self.key, d.strftime("%Y%m%d"))
        if ck in BjdEpaperSource._cache:
            return BjdEpaperSource._cache[ck]
        before = net.request_error_count()
        url = self._edition_url(d)
        html, _ = net.fetch_page_with_referer(
            url, edition_may_be_absent=self._paper == "bjqn" and d.weekday() >= 5)
        if not html or len(html) < 2000:
            return []  # 当日版未上线/休刊：不缓存，下周期重试
        date_s = d.strftime("%Y-%m-%d")
        items, seen = [], set()
        previews = 0
        for sec in _BJD_SECTION_RE.finditer(html):
            page_name = net.clean_text(sec.group(1))
            block = sec.group(2)
            for m in _ANCHOR_RE.finditer(block):
                href, inner = m.group(1), re.sub(r"<[^>]+>", " ", m.group(2))
                title = _clean_title(net.clean_text(inner))
                if not title or not _EDITION_RE.search(href):
                    continue
                art_url = _abs(url, href)
                if art_url in seen:
                    continue
                seen.add(art_url)
                summary = ""
                if (previews < _BJD_PREVIEW_LIMIT
                        and any(k in page_name for k in _BJD_PREVIEW_PAGES)):
                    previews += 1
                    summary = self._body_preview(art_url)
                items.append(_mk(art_url, title, self.media, date_s, date_s,
                                 summary, self.key, edition=page_name))
        if items and not net.request_cancelled() and net.request_error_count() == before:
            BjdEpaperSource._cache[ck] = items
        return items

    def fetch(self, date_from=None, date_to=None):
        """常态监听：取今、昨两天版面（当日版未上线/休刊自动回退）。"""
        out = []
        for off in (0, 1):
            d = datetime.now() - timedelta(days=off)
            for it in self._edition(d):
                if date_from and it["pub_date"] < date_from:
                    continue
                if date_to and it["pub_date"] > date_to:
                    continue
                out.append(it)
        return out

    def search(self, date_from=None, date_to=None, max_days=None):
        """按日期区间回溯版面（历史补爬，默认最多 180 天）。"""
        max_days = max_days or config.EPAPER_MAX_BACKFILL_DAYS
        if not date_from:
            return self.fetch()
        d0 = datetime.strptime(date_from, "%Y-%m-%d")
        d1 = datetime.strptime(date_to or datetime.now().strftime("%Y-%m-%d"),
                               "%Y-%m-%d")
        d0 = max(d0, d1 - timedelta(days=max_days - 1))
        out, seen = [], set()
        while d0 <= d1 and not net.request_cancelled():
            for it in self._edition(d0):
                if it["url"] not in seen:
                    seen.add(it["url"])
                    out.append(it)
            d0 += timedelta(days=1)
        return out


class _NodeEpaperSource:
    """“版面导航型”电子报基类（人民日报/光明日报）。

    版面页 node_NN.html 含版面导航（第N版：版名）与该版文章列表；
    抓取 node_01 解析出全部版面导航后逐版抓取。
    """

    key = ""
    media = ""
    node_tpl = ""    # 版面页模板，如 "https://.../node_{nn}.html"（nn 零填充位数按站点）
    pad = 2
    art_re = None    # 文章链接正则

    def _node_url(self, d, nn):
        return self.node_tpl.format(
            ymd=d.strftime("%Y%m%d"), y=d.strftime("%Y"),
            m=d.strftime("%m"), dd=d.strftime("%d"), nn=str(nn).zfill(self.pad))

    def _node(self, d, nn):
        """抓取单个版面页，返回 (文章列表, 版面名, 全部版面号列表)。"""
        url = self._node_url(d, nn)
        html, _ = net.fetch_page_with_referer(url)
        if not html:
            return [], "", []
        if "无报纸" in html or "404" in html[:600]:
            return [], "", []
        date_s = d.strftime("%Y-%m-%d")
        items = []
        # 版面导航锚点：href=node_NN.html，文本两种格式——
        # 人民日报“06版：文化遗产”、光明日报“第01版：头版”
        navs = {}
        for m in _ANCHOR_RE.finditer(html):
            href, inner = m.group(1), re.sub(r"<[^>]+>", " ", m.group(2))
            text = net.clean_text(inner)
            nm = re.match(r"第?(\d{1,3})版[:：]?\s*(.{0,20})", text or "")
            if nm and re.search(r"node_?\d*\.html?$", href.strip()):
                navs.setdefault(int(nm.group(1)), net.clean_text(nm.group(2)))
        # 文章锚
        for m in _ANCHOR_RE.finditer(html):
            href, inner = m.group(1), re.sub(r"<[^>]+>", " ", m.group(2))
            text = net.clean_text(inner)
            if not text:
                continue
            if not self.art_re or not self.art_re.search(href):
                continue
            art_url = _abs(url, href)
            title = _clean_title(text)
            if not title:
                continue
            items.append(_mk(art_url, title, self.media, date_s, date_s,
                             "", self.key))
        page_name = navs.get(nn, "")
        for it in items:
            it["edition"] = f"第{nn:02d}版·{page_name}" if page_name else f"第{nn:02d}版"
        return items, page_name, sorted(navs.keys())

    _cache = {}  # (key, date) → items，同日版面当日不变，进程内缓存

    def _edition(self, d):
        ck = (self.key, d.strftime("%Y%m%d"))
        if ck in _NodeEpaperSource._cache:
            return _NodeEpaperSource._cache[ck]
        before = net.request_error_count()
        items, _, navs = self._node(d, 1)
        all_items = list(items)
        for nn in navs:
            if nn == 1:
                continue
            its, _, _ = self._node(d, nn)
            all_items.extend(its)
        # 去重（导航页可能在多个版面页重复出现）
        seen, uniq = set(), []
        for it in all_items:
            if it["url"] not in seen:
                seen.add(it["url"])
                uniq.append(it)
        # 历史日期（含休刊）直接缓存；当日版未上线不缓存，下周期重试
        if (not net.request_cancelled() and net.request_error_count() == before
                and (uniq or d.date() < datetime.now().date())):
            _NodeEpaperSource._cache[ck] = uniq
        return uniq

    def fetch(self, date_from=None, date_to=None):
        out = []
        for off in (0, 1):
            d = datetime.now() - timedelta(days=off)
            for it in self._edition(d):
                if date_from and it["pub_date"] < date_from:
                    continue
                if date_to and it["pub_date"] > date_to:
                    continue
                out.append(it)
        return out

    def search(self, date_from=None, date_to=None, max_days=None):
        max_days = max_days or config.EPAPER_MAX_BACKFILL_DAYS
        if not date_from:
            return self.fetch()
        d0 = datetime.strptime(date_from, "%Y-%m-%d")
        d1 = datetime.strptime(date_to or datetime.now().strftime("%Y-%m-%d"),
                               "%Y-%m-%d")
        d0 = max(d0, d1 - timedelta(days=max_days - 1))
        out = []
        while d0 <= d1 and not net.request_cancelled():
            out.extend(self._edition(d0))
            d0 += timedelta(days=1)
        return out


class PeopleEpaper(_NodeEpaperSource):
    """人民日报电子版（人民网数字报）。"""

    key = "epaper_rmrb"
    media = "人民日报"
    pad = 2
    art_re = re.compile(r"content_\d+\.html?")

    def _node_url(self, d, nn):
        return (f"https://paper.people.com.cn/rmrb/pc/layout/"
                f"{d:%Y%m}/{d:%d}/node_{nn:02d}.html")


class GmwEpaper(_NodeEpaperSource):
    """光明日报电子版。"""

    key = "epaper_gmrb"
    media = "光明日报"
    pad = 2
    art_re = re.compile(r"content_\d+\.html?")

    def _node_url(self, d, nn):
        return (f"https://epaper.gmw.cn/gmrb/html/layout/"
                f"{d:%Y%m}/{d:%d}/node_{nn:02d}.html")


class LaborEpaper:
    """从北京市总工会的《劳动午报》目录定位各期版面。"""

    key = "epaper_ldwb"
    media = "劳动午报"
    index = "https://www.bjzgh.org/hdhl/ldwb/index.html"
    host = "ldwb.workerbj.cn"
    node_path = re.compile(r"/content/(\d{4}-\d{2})/(\d{2})/node_\d+\.htm[l]?")
    article_path = re.compile(r"/content/(\d{4}-\d{2})/(\d{2})/content_\d+\.htm[l]?")
    _cache = {}

    def _issue_links(self, start, end):
        for index in range((config.EPAPER_MAX_BACKFILL_DAYS + 14) // 15):
            url = self.index if not index else self.index.replace("index.html", f"index_{index}.html")
            page = net.fetch_page(url, retries=0)
            if page is None:
                break
            issues = {}
            for anchor in page.css("a[href]"):
                issue = _abs(url, anchor.attrib["href"])
                if publication.hostname(issue) != self.host:
                    continue
                if match := self.node_path.fullmatch(urllib.parse.urlsplit(issue).path):
                    day = "-".join(match.groups())
                    issues.setdefault(day, issue)
            if not issues:
                net.record_request(f"目录中未识别到劳动午报版面：{url}")
                break
            yield from ((day, link) for day, link in sorted(issues.items(), reverse=True)
                        if start <= day <= end)
            if min(issues) <= start or net.request_cancelled():
                break

    def _edition(self, day, first_url):
        if (day, first_url) in self._cache:
            return self._cache[(day, first_url)]
        before = net.request_error_count()
        nodes = {first_url: ""}
        items = {}
        first_page = net.fetch_page(first_url, retries=0)
        if first_page is None:
            return []
        day_path = "/content/" + day[:7] + "/" + day[8:] + "/"
        for anchor in first_page.css("a[href]"):
            link = _abs(first_url, anchor.attrib["href"])
            parsed = urllib.parse.urlsplit(link)
            if (parsed.hostname == self.host and parsed.path.startswith(day_path)
                    and self.node_path.fullmatch(parsed.path)):
                label = net.clean_text(anchor.get_all_text())
                nodes[link] = label if publication.edition_number(label) is not None else nodes.get(link, "")
        for url, edition in nodes.items():
            if net.request_cancelled():
                break
            page = first_page if url == first_url else net.fetch_page(url, retries=0)
            if page is None:
                continue
            for anchor in page.css("a[href]"):
                link = _abs(url, anchor.attrib["href"])
                parsed = urllib.parse.urlsplit(link)
                if (parsed.hostname != self.host or not parsed.path.startswith(day_path)
                        or not self.article_path.fullmatch(parsed.path)):
                    continue
                title = _clean_title(anchor.get_all_text())
                if title:
                    key = (link, publication.edition_key(edition))
                    items.setdefault(key, _mk(link, title, self.media, day, day, "", self.key,
                                              edition=edition))
        if not items and not net.request_cancelled() and net.request_error_count() == before:
            title = net.clean_text(first_page.css("title::text").get() or "")
            reason = "劳动午报返回访问验证" if "验证" in title else "版面中未识别到劳动午报逐篇链接"
            net.record_request(f"{reason}：{first_url}")
        if items and not net.request_cancelled() and net.request_error_count() == before:
            self._cache[(day, first_url)] = list(items.values())
        return list(items.values())

    def search(self, date_from=None, date_to=None):
        today = datetime.now().date()
        start = date_from or (today - timedelta(days=1)).isoformat()
        end = date_to or today.isoformat()
        items = []
        for day, url in self._issue_links(start, end):
            if net.request_cancelled():
                break
            items.extend(self._edition(day, url))
        return items


class Takefoto(ListSource):
    """北晚在线（北京晚报官方网站）：北京频道文章流。"""

    key = "takefoto"
    media = "北晚在线"
    pages = ["https://www.takefoto.cn/beijing/"]
    domain = "takefoto.cn"
    art = re.compile(r"/news/20\d{2}/\d{2}/\d{2}/\d+\.shtml")


# ---------- 注册表 ----------
SEARCH_SOURCES = [CctvSearch(), ChinaDailySearch(), ThepaperSearch(), BaiduSearch(), ToutiaoSearch()]
LIST_SOURCES = [
    BeijingDailyApp(), BeijingTime(), BeijingUnionNews(), BeijingStudy(), BeijingYouthApp(), Bjnews(),
    PeopleRoot(), XinhuaRoot(),
    ChinanewsScroll(), Qianlong(), Cri(), ChinanewsBeijing(), BeijingCultureNews(), BeijingBusinessNews(),
    Gmw(), Cnr(), Workercn(), Cyol(), YouthCn(), CeCn(),
    Stdaily(), Liaowang(), Banyuetan(), Rmzxb(), ChinaCom(), Haiwainet(),
    Qstheory(), LegalDaily(), Jkb(), Ynet(), BeijingGov(), Ifeng(),
    Jiemian(), Takungpao(), Wenweipo(), NetEase(), Sohu(), Nbd(), Rmlt(),
    Crntt(), Cpd(), K618(), CpcPeople(), Hkcd(), Cnwomen(), Stcn(),
    Eastmoney(), MzyfzSource(), Ctnews(), GovCn(), Bjd(), Jj21(), Cqn(),
]
# 电子报源：常态监听走 fetch()（今昨两天版面），
# 历史补爬由 pipeline.backfill_report 按 search(date_from, date_to) 逐日回溯。
EPAPER_SOURCES = [
    BjdEpaperSource("epaper_bjrb", "bjrbdzb.bjd.com.cn", "bjrb", "北京日报"),
    BjdEpaperSource("epaper_bjwb", "bjrbdzb.bjd.com.cn", "bjwb", "北京晚报"),
    BjdEpaperSource("epaper_bjqn", "bqbdzb.bjd.com.cn", "bjqn", "北京青年报"),
    LaborEpaper(),
    PeopleEpaper(),
    GmwEpaper(),
    Takefoto(),
]
ALL_SOURCES = SEARCH_SOURCES + LIST_SOURCES + EPAPER_SOURCES
BODY_REQUIRED_SOURCE_KEYS = {"baidu", "toutiao", "ifeng", "legaldaily", "gov_cn"}

# 搜索型源（查询词本身即"东城区/北京东城"，甄别时视为可信源）
TRUSTED_SEARCH_KEYS = {s.key for s in SEARCH_SOURCES}

# 北京本地媒体（T3 关键词语境自动成立）
BEIJING_MEDIA_KEYS = {"people", "xinhua", "qianlong", "bjnews", "bjd_app", "btime", "beijing_union", "beijing_study",
                      "beijing_youth_app",
                      "ynet", "beijing_gov", "bjd", "chinanews",
                      "chinanews_bj", "beijing_culture", "beijing_business",
                      "epaper_bjrb", "epaper_bjwb", "epaper_bjqn", "epaper_ldwb",
                      "takefoto"}


# 检索/聚合源的展示媒体名（类上没有 media 属性）
_SEARCH_MEDIA = {
    "cctv": "央视网", "chinadaily": "中国日报", "thepaper": "澎湃新闻",
    "baidu": "百度资讯", "toutiao": "今日头条",
}


def source_catalog() -> list:
    """返回全部源的静态目录，供 GUI 展示（不发起网络请求）。"""
    catalog = []
    groups = (("search", SEARCH_SOURCES), ("list", LIST_SOURCES),
              ("epaper", EPAPER_SOURCES))
    for kind, srcs in groups:
        for src in srcs:
            media = (getattr(src, "default_media", "")
                     or getattr(src, "media", "")
                     or _SEARCH_MEDIA.get(src.key, src.key))
            catalog.append({"key": src.key, "media": media, "kind": kind})
    return catalog


def collect_source(src, date_from=None, date_to=None, should_stop=None,
                   *, max_pages=None):
    """Return candidate items and the outcome of this source invocation."""
    with net.source_requests(should_stop) as requests:
        try:
            if max_pages is not None and hasattr(src, "fetch_history"):
                items = src.fetch_history(date_from, date_to, max_pages=max_pages)
            elif hasattr(src, "search"):
                options = {"max_pages": max_pages} if max_pages is not None else {}
                items = src.search(date_from, date_to, **options)
            else:
                items = src.fetch(date_from, date_to)
        except Exception as exc:
            return [], {"count": 0, "error": f"{type(exc).__name__}: {exc}",
                        "partial": False}
    items = [item for item in items if not publication.excluded_publisher(item)]
    errors = requests["errors"]
    error = f"{len(errors)} 个请求失败，首个错误：{errors[0]}" if errors else ""
    return items, {"count": len(items), "error": error,
                   "partial": bool(errors and (requests["ok"] or items))}


def run_all(date_from=None, date_to=None, should_stop=None):
    """执行一轮抓取：返回 (候选条目列表, 每源统计 dict)。

    should_stop：可选回调，返回 True 时在进入下一个源前提前结束。
    """
    out, stats = [], {}
    for src in ALL_SOURCES:
        if should_stop and should_stop():
            break
        items, stats[src.key] = collect_source(src, date_from, date_to, should_stop)
        out.extend(items)
    return out, stats


def filter_dongcheng(items, *, include_body=False):
    """按东城区关键词甄别。返回 (命中列表, 命中统计)。"""
    hits = []
    per_source = {}
    for it in items:
        if publication.excluded_publisher(it):
            continue
        summary = it.get("summary", "")
        if include_body:
            summary = f"{summary} {it.get('content', '')}"
        ok, kw, level = is_dongcheng(it.get("title", ""), summary,
                                     it.get("source_key", ""),
                                     BEIJING_MEDIA_KEYS,
                                     trusted=it.get("trusted_search", True) and it.get("source_key", "")
                                     in TRUSTED_SEARCH_KEYS)
        if ok:
            it["keyword"] = kw
            it["match_level"] = level
            hits.append(it)
            per_source[it["source_key"]] = per_source.get(
                it["source_key"], 0) + 1
    return hits, per_source
