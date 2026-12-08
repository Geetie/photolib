#!/usr/bin/env python3
"""Per-image numbers that support the tags: sharpness, exposure, contrast,
warmth, saturation, key orientation (who is brighter: subject or background).

    python analyze.py photos/<id>/f00.jpg   # prints JSON
"""
import json
import sys
from pathlib import Path

from PIL import Image, ImageFilter, ImageStat

THUMB = 512


def _thumb(path):
    im = Image.open(path)
    im.draft("RGB", (THUMB, THUMB))
    return im.convert("RGB")


def sharpness(path):
    """梯度能量，数值越大越锐（也会被纹理/噪点抬高，只用于横向比较）。"""
    im = _thumb(path).convert("L")
    edge = im.filter(ImageFilter.FIND_EDGES)
    return round(ImageStat.Stat(edge).var[0], 1)


def analysis_payload(path, lib_root):
    path = Path(path)
    if not path.is_absolute():
        path = Path(lib_root) / path
    im = _thumb(path)
    gray = im.convert("L")
    st = ImageStat.Stat(gray)
    mean, std = st.mean[0], st.stddev[0]
    r, g, b = [ImageStat.Stat(c).mean[0] for c in im.split()]
    hsv = ImageStat.Stat(im.convert("HSV"))
    # 背景亮度 ≈ 大范围模糊后的均值；主体亮度 ≈ 中心区域
    bg_mean = ImageStat.Stat(gray.filter(ImageFilter.GaussianBlur(32))).mean[0]
    w, h = gray.size
    center = gray.crop((int(w * .35), int(h * .15), int(w * .65), int(h * .55)))
    subj = ImageStat.Stat(center).mean[0]
    return {
        "w": Image.open(path).width,
        "h": Image.open(path).height,
        "sharp": sharpness(path),
        "brightness": round(mean, 1),
        "contrast": round(std, 1),
        "warmth": round((r - b) / 255 * 100, 1),
        "saturation": round(hsv.mean[1] / 255 * 100, 1),
        "subj_vs_bg": round(subj - bg_mean, 1),
    }


if __name__ == "__main__":
    print(json.dumps(analysis_payload(sys.argv[1], Path(sys.argv[1]).parents[1]),
                     ensure_ascii=False, indent=2))
