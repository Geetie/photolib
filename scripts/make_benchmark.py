#!/usr/bin/env python3
"""生成合成回归基准集：ground truth 已知，不靠肉眼复核。

    .venv/bin/python -I scripts/make_benchmark.py                 # 生成全部
    .venv/bin/python -I scripts/make_benchmark.py --photos 30     # 正样本少一点（快）
    .venv/bin/python -I scripts/make_benchmark.py --video         # 额外合成一条测静止段检测的视频
    .venv/bin/python -I scripts/make_benchmark.py --clean         # 先清掉旧的

为什么不用真实教程视频：
  1. 原 `lib/pq_check/` 的源视频（/private/tmp/proto/pq.mp4）已丢失；
  2. 它的 ground truth 是 216 段**人工肉眼复核**的结论——换源视频这些结论就全废了，
     得重新肉眼复核 200 多段；
  3. 真实教程视频是别人的内容，不能进公开仓库，别人也复现不了。

合成集的三个好处：
  - **ground truth 是生成时写死的**：每张图是照片还是幻灯片，脚本自己知道，
    所以能算**精确的误收率/漏收率**，而不是「大概拦住了多少」；
  - **可复现**：固定随机种子 + 固定 picsum id，任何人跑一遍得到同一份；
  - **许可干净**：负样本全是脚本画出来的；正样本按 URL 下载、仓库里不放图。

输出 `lib/synth_check/`：
    photos/     真实照片（picsum.photos）        → 应该收录
    slides/     幻灯片/课件页（深色 + 亮底）      → 应该拒绝
    talk/       口播/聊天记录/录屏/纯色           → 应该拒绝
    hard/       幻灯片里嵌了一张真实照片          → 已知难点，应该拒绝
    ground_truth.csv   file,label,kind
    videos/mixed.mp4   （--video）照片与幻灯片交替的合成视频
"""
from __future__ import annotations

import argparse
import csv
import random
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "lib" / "synth_check"
W, H = 1600, 900
SEED = 20261208

#: picsum 的固定 id 列表（可复现）。取景偏风景/建筑/日常，人像少——
#: 这套集子测的是**误收率**，人像判别力仍要看真实样片。
PHOTO_IDS = [10, 20, 30, 40, 50, 60, 70, 80, 90, 100, 110, 120, 130, 140, 150,
             160, 170, 180, 190, 200, 210, 220, 230, 240, 250, 260, 270, 280,
             290, 300, 310, 320, 330, 340, 350, 360, 370, 380, 390, 400]


def font(size: int, bold: bool = False):
    for name in ("/System/Library/Fonts/STHeiti Medium.ttc" if bold else
                 "/System/Library/Fonts/STHeiti Light.ttc",
                 "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
                 "/Library/Fonts/Arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def download_photos(n: int) -> list[tuple[str, str]]:
    """按固定 id 下载真实照片。返回 [(文件名, 来源 URL)]。"""
    (OUT / "photos").mkdir(parents=True, exist_ok=True)
    got = []
    for pid in PHOTO_IDS[:n]:
        url = f"https://picsum.photos/id/{pid}/{W}/{H}"
        dest = OUT / "photos" / f"p{pid:04d}.jpg"
        if not dest.exists():
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "photolib-benchmark"})
                with urllib.request.urlopen(req, timeout=60) as r:
                    dest.write_bytes(r.read())
            except Exception as ex:  # noqa: BLE001  某个 id 404 不该中断整套生成
                print(f"  跳过 picsum id {pid}：{ex}", file=sys.stderr)
                continue
        got.append((dest.name, url))
    return got


# —— 负样本：全部脚本绘制 ——

def slide_dark(rnd: random.Random, i: int) -> Image.Image:
    """深色模板 PPT 页：这类页面 NIMA 能到 6.35–6.6，是已知的难缠负样本。"""
    im = Image.new("RGB", (W, H), (18, 22, 30))
    d = ImageDraw.Draw(im)
    accent = rnd.choice([(232, 185, 138), (120, 170, 220), (140, 200, 160)])
    d.rectangle([0, 0, W, 8], fill=accent)
    d.text((120, 150), f"第 {i + 1} 讲 · 构图的三种取景", font=font(64, True), fill=(240, 240, 240))
    d.line([120, 250, 520, 250], fill=accent, width=4)
    for k, line in enumerate(["三分法：把主体放在交点上", "引导线：让视线有路可走",
                              "留白：给情绪留出空间", "框架：用前景框住主体"]):
        d.ellipse([120, 330 + k * 90, 138, 348 + k * 90], fill=accent)
        d.text((160, 322 + k * 90), line, font=font(40), fill=(200, 205, 215))
    d.rectangle([980, 300, 1480, 760], outline=(60, 68, 82), width=3)
    d.text((1120, 510), "示意图", font=font(36), fill=(90, 98, 112))
    return im


