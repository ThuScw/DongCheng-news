# -*- coding: utf-8 -*-
"""发稿统计使用的发布者、渠道及纸报版次。"""
import re
import unicodedata
from urllib.parse import parse_qs, urlencode, urlsplit

from .keywords import STREETS


_DISTRICT_HOSTS = {"bjdch.gov.cn", "bjdcweb.bjnews.com.cn", "bjdcapi.bjnews.com.cn"}
# 区政府政务新媒体矩阵：https://www.bjdch.gov.cn/ztzl/rhfbpt/
_DISTRICT_ACCOUNTS = {
    "北京东城", "北京东城发布", "北京东城官方发布", "东城发布", "东城融媒",
    "东城融媒体中心", "北京市东城区融媒体中心", "东城区融媒体中心",
    "东城区人民政府网", "北京市东城区人民政府网", "东城区政府网",
    "北京东城融媒体中心", "东城政务",
    "北京东城市场监管", "北京东城文旅", "北京东城应急", "东城应急管理局",
    "东城人力社保", "东城生态环境", "东城司法", "健康伴您同行", "东城城事",
    "东城民政", "东城人社", "东城商务", "东城退役军人", "东城网格", "东城医保",
    "东城园林", "东城政务服务", "东城住建", "东城房管", "东教印象", "东体之声",
    "法治东城", "健康东城", "中关村东城园", "安定新韵", "朝阳门四he向阳",
    "崇外在线", "东城和平里", "东花市花伴儿", "花伴儿", "魅力南锣", "前门印迹",
    "微微景山", "幸福东直门", "掌上东四", "这里是东华", "永定门街道", "东城区永定门街道",
    "北京东城官方发布-百度", "北京东城官方发布-北京日报", "北京东城快手", "北京东城微视",
    "抖音七彩建国门", "抖音体街网虹", "北京东城抖音", "东教印象抖音", "北京东城-今日头条",
    "故宫以东的小城-今日头条", "故宫以东的小城", "快手体街网虹", "东城工会",
    "东城区通讯站", "北京市东城区通讯站", "北京东城工会",
} | set(STREETS)
_ACCOUNT_SUFFIX = re.compile(r"(?:官方网站|官方微信|微信公众号|微信号|公众号|官方账号|官微|客户端|官方发布|官方|app|号)$")
_DISTRICT_ORG = re.compile(
    r"^(?:北京市)?东城区(?:委.*|人民政府.*|政府.*|人大(?:常委会)?|政协|纪委监委|"
    r"人民(?:法院|检察院)|总工会|妇联|团委|(?:[\u4e00-\u9fff]{1,16})"
    r"(?:街道(?:办事处)?|局|委|中心|办公室|委员会))$"
)
# 只从实际发布者/频道字段识别号主。北京号与其他平台名本身不指向东城区。
_ACCOUNT_IN_CHANNEL = re.compile(
    r"北京日报(?:客户端|app)(?:\(北京号\))?[\s“‘\"(：:]+(.+?)[”’\")]+(?:号)?$"
)
_BJD_APP_HOSTS = {"xinwen.bjd.com.cn", "news.bjd.com.cn", "peking.bjd.com.cn"}
_BTIME_ARTICLE_HOSTS = {"item.btime.com", "m.btime.com"}
_BJNEWS_HOSTS = {"www.bjnews.com.cn", "m.bjnews.com.cn"}
_BJNEWS_DETAIL = re.compile(r"/detail/[0-9]+\.html")
_BYD_HOST = "app.bjtitle.com"
_BYD_DETAIL = re.compile(r"/(?:pc/detail|[0-9]+/newshow)\.php")
UNION_NEWS_HOST = "bjgh.bjszghrmtzx.com"
_UNION_ARTICLE = re.compile(r"/content/s[0-9a-f]{24}\.html", re.I)
STUDY_BEIJING_CDN = "region-beijing-resource.xuexi.cn"
STUDY_DEFAULT_CDN = "boot-source.xuexi.cn"
_STUDY_ARTICLE_ID = r"[0-9]{10,22}"
_STUDY_HTML = re.compile(r"/html/(" + _STUDY_ARTICLE_ID + r")\.html")
_STUDY_DATA_PATH = re.compile(r"/(?:data/app|deliver/pc/all/content)/(" + _STUDY_ARTICLE_ID + r")\.js")
_PAGE = re.compile(r"^\s*(?:第\s*)?0*(\d{1,3})(?:\s*版|\s*$)")
_OLD_EDITION = re.compile(r"^【版面】([^｜|\r\n]+)")
_POSITIONS = {"头条", "头版", "主图", "图片", "图文", "文字", "整版", "半版", "报眼", "头图"}


def hostname(url):
    try:
        return (urlsplit(url or "").hostname or "").lower().rstrip(".")
    except ValueError:
        return ""


def public_article_url(url):
    """校验保存和导出链接的协议及主机。"""
    try:
        parsed = urlsplit(url or "")
        return bool(parsed.scheme in {"http", "https"} and parsed.hostname
                    and parsed.username is None)
    except ValueError:
        return False


