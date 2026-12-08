#!/usr/bin/env python3
"""配合定时任务里的 Agent 使用：列出待标注条目、写回标注结果。

    python triage.py pending [--limit 5]      # 待标注条目（没有 tags 的），输出 JSON
    python triage.py show <id>                # 单条详情 + 图片绝对路径
    python triage.py apply <tags.json>        # 把 Agent 写的标注合并进 items.json
    python triage.py purge [--dry-run]        # 逐张过 figure.py，非摄影画面删掉

tags.json 格式：
    {"<id>": {"tags": {"light": ["窗光", ...], ...}, "note_why": "……", "title": "短标题", "keep": true}}
只接受 schema.json 里已有的标签，未知标签会被丢掉并提示。
keep=false 表示这条不是值得学的照片（讲课画面、科技测评之类），会从库里移除。
"""
import argparse
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import paths  # noqa: E402

ROOT = paths.LIB
DATA = paths.data_root()
PHOTOS = paths.photos_root()
from figure import analyze as figure_analyze  # noqa: E402


def load(name):
    # schema.json 是代码资产（标签词表），永远在 lib/data；items.json 是个人数据
    src = paths.SCHEMA if name == "schema.json" else DATA / name
    return json.loads(src.read_text())


def save_items(items):
    p = paths.items_path()
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=2))
    tmp.replace(p)


def pending(items, limit):
    out = []
    for i in items:
        if i.get("tags") and len(i["tags"]) >= 3:
            continue
        imgs = i.get("images") or []
        out.append({
            "id": i["id"], "author": i.get("author"), "title": i.get("title"),
            "platform": i.get("platform"), "source_url": i.get("source_url"),
            "analysis": {k: i.get(k) for k in ("width", "height", "duration", "brightness",
                                               "contrast", "warmth", "saturation", "sharp")},
            # 所有帧都给出，Agent 自己决定看哪张（视频帧通常只看 1~2 张就够）
            "images": [paths.resolve_rel(p).as_posix() for p in imgs],
        })
    return out[:limit] if limit else out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["pending", "show", "apply", "purge"])
    ap.add_argument("arg", nargs="?")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--dry-run", action="store_true", help="只列出会删的画面，不动文件")
    a = ap.parse_args()
    items = load("items.json")

    if a.cmd == "purge":
        kept, gone = 0, 0
        for i in items:
            if not i.get("images"):
                kept += 1
                continue
            ok = []
            for rel in i.get("images") or []:
                f = figure_analyze(paths.resolve_rel(rel))
                if f["keep"]:
                    ok.append(rel)
                    continue
                gone += 1
                print(f"- {i['id']}/{Path(rel).name}  {f['why']}", file=sys.stderr)
                if not a.dry_run:
                    paths.resolve_rel(rel).unlink(missing_ok=True)
            if ok:
                kept += 1
            else:
                print(f"- {i['id']}  一张都不剩，整条移除", file=sys.stderr)
                if not a.dry_run:
                    shutil.rmtree(PHOTOS / i["id"], ignore_errors=True)
            i["images"] = ok
        if not a.dry_run:
            save_items([i for i in items if i["images"]])
        print(f"保留 {kept} 条，删掉 {gone} 张", file=sys.stderr)
        return

    if a.cmd == "pending":
        print(json.dumps(pending(items, a.limit), ensure_ascii=False, indent=1))
        return

    if a.cmd == "show":
        hit = [i for i in items if i["id"] == a.arg]
        if not hit:
            raise SystemExit(f"库里没有 {a.arg}")
        i = dict(hit[0])
        i["images"] = [paths.resolve_rel(p).as_posix() for p in i.get("images", [])]
        print(json.dumps(i, ensure_ascii=False, indent=1))
        return

    if not a.arg:
        raise SystemExit("apply 需要一个 json 文件")
    patch = json.loads(Path(a.arg).read_text())
    schema = load("schema.json")["dimensions"]
    known = {k: set(v["tags"]) for k, v in schema.items()}
    by_id = {i["id"]: i for i in items}
    kept, dropped, warn = 0, [], []
    for vid, p in patch.items():
        item = by_id.get(vid)
        if item is None:
            warn.append(f"{vid} 不在库里，忽略")
            continue
        if p.get("keep") is False:
            dropped.append(vid)
            continue
        tags = {}
        for dim, vals in (p.get("tags") or {}).items():
            if dim not in known:
                warn.append(f"{vid}: 未知维度 {dim}")
                continue
            good = [v for v in vals if v in known[dim]]
            bad = [v for v in vals if v not in known[dim]]
            if bad:
                warn.append(f"{vid}/{dim}: 不在 schema 里的标签 {bad}")
            if good:
                tags[dim] = good
        if tags:
            item["tags"] = tags
        if p.get("note_why"):
            item["note_why"] = p["note_why"].strip()
        if p.get("title"):
            item["title"] = p["title"].strip()
        kept += 1

    if dropped:
        ds = set(dropped)
        items = [i for i in items if i["id"] not in ds]
        for vid in ds:
            shutil.rmtree(PHOTOS / vid, ignore_errors=True)
    save_items(items)
    print(f"写回 {kept} 条，移除 {len(dropped)} 条，共 {len(items)} 条", file=sys.stderr)
    for w in warn:
        print("  ! " + w, file=sys.stderr)


if __name__ == "__main__":
    main()