def slide_light(rnd: random.Random, i: int) -> Image.Image:
    """亮底课件页：大面积均匀白 + 文字，是屏幕帧判定最该拦住的类型。"""
    im = Image.new("RGB", (W, H), (250, 250, 248))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, W, 96], fill=(38, 70, 110))
    d.text((60, 22), f"摄影基础 {i + 1}", font=font(44, True), fill=(255, 255, 255))
    d.text((90, 180), "曝光三角", font=font(72, True), fill=(30, 30, 30))
    for k, (k1, v1) in enumerate([("光圈", "f/2.8"), ("快门", "1/250s"), ("感光度", "ISO 400")]):
        y = 330 + k * 120
        d.rounded_rectangle([90, y, 520, y + 84], radius=10, fill=(235, 238, 242))
        d.text((120, y + 16), k1, font=font(40, True), fill=(60, 60, 60))
        d.text((330, y + 16), v1, font=font(40), fill=(90, 90, 90))
    d.rectangle([700, 300, 1500, 780], fill=(228, 232, 238))
    d.text((1020, 520), "图例", font=font(40), fill=(150, 156, 166))
    return im


def talk(rnd: random.Random, i: int) -> Image.Image:
    """口播画面：虚化背景 + 人形色块 + 字幕条。"""
    base = Image.new("RGB", (W, H), (rnd.randint(40, 90), rnd.randint(40, 80), rnd.randint(50, 95)))
    base = base.filter(ImageFilter.GaussianBlur(30))
    d = ImageDraw.Draw(base)
    cx = rnd.randint(600, 1000)
    d.ellipse([cx - 110, 250, cx + 110, 470], fill=(196, 160, 140))       # 头
    d.rounded_rectangle([cx - 230, 470, cx + 230, 900], radius=60, fill=(70, 78, 96))  # 身
    d.rectangle([0, 790, W, 900], fill=(0, 0, 0))                          # 字幕条
    d.text((180, 822), "今天我们讲讲侧逆光怎么打……", font=font(44), fill=(255, 255, 255))
    return base


def chat(rnd: random.Random, i: int) -> Image.Image:
    """聊天记录截图：浅灰底 + 气泡。"""
    im = Image.new("RGB", (W, H), (237, 237, 237))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, W, 80], fill=(245, 245, 245))
    d.text((W // 2 - 80, 24), "聊天记录", font=font(34), fill=(40, 40, 40))
    for k in range(6):
        y = 140 + k * 110
        left = k % 2 == 0
        x0 = 80 if left else W - 80 - rnd.randint(380, 640)
        d.rounded_rectangle([x0, y, x0 + rnd.randint(380, 640), y + 76], radius=18,
                            fill=(255, 255, 255) if left else (140, 200, 140))
        d.ellipse([x0 - 60 if left else x0 + 660, y, x0 - 10 if left else x0 + 710, y + 50],
                  fill=(180, 180, 190))
    return im


def screencast(rnd: random.Random, i: int) -> Image.Image:
    """软件窗口：标题栏 + 侧栏 + 代码行。"""
    im = Image.new("RGB", (W, H), (30, 32, 38))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, W, 56], fill=(52, 56, 66))
    for k, c in enumerate([(255, 95, 86), (255, 189, 46), (39, 201, 63)]):
        d.ellipse([20 + k * 30, 18, 38 + k * 30, 36], fill=c)
    d.rectangle([0, 56, 300, H], fill=(40, 43, 50))
    for k in range(14):
        d.rectangle([24, 90 + k * 46, 24 + rnd.randint(120, 240), 104 + k * 46], fill=(70, 74, 84))
    for k in range(18):
        w = rnd.randint(200, 900)
        d.rectangle([340, 90 + k * 42, 340 + w, 104 + k * 42],
                    fill=rnd.choice([(120, 160, 200), (180, 150, 120), (140, 180, 140)]))
    return im


def flat(rnd: random.Random, i: int) -> Image.Image:
    """纯色/渐变：灰阶标准差极低，应该被 MIN_STD 拦掉。"""
    c = (rnd.randint(10, 240),) * 3
    im = Image.new("RGB", (W, H), c)
    if i % 2:
        d = ImageDraw.Draw(im)
        for y in range(H):
            t = y / H
            d.line([0, y, W, y], fill=(int(c[0] * (1 - t * .35)),) * 3)
    return im


def slide_with_photo(rnd: random.Random, i: int, photo: Path) -> Image.Image:
    """已知难点：幻灯片里嵌了一张真实照片，占画面大半。

    原 pq_check 的 6 个「已知误收」全是这一类（杂志跨页、极简海报、拼贴幻灯片），
    几何特征实测分不开。这里把它固定成可复现的回归项——它**应该**被拒绝，
    被收录就记为已知误收，不是 bug。
    """
    im = slide_dark(rnd, i)
    d = ImageDraw.Draw(im)
    ph = Image.open(photo).convert("RGB")
    tw, th = 880, 620
    ph = ph.resize((tw, th), Image.LANCZOS)
    im.paste(ph, (620, 150))
    d.rectangle([620, 150, 620 + tw, 150 + th], outline=(60, 68, 82), width=4)
    d.text((640, 790), f"图 {i + 1}：示例照片", font=font(34), fill=(170, 176, 188))
    return im


