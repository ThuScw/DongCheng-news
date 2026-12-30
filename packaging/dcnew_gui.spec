# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller onedir 规格：DongChengNews.exe 桌面版。"""
import os

from PyInstaller.utils.hooks import collect_data_files

project_root = os.path.abspath(os.path.join(SPECPATH, ".."))
assets_dir = os.path.join(SPECPATH, "assets")

datas = [
    (os.path.join(project_root, "dcnews", "gui", "assets", "logo_mark.png"),
     os.path.join("dcnews", "gui", "assets")),
    (os.path.join(project_root, "dcnews", "gui", "assets", "chevron.svg"),
     os.path.join("dcnews", "gui", "assets")),
]
# browserforge 通过 apify 数据包读取指纹 JSON/ZIP，必须显式带上
datas += collect_data_files("apify_fingerprint_datapoints")

hiddenimports = [
    # scrapling 的 Fetcher/Selector 由 __getattr__ 延迟导入，静态分析不可见
    "scrapling.fetchers.requests",
    "scrapling.parser",
    "scrapling.core.custom_types",
    "scrapling.engines.static",
    "scrapling.engines.toolbelt.custom",
    "scrapling.engines.toolbelt.fingerprints",
    "browserforge.headers",
    "browserforge.headers.generator",
    "browserforge.bayesian_network",
    "apify_fingerprint_datapoints",
    "curl_cffi.requests",
    "curl_cffi.requests.impersonate",
    "curl_cffi._wrapper",
]

excludes = [
    "playwright",
    "patchright.driver",
    "scrapling.fetchers.stealth_chrome",
    "scrapling.engines._browsers._stealth",
    "scrapling.core.ai",
    "scrapling.spiders",
    "scrapling.cli",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DAnimation",
    "PySide6.Qt3DExtras",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "tkinter",
    "numpy",
    "pandas",
    "matplotlib",
    "IPython",
    "torch",
    "tensorflow",
]

a = Analysis(
    [os.path.join(SPECPATH, "launcher.py")],
    pathex=[SPECPATH, project_root],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="DongChengNews",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=os.path.join(assets_dir, "app.ico"),
    version=os.path.join(SPECPATH, "version_info.txt"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="DongChengNews",
)
