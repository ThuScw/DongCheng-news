# -*- coding: utf-8 -*-
"""生成安装包图标与 Inno Setup 向导图（构建期使用，依赖 Pillow）。"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
SRC_LOGO = ROOT / "dcnews" / "gui" / "assets" / "logo_mark.png"
ASSETS = Path(__file__).resolve().parent / "assets"

CREAM = (255, 252, 246, 255)
GOLD = (201, 163, 91, 255)
BORDER = (234, 223, 206, 255)
PAGE = (247, 244, 239, 255)
RED = (139, 30, 45, 255)


def _load_logo():
    logo = Image.open(SRC_LOGO).convert("RGBA")
    bbox = logo.getbbox()
    return logo.crop(bbox) if bbox else logo


def _tile(logo, size):
    """米白圆角底板 + 居中的红色标识。"""
    scale = 4
    canvas = Image.new("RGBA", (size * scale, size * scale), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    pad = int(size * scale * 0.03)
    radius = int(size * scale * 0.22)
    draw.rounded_rectangle(
        [pad, pad, size * scale - pad, size * scale - pad],
        radius=radius, fill=CREAM, outline=BORDER,
        width=max(1, size * scale // 128))
    target = int(size * scale * 0.66)
    ratio = min(target / logo.width, target / logo.height)
    resized = logo.resize(
        (max(1, int(logo.width * ratio)),
         max(1, int(logo.height * ratio))),
        Image.Resampling.LANCZOS)
    x = (size * scale - resized.width) // 2
    y = (size * scale - resized.height) // 2
    canvas.alpha_composite(resized, (x, y))
    return canvas.resize((size, size), Image.Resampling.LANCZOS)


def _font(size):
    candidates = [
        ("C:/Windows/Fonts/STZHONGS.TTF", 0),
        ("C:/Windows/Fonts/simsun.ttc", 0),
        ("C:/Windows/Fonts/msyh.ttc", 0),
    ]
    for path, index in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size, index=index)
            except OSError:
                pass
    return ImageFont.load_default()


def make_ico(logo):
    master = _tile(logo, 1024)
    master.save(
        ASSETS / "app.ico", format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48),
               (64, 64), (128, 128), (256, 256)])
    return master


def make_wizard(logo, master):
    wizard = Image.new("RGBA", (164, 314), PAGE)
    wizard.alpha_composite(master.resize((122, 122), Image.Resampling.LANCZOS),
                           (21, 78))
    draw = ImageDraw.Draw(wizard)
    draw.rectangle([163, 0, 163, 313], fill=(230, 222, 210, 255))
    draw.rectangle([64, 222, 100, 223], fill=GOLD)
    font = _font(23)
    draw.text((82, 250), "东城区", anchor="mm", font=font, fill=RED)
    draw.text((82, 280), "新闻监测", anchor="mm", font=font, fill=RED)
    wizard.save(ASSETS / "wizard.png")

    small = Image.new("RGBA", (55, 55), (0, 0, 0, 0))
    small.alpha_composite(_tile(logo, 49), (3, 3))
    small.save(ASSETS / "wizard_small.png")


def main():
    ASSETS.mkdir(parents=True, exist_ok=True)
    if not SRC_LOGO.exists():
        raise SystemExit(f"缺少标识文件：{SRC_LOGO}")
    logo = _load_logo()
    master = make_ico(logo)
    make_wizard(logo, master)
    print("生成图标：", ASSETS / "app.ico")
    print("生成向导图：", ASSETS / "wizard.png", ASSETS / "wizard_small.png")


if __name__ == "__main__":
    sys.exit(main())
