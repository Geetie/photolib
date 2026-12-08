#!/usr/bin/env python3
"""One entry point for pulling reference material into the library.

    python ingest.py AUTHOR_URL [--limit 20] [--frames 8]
    python ingest.py VIDEO_URL  [--frames 12]
    python ingest.py POST_URL   (小红书 / X / Instagram 图文帖：直接下载图片)
    python ingest.py --favorites [--limit 20]

Works with any yt-dlp-supported site (YouTube、X、Instagram、小红书 …).
抖音走可选插件 collectors/douyin_tabbit.py（需要 tabbit-cli + 登录态）；
探测不到插件时自动退回 yt-dlp，不会让命令失败。

Images are stored under photos/<id>/ and frames keep full resolution so you can
zoom into light and pose details.

Set marks on items:
    picked         你手动勾选的（默认保留，不会因为重新抓取被删）
    auto           按清晰度/站位自动筛出的一帧
    video_pick     视频选中但没有手动勾选时的兜底代表帧

Re-running an author URL only fetches what's new.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import paths  # noqa: E402
import photo_detect  # noqa: E402
from analyze import analysis_payload  # noqa: E402
from collectors import resolve  # noqa: E402
from figure import analyze as figure_analyze  # noqa: E402

ROOT = paths.LIB               # 画廊静态页所在目录（items.json 里的 images 相对它的父级，见 paths.resolve_rel）
PHOTOS = paths.photos_root()
DATA = paths.data_root()
DL = paths.downloads_root()
CONFIG = ROOT / "config.json"

FRAMES_DEFAULT = 12  # 每个视频默认最多留几张图
FRAMES_CAP = 40      # 再多会把一条长视频拆得只剩边角料


def cfg():
    base = {"ytdlp": "yt-dlp", "ffmpeg": "ffmpeg"}
    if CONFIG.exists():
        base.update(json.loads(CONFIG.read_text()))
    return base


def load_items():
    p = DATA / "items.json"
    if not p.exists():
        shutil.copy(DATA / "items.seed.json", p)
    return p, json.loads(p.read_text())


def save_items(p, items):
    """临时文件 + 原子替换：server 和清理扫描随时在读这个文件，不能读到写了一半的。"""
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=2), "utf-8")
    os.replace(tmp, p)


def probe_video(ffmpeg, path):
    """不用 ffprobe（精简版 ffmpeg 不带），直接从 ffmpeg 的 stderr 读时长和分辨率。"""
    r = subprocess.run([ffmpeg, "-hide_banner", "-i", path], capture_output=True, text=True)
    err = r.stderr
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", err)
    dur = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else 0
    v = re.search(r"Video:.*?\s(\d{2,5})x(\d{2,5})", err)
    w, h = (int(v[1]), int(v[2])) if v else (0, 0)
    return {"w": w, "h": h, "dur": dur}


def person_flags(path):
    """人物优先排序用：有没有人、脸占多大、是不是大头特写。图鉴里人像排前面。"""
    f = figure_analyze(path)
    return {"people": f["people"], "face": f["face"], "body": f["body"], "head": f["head"]}


def photo_frames(paths_, label="", people_only=True):
    """丢掉没有人/是截图信息图的画面，只留摄影素材。

    视频里选出来的画面优先收有人的（图鉴以人像为主），但整条一个都没有时，
    风景、静物照也留——它们是摄影师真正拍下来的照片。图文帖的图片走同一个筛子。
    """
    out, retry = [], []
    for p in paths_:
        f = figure_analyze(p)
        if f["keep"]:
            out.append(p)
        elif not f["people"]:
            retry.append(p)
        else:
            print(f"  {label} 丢掉 {Path(p).name}：{f['why']}", file=sys.stderr)
    if not out and people_only:
        for p in retry:
            print(f"  {label} 没有人像，留下 {Path(p).name}（风景/静物）", file=sys.stderr)
            out.append(p)
    return out


def _pick_shortlist(acc, shots, want):
    """先看 3 倍候选再过人脸判据，按最初的时间顺序挑够 want 张。

    检测器给每个 shot 打了分，但排序会让同一个人/同一处场景扎堆排在前面；
    多给一些候选，筛完后仍按视频里的先后取，一个视频里的画面才不全是同一个瞬间。
    """
    order = {id(s): i for i, s in enumerate(shots)}

    def by_time(s):
        return order.get(id(s), 0)

    picked = sorted(acc, key=lambda s: -(s["nima"] + 10 * s["gain"]))[: want * 3]
    out = [s["frames"][0] for s in sorted(picked, key=by_time)]
    print(f"  候选 {len(picked)} 段 / 共 {len(acc)} 段（最多留 {want}）", file=sys.stderr)
    return out


def extract_frames(ffmpeg, video, outdir, want, log=lambda *x: print(*x, file=sys.stderr)):
    """视频里只收真正的摄影作品：静止画面触发 + NIMA 审美 + CLIP 摄影判别（见 photo_detect.py）。

    整片没有静止摄影作品（运镜、手持）时，photo_detect 会按分数兜底挑一帧。
    同一张照片被切成几段静止时只留一张；最后再过一遍 figure：没有人/信息图不要。
    返回 [(路径, 人物标记)] 和视频信息。
    """
    info = probe_video(ffmpeg, video)
    dur = info["dur"] or 0
    if dur < 1.0:
        return [], info
    with tempfile.TemporaryDirectory(prefix="frames-") as wd:
        acc, shots = photo_detect.detect(ffmpeg, video, wd, log=log)
        acc = photo_detect.dedupe(acc, log=log)
        cand = _pick_shortlist(acc, shots, want)
        keep = set(photo_frames(cand, f"{Path(video).parent.name}/"))
        final = []
        outdir.mkdir(parents=True, exist_ok=True)
        for src in cand:
            if src not in keep:
                continue
            dest = outdir / f"f{len(final):02d}.jpg"
            shutil.copy(src, dest)
            final.append((dest, person_flags(dest)))
    return final, info


def store_images(files, outdir, label):
    """图文帖：原图过一遍人像筛子，留下来的按 fNN.jpg 编号存进 outdir。"""
    kept = photo_frames(files, label)
    if not kept:
        return []
    outdir.mkdir(parents=True, exist_ok=True)
    final = []
    for i, src in enumerate(kept):
        dest = outdir / f"f{i:02d}.jpg"
        shutil.copy(src, dest)
        final.append((dest, person_flags(dest)))
    return final


def ingest_post(a, ffmpeg, post, item):
    """采集器把媒体落到磁盘之后的事：抽帧/筛图 → 写条目。返回入库张数（0 = 不入库）。"""
    outdir = PHOTOS / post.id
    if post.video:
        frames, info = extract_frames(ffmpeg, post.files[0], outdir, a.frames)
        width, height, duration = info["w"], info["h"], info["dur"]
    else:
        frames = store_images(post.files, outdir, post.id)
        width, height, duration = post.width, post.height, 0.0
    if not frames:
        print(f"  {post.id}: 没有可用的摄影画面，不入库", file=sys.stderr)
        shutil.rmtree(outdir, ignore_errors=True)
        return 0

    rel = [f"photos/{post.id}/{p.name}" for p, _ in frames]
    flags = {r: f for r, (_, f) in zip(rel, frames, strict=False)}
    item.update({
        "id": post.id, "author": post.author, "platform": a.platform or post.platform,
        "source_url": post.source_url, "title": post.title or "", "images": rel,
        "width": width, "height": height, "duration": round(duration, 1),
        "marks": {r: "auto" for r in rel}, "tags": {},
        "note_why": item.get("note_why") or "",
        "review": True, "people": flags,
    })
    first = paths.resolve_rel(rel[0])
    item.update(analysis_payload(first, ROOT))
    if not item["width"]:
        im = Image.open(first)
        item.update({"width": im.width, "height": im.height})
    print(f"  {post.id}: {len(rel)} 张 @ {item['width']}x{item['height']}")
    return len(rel)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("url", nargs="?", default="https://www.douyin.com/favorites",
                    help="链接；配合 --favorites 时可以省略")
    ap.add_argument("--limit", type=int, default=20, help="作者主页/收藏最多抓多少条")
    ap.add_argument("--frames", type=int, default=FRAMES_DEFAULT, help="每个视频最多保留几个画面")
    ap.add_argument("--cookies")
    ap.add_argument("--browser", default="chrome")
    ap.add_argument("--platform", default="")
    ap.add_argument("--keep-files", action="store_true", help="保留原始视频")
    ap.add_argument("--reanalyze", action="store_true", help="对已有条目不重新下载，只补分析")
    ap.add_argument("--favorites", action="store_true", help="抓我抖音收藏里的视频（新→旧，只抓没入库的）")
    a = ap.parse_args()
    a.frames = max(1, min(a.frames, FRAMES_CAP))
    c = cfg()

    DATA.mkdir(exist_ok=True)
    PHOTOS.mkdir(exist_ok=True)
    DL.mkdir(exist_ok=True)
    index_path, items = load_items()
    by_id = {i["id"]: i for i in items}
    ffmpeg = c["ffmpeg"]

    if a.reanalyze:
        for i in items:
            # 库里可能有图已被删掉的条目（清理、归档、克隆时丢文件），只算还存在的图
            imgs = [r for r in i.get("images", []) if paths.resolve_rel(r).exists()]
            if imgs:
                i.update(analysis_payload(paths.resolve_rel(imgs[0]), ROOT))
                i["people"] = {r: person_flags(paths.resolve_rel(r)) for r in imgs}
        index_path.write_text(json.dumps(items, ensure_ascii=False, indent=2))
        print(f"已重新分析 {len(items)} 条")
        return

    col = resolve(a.url, ytdlp=c["ytdlp"], cookies=a.cookies, browser=a.browser)
    refs = col.discover(a.url, a.limit, favorites=a.favorites)
    fresh = [r for r in refs if r.id not in by_id]
    print(f"{col.name}：发现 {len(refs)} 条，其中新作品 {len(fresh)} 条", file=sys.stderr)
    if not fresh:
        print("没有新作品", file=sys.stderr)

    added = 0
    for ref in fresh:
        if col.max_per_run and added >= col.max_per_run:
            print(f"{col.name} 一次最多 {col.max_per_run} 条，剩下的下次再跑", file=sys.stderr)
            break
        if added:
            col.pause()
        work = DL / col.name / ref.id
        try:
            post = col.fetch(ref, work)
        except SystemExit as ex:
            print(f"  跳过 {ref.id}：{str(ex)[:160]}", file=sys.stderr)
            continue
        if post is None:
            continue
        item = by_id.setdefault(ref.id, {})
        if ingest_post(a, ffmpeg, post, item):
            added += 1
        else:
            by_id.pop(ref.id, None)
        if not a.keep_files:
            shutil.rmtree(work, ignore_errors=True)
        # 每条落盘：浏览器桥接随时可能断，已经做好的不能因为一次失败全丢
        save_items(index_path, list(by_id.values()))

    save_items(index_path, list(by_id.values()))
    print(f"新增 {added}，共 {len(by_id)} 条")
    print("刷新图鉴：./open.sh", file=sys.stderr)


if __name__ == "__main__":
    main()
