#!/usr/bin/env python3
"""阈值复核：改了 photo_detect 的判据之后，跑一遍两个基准集看通过率怎么变。

    .venv/bin/python -I scripts/verify_thresholds.py              # 两个集全跑
    .venv/bin/python -I scripts/verify_thresholds.py --set synth  # 合成集（ground truth 已知，推荐）
    .venv/bin/python -I scripts/verify_thresholds.py --set tc     # 只跑 threshold_check
    .venv/bin/python -I scripts/verify_thresholds.py --limit 10   # 每个集只跑前 10 张（快测）
    .venv/bin/python -I scripts/verify_thresholds.py --csv out.csv

两个基准集：
    lib/threshold_check/   100 张图库照片（picsum.photos）——测**误收率**
    lib/pq_check/          216 段教学视频静帧——测**人像判别力**与课件拦截

⚠️ 判读时必须知道的两件事：
1. `lib/threshold_check/scores.csv` 里的 CLIP 差值是用一份**已丢失的私有权重**算的，
   和任何标准 LAION ViT-B/16 都对不上（相关性仅 0.67）。所以本脚本只拿它比 **NIMA**
   （偏差应 ≤ 0.005），CLIP 那一列不作为回归基准。
2. 两个图集都有版权问题（pq_check 是别人 YouTube 视频的截帧，threshold_check 来自
   Unsplash 图源且不允许批量分发），已 gitignore。仓库里没有图，脚本会提示你先跑
   `scripts/fetch_benchmarks.py`（若该脚本存在）或自备图片。
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib" / "scripts"))

import paths  # noqa: E402
import photo_detect as pd  # noqa: E402

TC = ROOT / "lib" / "threshold_check"
PQ = ROOT / "lib" / "pq_check"
SYNTH = ROOT / "lib" / "synth_check"

#: pq_check 里肉眼复核确认的已知误收 / 已知漏收（见 lib/pq_check/说明.md）
PQ_KNOWN_FALSE_ACCEPT = ("01782.9s", "01570.0s", "00130.5s", "00136.2s", "00165.0s", "00170.8s")
PQ_KNOWN_FALSE_REJECT = ("00166.8s", "00656.0s", "01131.4s", "01469.3s")


def images(d: Path, limit: int | None) -> list[Path]:
    """threshold_check 的图在 passed/ rejected/ 子目录里，pq_check 直接放在根下。"""
    fs = sorted(p for p in d.rglob("*.jpg") if p.is_file())
    return fs[:limit] if limit else fs


def score(fs: list[Path]) -> list[dict]:
    nima = pd.nima_model()
    oc, pre, tok = pd.clip_model()
    rows = []
    for i in range(0, len(fs), 24):
        chunk = fs[i:i + 24]
        ns, gs, stds, fr = pd.score_frames(nima, oc, pre, tok, chunk)
        for f, n, g, s, fr_ in zip(chunk, ns, gs, stds, fr, strict=True):
            rows.append({"file": f.name, "path": str(f), "nima": round(n, 2), "gain": round(g, 3),
                         "std": round(s, 1), "screen": bool(fr_),
                         "pass": bool(pd.passes(n, g, s, fr_))})
        print(f"  已打分 {min(i + 24, len(fs))}/{len(fs)}", file=sys.stderr)
    return rows


def report_tc(rows: list[dict]) -> None:
    print("\n== threshold_check（100 张图库照片，测误收率）==")
    n = len(rows)
    p = sum(r["pass"] for r in rows)
    print(f"当前判据通过 {p}/{n}")

    ref = TC / "scores.csv"
    if not ref.exists():
        print("（没有 scores.csv，跳过与旧分数对照）")
        return
    old = {r["file"]: r for r in csv.DictReader(ref.open())}
    devs = [abs(r["nima"] - float(old[r["file"]]["nima"])) for r in rows if r["file"] in old]
    if devs:
        print(f"NIMA 与 scores.csv 的偏差：最大 {max(devs):.3f}，中位 {sorted(devs)[len(devs) // 2]:.3f}"
              f"（应 ≤ 0.005；超过说明权重或预处理变了）")
    flips = [r["file"] for r in rows if r["file"] in old
             and (r["pass"] != (old[r["file"]]["passed"] == "1"))]
    print(f"判定与旧表不一致 {len(flips)} 张" + (f"：{', '.join(flips[:12])}" if flips else ""))
    print("注意：CLIP 差值无法复现（私有权重已丢失），判定不一致属预期，只看 NIMA 偏差。")


def report_pq(rows: list[dict]) -> None:
    print("\n== pq_check（教学视频静帧，测人像判别力与课件拦截）==")
    n = len(rows)
    p = sum(r["pass"] for r in rows)
    scr = sum(r["screen"] for r in rows)
    print(f"当前判据通过 {p}/{n}；判为屏幕帧 {scr}/{n}")
    by = {r["file"]: r for r in rows}
    fa = [k for k in PQ_KNOWN_FALSE_ACCEPT if any(f.startswith(k) for f in by)]
    fr = [k for k in PQ_KNOWN_FALSE_REJECT if any(f.startswith(k) for f in by)]
    still_fa = [k for k in fa if any(f.startswith(k) and by[f]["pass"] for f in by)]
    still_fr = [k for k in fr if any(f.startswith(k) and not by[f]["pass"] for f in by)]
    print(f"已知误收 {len(fa)} 张里仍误收 {len(still_fa)} 张：{', '.join(still_fa) or '无'}")
    print(f"已知漏收 {len(fr)} 张里仍漏收 {len(still_fr)} 张：{', '.join(still_fr) or '无'}")


def report_synth(rows: list[dict]) -> None:
    """合成集：ground truth 已知，所以能算精确的误收率 / 漏收率。"""
    print("\n== synth_check（合成集，ground truth 已知）==")
    truth = {r["file"]: r for r in csv.DictReader((SYNTH / "ground_truth.csv").open())}
    by_kind: dict[str, dict[str, int]] = {}
    wrong = []
    for r in rows:
        t = truth.get(r["file"])
        if not t:
            continue
        want = t["label"] == "accept"
        k = by_kind.setdefault(t["kind"], {"n": 0, "ok": 0})
        k["n"] += 1
        if r["pass"] == want:
            k["ok"] += 1
        else:
            wrong.append((r["file"], t["kind"], "误收" if r["pass"] else "漏收", r))

    pos = [r for r in rows if truth.get(r["file"], {}).get("label") == "accept"]
    neg = [r for r in rows if truth.get(r["file"], {}).get("label") == "reject"]
    fa = [r for r in neg if r["pass"]]
    fr = [r for r in pos if not r["pass"]]
    if pos:
        print(f"正样本（真实照片）{len(pos)} 张：收录 {len(pos) - len(fr)}，漏收 {len(fr)}"
              f" → 漏收率 {len(fr) / len(pos) * 100:.1f}%")
    else:
        print("没有正样本")
    if neg:
        print(f"负样本（非照片）  {len(neg)} 张：拒绝 {len(neg) - len(fa)}，误收 {len(fa)}"
              f" → 误收率 {len(fa) / len(neg) * 100:.1f}%")
    else:
        print("没有负样本")

    print("\n按类型：")
    for kind, k in sorted(by_kind.items()):
        print(f"  {kind:18s} {k['ok']:>3}/{k['n']:<3} 正确")

    if wrong:
        print("\n判错的：")
        for f, kind, what, r in wrong:
            print(f"  {what}  {f:34s} {kind:18s} "
                  f"NIMA {r['nima']:5.2f}  gain {r['gain']:+.3f}  std {r['std']:5.1f}"
                  f"  屏幕帧={'是' if r['screen'] else '否'}")

    hard = by_kind.get("slide_with_photo")
    if hard:
        print(f"\n注：slide_with_photo（幻灯片里嵌真实照片）是**已知难点**，原 pq_check 的 6 个"
              f"「已知误收」全是这一类，几何特征实测分不开。这里 {hard['ok']}/{hard['n']} 正确，"
              f"被收录属于已知误收，不是新 bug。")
    print("注：talk（口播）是本套里最弱的负样本——人形是画的色块，"
          "不像真实口播画面，只保留了「字幕条 + 低细节背景」这两个特征。")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", choices=["tc", "pq", "synth"], help="只跑一个集")
    ap.add_argument("--limit", type=int, help="每个集只跑前 N 张（快测）")
    ap.add_argument("--csv", help="把逐张结果写到 CSV")
    a = ap.parse_args()

    print(f"判据：std ≥ {pd.MIN_STD} 且 NIMA ≥ {pd.NIMA_MIN} 且非屏幕帧，且"
          f"（gain ≥ {pd.GAIN_MIN} 或（gain ≥ {pd.GAIN_ALT} 且 NIMA ≥ {pd.NIMA_ALT}）"
          f" 或（gain ≤ {pd.GAIN_LOWGAIN} 且 NIMA ≥ {pd.NIMA_LOWGAIN}））")
    print(f"模型：{paths.models_path()}")

    all_rows: list[dict] = []
    for key, d, rep in (("synth", SYNTH, report_synth), ("tc", TC, report_tc), ("pq", PQ, report_pq)):
        if a.set and a.set != key:
            continue
        if key == "synth":
            gt = d / "ground_truth.csv"
            if not gt.exists():
                print("\n== synth_check：还没生成 ==\n"
                      "  先跑：.venv/bin/python -I scripts/make_benchmark.py", file=sys.stderr)
                continue
            names = [r["file"] for r in csv.DictReader(gt.open())]
            fs = [d / n for n in names if (d / n).exists()]
        else:
            fs = images(d, a.limit)
        if not fs:
            print(f"\n== {d.name}：没有图片 ==\n"
                  f"  图集已 gitignore（版权原因），仓库里不带图。"
                  f"自备图片放到 {d}/ 再跑。", file=sys.stderr)
            continue
        print(f"\n打分 {d.name}：{len(fs)} 张", file=sys.stderr)
        rows = score(fs)
        for r in rows:
            r["set"] = key
            if key == "synth":
                # ground_truth.csv 里存的是带子目录的相对路径（photos/p0010.jpg）
                r["file"] = str(Path(r["path"]).relative_to(d))
        all_rows += rows
        rep(rows)

    if a.csv and all_rows:
        with open(a.csv, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["set", "file", "nima", "gain", "std", "screen", "pass"])
            w.writeheader()
            w.writerows(all_rows)
        print(f"\n逐张结果 → {a.csv}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
