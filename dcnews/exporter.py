# -*- coding: utf-8 -*-
"""Excel 周报导出：严格对齐用户模板《2026年东城区新闻发稿统计.xlsx》。

模板结构（Sheet1）：
  第1行  A1:J1 合并大标题（宋体24加粗，行高30）
  第2行  表头：序号 | 日期 | 媒体名称 | (标题) | 版面 | 位置 |
        涉及单位1 | 涉及单位2 | 涉及单位3 | 关键词1（宋体12加粗，行高24）
  数据行：行高24、全边框、序号 =ROW()-2 公式
  列宽  ：B≈9.8 C≈59 D≈142.3 E≈7.8 F≈8.2 G≈27.8 H≈25 I≈28.8 J≈14.2
"""
import os
import tempfile
from datetime import datetime

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, Side

from . import config, db, keywords, publication

HEADERS = ["序号", "日期", "媒体名称", None, "版面", "位置",
           "涉及单位1", "涉及单位2", "涉及单位3", "关键词1"]
COL_WIDTHS = {"A": 6.5, "B": 9.8, "C": 59, "D": 142.3, "E": 7.8,
              "F": 8.2, "G": 27.8, "H": 25, "I": 28.8, "J": 14.2}
THIN = Border(*[Side(style="thin")] * 4)

MEDIA_FALLBACK = {
    "cctv": "央视网", "chinadaily": "中国日报", "thepaper": "澎湃新闻",
    "chinanews": "中新网", "qianlong": "千龙网", "bjnews": "新京报",
    "cri": "国际在线",
}


def _parse_date(s):
    try:
        return datetime.strptime(s, "%Y-%m-%d")
    except (TypeError, ValueError):
        return None


def _safe_text(v):
    """防止抓取文本以 = + - @ 开头时被 Excel 当作公式执行。"""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@"):
        return "'" + v
    return v


def _dedupe_rows(rows):
    """旧新闻库可能有重复条目，同版合并、跨版保留。"""
    seen, out = set(), []
    for r in rows:
        key = (db.normalize_title(r.get("title", "")),
               r.get("media") or "", r.get("publisher") or "", r.get("pub_date") or "",
               publication.edition_key(publication.edition(r)))
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
    return out


def build_sheet(rows, d_from, d_to, title=None):
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"

    # 第1行：合并标题
    ws.merge_cells("A1:J1")
    title = title or (f"东城区新闻发稿统计（{d_from}至{d_to}）")
    c = ws.cell(row=1, column=1, value=title)
    c.font = Font(name="宋体", size=24, bold=True)
    c.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 30

    # 第2行：表头
    for col, h in enumerate(HEADERS, start=1):
        c = ws.cell(row=2, column=col, value=h)
        c.font = Font(name="宋体", size=12, bold=True)
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = THIN
    ws.row_dimensions[2].height = 24

    # 数据行
    for i, r in enumerate(rows):
        excel_row = i + 3
        ws.row_dimensions[excel_row].height = 24
        d = _parse_date(r.get("pub_date"))
        units = [name.strip() for name in (r.get("units") or "").split("、") if name.strip()][:3]
        units += [""] * (3 - len(units))
        media = publication.display_media(r) or MEDIA_FALLBACK.get(r.get("source_key"))
        page = publication.edition(r)
        position = publication.paper_position(r.get("position")) if page else ""
        category = keywords.match_priority_category(r.get("title"), r.get("summary")) or r.get("category")
        original = publication.article_link(r)
        values = [
            f"=ROW()-2",                                   # 序号（与模板一致）
            d,                                             # 日期
            _safe_text(media) or None,
            _safe_text(r.get("title") or ""),              # 标题
            publication.edition_number(page) or _safe_text(page) or None,
            position or None,
            _safe_text(units[0]) or None,
            _safe_text(units[1]) or None,
            _safe_text(units[2]) or None,
            _safe_text(category) if category and category != "综合" else None,
        ]
        for col, v in enumerate(values, start=1):
            c = ws.cell(row=excel_row, column=col, value=v)
            c.font = Font(name="宋体", size=12)
            c.border = THIN
            if col == 2 and d is not None:
                c.number_format = "yyyy/m/d"
                c.alignment = Alignment(horizontal="center",
                                        vertical="center")
            elif col == 1:
                c.alignment = Alignment(horizontal="center",
                                        vertical="center")
            else:
                c.alignment = Alignment(vertical="center", wrap_text=False)
            if col == 4 and original:
                c.hyperlink = original
                c.font = Font(name="宋体", size=12, color="0563C1", underline="single")

    # 列宽（与模板一致）
    for col, w in COL_WIDTHS.items():
        ws.column_dimensions[col].width = w
    return wb


def default_report_path(date_from=None, date_to=None):
    suffix = "筛选结果"
    if date_from and date_to:
        suffix = f"{date_from.replace('-', '')}-{date_to.replace('-', '')}"
    return os.path.join(config.EXPORT_DIR, f"东城区新闻发稿统计_{suffix}.xlsx")


def export_range(date_from=None, date_to=None, out_path=None,
                 *, text="", media=None, level=None):
    """导出给定发布日期区间与筛选条件内的稿件，返回文件路径。"""
    db.init_db()
    rows = _dedupe_rows(db.report_rows(
        date_from, date_to, text=text, media=media, level=level))
    if not rows:
        return None
    d_from = date_from or rows[0]["pub_date"]
    d_to = date_to or rows[-1]["pub_date"]
    wb = build_sheet(rows, d_from, d_to)
    if not out_path:
        out_path = default_report_path(d_from, d_to)
    parent = os.path.dirname(os.path.abspath(out_path))
    os.makedirs(parent, exist_ok=True)
    fd, temporary_path = tempfile.mkstemp(dir=parent, suffix=".xlsx")
    os.close(fd)
    try:
        wb.save(temporary_path)
        os.replace(temporary_path, out_path)
    finally:
        if os.path.exists(temporary_path):
            os.unlink(temporary_path)
    return out_path
