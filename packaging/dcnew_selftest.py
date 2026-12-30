# -*- coding: utf-8 -*-
"""冻结包自检：验证依赖导入、数据库、正文抽取、Excel 与 Qt 资源。"""
import json
import os
import sys
import tempfile
import traceback


def _imports_step():
    import importlib
    modules = [
        "dcnews.config", "dcnews.db", "dcnews.net", "dcnews.sources",
        "dcnews.pipeline", "dcnews.enrich", "dcnews.exporter",
        "dcnews.health",
        "dcnews.gui.theme", "dcnews.gui.main_window", "dcnews.gui.ipc",
    ]
    for name in modules:
        importlib.import_module(name)
    from scrapling import Fetcher, Selector  # noqa: F401
    import gne  # noqa: F401
    import openpyxl  # noqa: F401
    return f"{len(modules)} 个模块 + scrapling/gne/openpyxl"


def _paths_step():
    from dcnews import config
    for path in (config.DATA_DIR, config.LOG_DIR, config.EXPORT_DIR):
        os.makedirs(path, exist_ok=True)
    return {"home": config.HOME, "db": config.DB_PATH}


def _certs_step():
    import certifi
    path = certifi.where()
    if not os.path.isfile(path):
        raise RuntimeError(f"CA 证书缺失：{path}")
    return path


def _db_step():
    from dcnews import db
    db.init_db()
    stats = db.dashboard_stats()
    db.search_news(limit=1)
    return {"total": int(stats.get("total", 0))}


def _selector_step():
    from scrapling import Selector
    node = Selector(content="<html><body><h1>东城</h1></body></html>")
    text = node.css("h1")[0].text
    if text != "东城":
        raise RuntimeError(f"选择器结果异常：{text!r}")
    return "CSS 解析正常"


def _gne_step():
    from gne import GeneralNewsExtractor
    html = (
        "<html><body><article><h1>东城区开展新闻监测测试</h1>"
        "<div class='content'><p>这是打包自检使用的正文段落，用于验证"
        "GNE 抽取链路。</p><p>第二段正文。</p></div></article></body></html>"
    )
    result = GeneralNewsExtractor().extract(html, with_body_html=False)
    if not isinstance(result, dict):
        raise RuntimeError("GNE 返回值不是字典")
    return {"title": result.get("title", ""),
            "content_len": len(result.get("content", ""))}


def _excel_step():
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws["A1"] = "东城区"
    ws["B1"] = 1
    fd, path = tempfile.mkstemp(suffix=".xlsx")
    os.close(fd)
    try:
        wb.save(path)
        return f"xlsx {os.path.getsize(path)} 字节"
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def _qt_step():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtSvg import QSvgRenderer
    from PySide6.QtWidgets import QApplication
    from dcnews.gui import theme
    app = QApplication.instance() or QApplication([])
    from dcnews.gui.main_window import MainWindow  # noqa: F401
    theme.apply_theme(app)
    if theme.logo_mark(40).isNull() or not QSvgRenderer(str(theme.ASSET_DIR / "chevron.svg")).isValid():
        raise RuntimeError("缺少界面标志或下拉箭头资源")
    icon = theme.make_app_icon()
    if icon.isNull():
        raise RuntimeError("应用图标为空")
    sizes = [(s.width(), s.height()) for s in icon.availableSizes()]
    app.processEvents()
    return {"platform": app.platformName(), "icon_sizes": sizes}


def _network_step():
    from dcnews import net
    page = net.fetch_page("https://www.baidu.com/", retries=0, timeout=15)
    if page is None:
        raise RuntimeError("网络抓取返回空")
    body = getattr(page, "body", b"") or b""
    return {"status": page.status, "bytes": len(body)}


def run_selftest(args, report_path):
    online = "--online" in args
    steps = []

    def check(name, fn, required=True):
        try:
            detail = fn()
            steps.append({"name": name, "ok": True, "required": required,
                          "detail": detail})
        except Exception as exc:
            steps.append({
                "name": name, "ok": False, "required": required,
                "detail": f"{type(exc).__name__}: {exc}",
                "traceback": traceback.format_exc(limit=5),
            })

    check("imports", _imports_step)
    check("paths", _paths_step)
    check("certificates", _certs_step)
    check("database", _db_step)
    check("selector", _selector_step)
    check("gne", _gne_step)
    check("excel", _excel_step)
    check("qt", _qt_step)
    check("network", _network_step, required=online)

    ok = all(s["ok"] for s in steps if s["required"])
    payload = {
        "ok": ok,
        "frozen": bool(getattr(sys, "frozen", False)),
        "executable": sys.executable,
        "python": sys.version,
        "steps": steps,
    }
    try:
        with open(report_path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
    except OSError:
        pass
    if sys.stdout is not None:
        sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2))
        sys.stdout.write("\n")
        sys.stdout.flush()
    return 0 if ok else 1
