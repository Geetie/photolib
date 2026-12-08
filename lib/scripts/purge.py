#!/usr/bin/env python3
"""按现在的收录标准和图鉴需要，清理一次已有的库。

    python purge.py --dry-run   # 只报告，不改
    python purge.py             # 备份 items.json 后执行

做的事：
  - 时间过短/画面几乎不动、没截出真正照片的视频条目 → 移进 data/archive/
  - 同一张照片被重复收录（感知哈希几乎一样）→ 只留一张
  - 空白/纯色、读不出来的图 → 删
  - 没有人物的纯风景图 → 删（图鉴以人像为主；库里一张人像都没有时不删）
  - 没有图的条目、不存在的图片路径 → 移进 data/archive/ 或从列表去掉
  - 补上人物标记 people{}
之后按保留的图重算分析数值；不再被引用的图片文件一并删除。
手动勾选过（marks 里不是 auto）的图不会被删。
"""
import argparse
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import paths  # noqa: E402
import imagehash  # noqa: E402
from analyze import analysis_payload  # noqa: E402
from figure import analyze as figure_analyze  # noqa: E402
from photo_detect import framey  # noqa: E402

DUP_HASH = 6
MIN_STD = 8.0


def load():
    return json.loads(paths.items_path().read_text())


def std_of(p):
    im = Image.open(p).convert("L").resize((96, 64))
    return float(np.asarray(im, np.float32).std())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    items = load()
    final, archive, report = [], [], []
    any_people = any(figure_analyze(paths.resolve_rel(r))["people"] for it in items for r in it.get("images", [])
                     if paths.resolve_rel(r).exists())
    # 人像优先：库里有人像时，没有人物的风景/静物清出去；一张人像都没有就都留着
    people_first = any_people

    for it in items:
        vid = it.get("id")
        if not it.get("images"):
            final.append(it)  # 手写笔记条目，本来就没图
            continue
        # 旧版按固定帧数截取的条目：一屏十二帧、整段视频，不是照片
        if it.get("duration") and len(it["images"]) >= 10:
            report.append(f"归档 {vid}「{(it.get('title') or '')[:24]}」：整段视频截成 {len(it['images'])} 帧")
            archive.append(it)
            continue
        imgs, seen = [], []  # 只在同一条目内查重：跨条目删掉的图会让两边都断链
        for r in it["images"]:
            p = paths.resolve_rel(r)
            pinned = it.get("marks", {}).get(r) not in (None, "auto")  # 手动勾选的图不动
            if not p.exists():
                report.append(f"去掉路径 {r}：文件不存在")
                continue
            if not pinned:
                try:
                    if std_of(p) < MIN_STD:
                        report.append(f"删 {r}：空白/纯色")
                        continue
                    if framey(Image.open(p)):
                        report.append(f"删 {r}：整帧是屏幕/幻灯片/软件窗口")
                        continue
                    f = figure_analyze(p)
                except Exception as ex:
                    report.append(f"去掉路径 {r}：读不出来（{ex}）")
                    continue
                if not f["keep"] and not (f["why"] == "没有人" and not people_first):
                    report.append(f"删 {r}：{f['why']}")
                    continue
                h = imagehash.phash(Image.open(p))
                twin = next((o for o, oh in seen if int(h - oh) <= DUP_HASH), None)
                if twin:
                    report.append(f"删 {r}：和 {twin} 是同一张")
                    continue
            seen.append((r, imagehash.phash(Image.open(p))))
            imgs.append(r)
        if not imgs:
            report.append(f"归档 {vid}「{(it.get('title') or '')[:24]}」：没有可用的图")
            archive.append(it)
            continue
        it["images"] = imgs
        it["marks"] = {r: m for r, m in it.get("marks", {}).items() if r in imgs}
        it["people"] = {r: _flags(paths.resolve_rel(r)) for r in imgs}
        it.update(analysis_payload(paths.resolve_rel(imgs[0]), ROOT))
        final.append(it)

    referencing = {}
    for it in final:
        for r in it["images"]:
            referencing[r] = referencing.get(r, 0) + 1
    orphans = sorted({p for p in paths.photos_root().glob("*/*.jpg")
                      if f"photos/{p.parent.name}/{p.name}" not in referencing})

    for line in report:
        print(line)
    print(f"条目 {len(items)} → {len(final)}，归档 {len(archive)}，清理图片文件 {len(orphans)}")
    if a.dry_run:
        print("（dry-run，未改动）")
        return

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    shutil.copy(paths.items_path(), paths.data_root() / f"items.json.bak-{stamp}")
    if archive:
        ad = paths.archive_root()
        ad.mkdir(exist_ok=True)
        apath = ad / "items.json"
        old = json.loads(apath.read_text()) if apath.exists() else []
        apath.write_text(json.dumps(old + archive, ensure_ascii=False, indent=2), "utf-8")
    for p in orphans:
        p.unlink()
    for d in {p.parent for p in orphans}:
        if not any(d.iterdir()):
            d.rmdir()
    paths.items_path().write_text(json.dumps(final, ensure_ascii=False, indent=2), "utf-8")
    print(f"完成；备份 data/items.json.bak-{stamp}")


def _flags(p):
    f = figure_analyze(p)
    return {"people": f["people"], "face": f["face"], "body": f["body"], "head": f["head"]}


if __name__ == "__main__":
    main()
