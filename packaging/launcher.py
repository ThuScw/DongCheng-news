# -*- coding: utf-8 -*-
"""打包入口：桌面版启动器；--selftest 用于安装包冒烟验证。"""
import json
import os
import sys
import tempfile


def _report_path(args):
    for arg in args:
        if arg.startswith("--selftest-report="):
            return arg.split("=", 1)[1]
    return os.path.join(tempfile.gettempdir(), "dcnews-selftest.json")


def _write_fatal(report, exc):
    payload = {
        "ok": False,
        "frozen": bool(getattr(sys, "frozen", False)),
        "executable": sys.executable,
        "fatal": f"{type(exc).__name__}: {exc}",
    }
    try:
        with open(report, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
    except OSError:
        pass


def main():
    args = sys.argv[1:]
    if "--selftest" in args:
        report = _report_path(args)
        try:
            from dcnew_selftest import run_selftest
            return run_selftest(args, report)
        except BaseException as exc:
            _write_fatal(report, exc)
            return 2
    from dcnews.gui.__main__ import main as gui_main
    return gui_main()


if __name__ == "__main__":
    raise SystemExit(main())