def is_union_news_url(url):
    if not public_article_url(url):
        return False
    parsed = urlsplit(url)
    return parsed.hostname == UNION_NEWS_HOST and bool(_UNION_ARTICLE.fullmatch(parsed.path))


def youth_article_id(url):
    if hostname(url) != _BYD_HOST or not public_article_url(url):
        return ""
    parsed = urlsplit(url)
    if not _BYD_DETAIL.fullmatch(parsed.path):
        return ""
    identifiers = parse_qs(parsed.query).get("newsid", [])
    return identifiers[0] if len(identifiers) == 1 and re.fullmatch(r"[0-9]{5,12}", identifiers[0]) else ""


def youth_article_url(identifier):
    return f"https://{_BYD_HOST}/pc/detail.php?newsid={identifier}"


def study_article_id(url):
    """学习强国文章使用公开数字 ID，查询参数可能是链接的身份字段。"""
    if not public_article_url(url):
        return ""
    parsed = urlsplit(url)
    if parsed.hostname == "article.xuexi.cn":
        if match := _STUDY_HTML.fullmatch(parsed.path):
            return match[1]
        if parsed.path not in ("/articles/index.html", "/articles/video/index.html"):
            return ""
        key = "art_id"
    elif parsed.hostname == "www.xuexi.cn" and parsed.path == "/lgpage/detail/index.html":
        key = "id"
    else:
        return ""
    query = parse_qs(parsed.query)
    identifier, *duplicates = query.get(key, [""])
    if not duplicates and re.fullmatch(_STUDY_ARTICLE_ID, identifier):
        return identifier
    return ""


def study_data_id(url):
    if not public_article_url(url) or hostname(url) not in {
        STUDY_BEIJING_CDN, STUDY_DEFAULT_CDN, "article.xuexi.cn",
    }:
        return ""
    parsed = urlsplit(url)
    match = _STUDY_DATA_PATH.fullmatch(parsed.path) if parsed.scheme == "https" else None
    return match[1] if match else ""


def study_article_url(identifier, beijing=False):
    params = {"art_id": identifier, "item_id": identifier}
    if beijing:
        params["cdn"] = "https://region-beijing-resource"
    return "https://article.xuexi.cn/articles/index.html?" + urlencode(params)


def article_link(item):
    for url in (item.get("original_url"), item.get("url")):
        if public_article_url(url):
            return url
    return ""


def display_media(item):
    media = (item.get("media") or "").strip()
    publisher = (item.get("publisher") or "").strip()
    if media and publisher and publisher != media and publisher not in media:
        return f"{media}（{publisher}）"
    return media or publisher


def is_district_account(name):
    name = unicodedata.normalize("NFKC", name or "").strip().casefold()
    if match := _ACCOUNT_IN_CHANNEL.fullmatch(name):
        name = match.group(1)
    name = name.strip("【】《》“”‘’\"' ").replace("·", "")
    name = re.sub(r"\s+", "", name)
    while (base := _ACCOUNT_SUFFIX.sub("", name)) != name:
        name = base
    if name in _DISTRICT_ACCOUNTS:
        return True
    return name.removesuffix("办事处") in STREETS or bool(_DISTRICT_ORG.fullmatch(name))


def excluded_publisher(item):
    if item.get("source_key") == "bjdc_gov":
        return True
    for url in (item.get("url"), item.get("original_url")):
        host = hostname(url)
        if any(host == domain or host.endswith("." + domain) for domain in _DISTRICT_HOSTS):
            return True
    return any(is_district_account(item.get(field)) for field in ("publisher", "media"))


def platform_channel(url):
    host = hostname(url)
    if host in _BJD_APP_HOSTS and "/content/" in url:
        return "北京日报客户端"
    if host in _BTIME_ARTICLE_HOSTS:
        return "北京时间"
    if host in _BJNEWS_HOSTS and _BJNEWS_DETAIL.fullmatch(urlsplit(url).path):
        return "新京报"
    if youth_article_id(url):
        return "北京青年报客户端"
    if is_union_news_url(url):
        return "北京工会新闻客户端"
    if study_article_id(url):
        return "学习强国"
    return ""


def needs_publisher_check(url):
    """聚合或入驻号渠道应读取文章页上的来源信息。"""
    host = hostname(url)
    return (bool(platform_channel(url)) or host in {
        "news.bjd.com.cn", "mp.weixin.qq.com", "baijiahao.baidu.com",
        "toutiao.com", "www.toutiao.com", "m.toutiao.com"})


def edition(item):
    """从结构化字段读取版次，兼容把版面放在摘要里的旧数据。"""
    page = (item.get("edition") or "").strip()
    if not page and (match := _OLD_EDITION.match(item.get("summary") or "")):
        page = match.group(1).strip()
    return page


def edition_key(page):
    """同一期报纸上，版号相同的记录属于同一版。"""
    if match := _PAGE.match(page):
        return str(int(match.group(1)))
    return re.sub(r"\s+", "", page)


def edition_number(page):
    match = _PAGE.match(page)
    return int(match.group(1)) if match else None


def paper_position(label):
    label = unicodedata.normalize("NFKC", label or "").strip()
    return label if label in _POSITIONS else ""
