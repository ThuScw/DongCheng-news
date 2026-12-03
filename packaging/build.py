# -*- coding: utf-8 -*-
"""一键构建：PyInstaller 目录包 + 冻结自检 + Inno Setup 安装包。

用法：
    python packaging/build.py                 # 完整构建
    python packaging/build.py --skip-app      # 用现有 dist 重打安装包（仍自检）
    python packaging/build.py --online-selftest
"""
import argparse
import json
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PKG = Path(__file__).resolve().parent
DIST = ROOT / "dist"
APP_DIR = DIST / "DongChengNews"
APP_VERSION = runpy.run_path(str(ROOT / "dcnews" / "__init__.py"))["__version__"]
ISCC_CANDIDATES = (
    Path(os.environ.get("INNO_SETUP", "")) if os.environ.get("INNO_SETUP") else None,
    Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
    Path(r"C:\Program Files\Inno Setup 6\ISCC.exe"),
)


def run(cmd, **kwargs):
    print("+", " ".join(str(part) for part in cmd))
    return subprocess.run(cmd, check=True, **kwargs)


def find_iscc():
    for candidate in ISCC_CANDIDATES:
        if candidate and candidate.exists():
            return candidate
    raise SystemExit("未找到 Inno Setup 编译器（ISCC.exe），请先安装 Inno Setup 6。")


def build_app():
    run([sys.executable, str(PKG / "make_icon.py")], cwd=ROOT)
    run(
        [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
         "--distpath", str(DIST),
         "--workpath", str(ROOT / "build" / "pyinstaller"),
         str(PKG / "dcnew_gui.spec")],
        cwd=ROOT,
    )
    # 浏览器驱动仅 patchright 运行时使用，本程序不启动浏览器，移除可省 100+ MB
    for driver in (APP_DIR / "_internal" / "patchright" / "driver",
                   APP_DIR / "patchright" / "driver"):
        if driver.exists():
            shutil.rmtree(driver)
            print("已移除浏览器驱动：", driver)
    shutil.copy2(PKG / "使用说明.txt", APP_DIR / "使用说明.txt")


def selftest(online):
    exe = APP_DIR / "DongChengNews.exe"
    if not exe.exists():
        raise SystemExit(f"缺少可执行文件：{exe}")
    with tempfile.TemporaryDirectory(prefix="dcnews-selftest-") as tmp:
        home = Path(tmp) / "home"
        report = Path(tmp) / "report.json"
        env = os.environ.copy()
        env["DCNEW_HOME"] = str(home)
        env["QT_QPA_PLATFORM"] = "offscreen"
        cmd = [str(exe), "--selftest", f"--selftest-report={report}"]
        if online:
            cmd.append("--online")
        print("+", " ".join(cmd))
        proc = subprocess.run(cmd, env=env, timeout=300)
        payload = {}
        if report.exists():
            try:
                payload = json.loads(report.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                print(f"自检报告读取失败：{exc}")
        for step in payload.get("steps", []):
            mark = "OK " if step["ok"] else "FAIL"
            print(f"  [{mark}] {step['name']}: {step['detail']}")
        if proc.returncode != 0 or not payload.get("ok"):
            raise SystemExit("冻结包自检未通过，详见上方输出。")


def build_installer():
    iscc = find_iscc()
    run([str(iscc), str(PKG / "dcnew.iss")], cwd=PKG)
    setup = DIST / f"DongChengNews-Setup-{APP_VERSION}.exe"
    if not setup.exists():
        raise SystemExit("安装包未生成，请检查 ISCC 输出。")
    print(f"\n安装包：{setup}")
    print(f"大小：{setup.stat().st_size / 1024 / 1024:.1f} MB")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-app", action="store_true",
                        help="跳过 PyInstaller，使用现有 dist 并重新自检")
    parser.add_argument("--skip-selftest", action="store_true")
    parser.add_argument("--online-selftest", action="store_true",
                        help="自检时额外验证一次真实网络请求")
    parser.add_argument("--installer-only", action="store_true",
                        help="等同 --skip-app --skip-selftest")
    args = parser.parse_args()
    if args.installer_only:
        args.skip_app = True
        args.skip_selftest = True

    if not args.skip_app:
        build_app()
    if not args.skip_selftest:
        selftest(args.online_selftest)
    build_installer()


if __name__ == "__main__":
    main()