NEGATIVE_KINDS = {
    "slides": [("slide_dark", slide_dark), ("slide_light", slide_light)],
    "talk": [("talk", talk), ("chat", chat), ("screencast", screencast), ("flat", flat)],
}


def build_negatives(rnd: random.Random, photos: list[Path]) -> list[tuple[str, str, str]]:
    rows = []
    for folder, kinds in NEGATIVE_KINDS.items():
        (OUT / folder).mkdir(parents=True, exist_ok=True)
        for kind, fn in kinds:
            for i in range(6):
                name = f"{kind}_{i:02d}.jpg"
                fn(rnd, i).save(OUT / folder / name, quality=92)
                rows.append((f"{folder}/{name}", "reject", kind))
    # 已知难点：幻灯片里嵌真实照片
    (OUT / "hard").mkdir(parents=True, exist_ok=True)
    for i, ph in enumerate(photos[:8]):
        name = f"slide_photo_{i:02d}.jpg"
        slide_with_photo(rnd, i, ph).save(OUT / "hard" / name, quality=92)
        rows.append((f"hard/{name}", "reject", "slide_with_photo"))
    return rows


def find_ffmpeg() -> str:
    """ffmpeg 可能只在 venv 里（imageio-ffmpeg 自带静态二进制），按 config → 模块 → PATH 找。"""
    cfg = ROOT / "lib" / "config.json"
    if cfg.exists():
        import json
        p = json.loads(cfg.read_text()).get("ffmpeg")
        if p and Path(p).exists():
            return p
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001
        pass
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    raise SystemExit("找不到 ffmpeg：先跑 ./scripts/setup.sh，或把它加进 PATH")


def build_video(photos: list[Path]) -> None:
    """照片与幻灯片交替的合成视频，测静止段检测与去重。

    每段静止 3 秒：照片段应该被收，幻灯片段应该被拦。
    """
    if not photos:
        print("没有照片，跳过视频合成", file=sys.stderr)
        return
    vdir = OUT / "videos"
    vdir.mkdir(parents=True, exist_ok=True)
    segs = [photos[0], OUT / "slides/slide_dark_00.jpg", photos[1],
            OUT / "talk/talk_00.jpg", photos[0]]  # 最后一段故意重复 photos[0]，测去重
    inputs, filt = [], []
    for k, s in enumerate(segs):
        inputs += ["-loop", "1", "-t", "3", "-i", str(s)]
        filt.append(f"[{k}:v]")
    out = vdir / "mixed.mp4"
    subprocess.run(
        [find_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error", *inputs,
         "-filter_complex", "".join(filt) + f"concat=n={len(segs)}:v=1:a=0,"
         f"scale={W}:{H},format=yuv420p[v]", "-map", "[v]", "-r", "25", str(out)],
        check=True)
    # 视频的 ground truth 单独写：段序 0-based
    with open(vdir / "mixed.ground_truth.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["segment", "label", "source"])
        for k, s in enumerate(segs):
            w.writerow([k, "accept" if "photos" in str(s) else "reject", s.name])
    print(f"合成视频 → {out.relative_to(ROOT)}（{len(segs)} 段，末段与首段同图测去重）")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--photos", type=int, default=40, help="正样本（真实照片）张数")
    ap.add_argument("--video", action="store_true", help="额外合成一条测静止段检测的视频")
    ap.add_argument("--clean", action="store_true", help="先清掉旧的再生成")
    a = ap.parse_args()

    if a.clean and OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True, exist_ok=True)
    rnd = random.Random(SEED)

    print(f"下载 {a.photos} 张真实照片（picsum.photos，固定 id）…", file=sys.stderr)
    photos = download_photos(a.photos)
    print(f"  拿到 {len(photos)} 张", file=sys.stderr)

    rows = [(f"photos/{n}", "accept", "photo") for n, _ in photos]
    rows += build_negatives(rnd, [OUT / "photos" / n for n, _ in photos])

    with open(OUT / "ground_truth.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["file", "label", "kind"])
        w.writerows(rows)

    if a.video:
        build_video([OUT / "photos" / n for n, _ in photos])

    acc = sum(1 for r in rows if r[1] == "accept")
    print(f"\n生成 {len(rows)} 张：正样本 {acc}，负样本 {len(rows) - acc}")
    print(f"  {OUT.relative_to(ROOT)}/ground_truth.csv")
    print("跑复核：.venv/bin/python -I scripts/verify_thresholds.py --set synth")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
