# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A local "photography reference library" for one user (photographer learning on an R6 Mark II; portraits first, nature secondary). It pulls videos / image posts from Douyin, YouTube, X, Instagram etc., keeps only the frames that are genuinely photographs (not talking-head frames, screenshots or PPTs), computes measurable image stats, and shows everything in a static gallery page. No build step. Python ≥3.11 (本机实测 3.13.12), 依赖装在 `.venv`.
User-facing docs (Chinese) live in `使用说明.md`; 设计规范在 `DESIGN.md`; 阈值依据在 `docs/阈值校准.md`; 标注规范在 `docs/标注规范.md`.

## Commands

Always run Python with `-I` and the project venv (`.venv`, Python ≥3.11). Without `-I`, scripts import modules from cwd and from untrusted download dirs.

```bash
./add.sh "<link>"                 # ingest one video/post, or a creator page (new items only)
./add.sh "<link>" --frames 8      # max frames kept per video (default 12, cap 40)
./add.sh "<link>" --limit 10      # creator page: max items (default 20)
./add.sh "<link>" --keep-files    # keep downloaded video
./add.sh --favorites --limit 20   # my own Douyin favourites (new first, only ids not in the library yet)
./add.sh --reanalyze "<link>"     # recompute stats for existing items, no download
./open.sh                         # serve lib/ on :8777 and open the gallery in the browser

.venv/bin/python -I lib/scripts/photo_detect.py VIDEO --out DIR   # standalone photo-frame detection
.venv/bin/python -I lib/scripts/figure.py IMAGE                   # people / screenshot gate on one image
.venv/bin/python -I lib/scripts/analyze.py IMAGE                  # brightness/contrast/warmth/sharpness stats
.venv/bin/python -I lib/scripts/douyin.py info <id|url>           # Douyin detail (title, author, images, video URL)
.venv/bin/python -I lib/scripts/douyin.py favorites [self]        # ids of my favourites (new → old); the browser program clicks the「收藏」tab, then the page lands on showTab=favorite_collection
.venv/bin/python -I lib/scripts/triage.py pending|show|apply|purge  # agent-assisted tagging / cleanup
.venv/bin/python -I lib/scripts/purge.py --dry-run   # library-wide cleanup: dups, blanks, no-person, legacy items

# 统一入口（photolib 命令）
.venv/bin/python -I lib/scripts/cli.py collectors   # 列出采集器及可用性
.venv/bin/python -I lib/scripts/cli.py paths        # 当前数据布局
.venv/bin/python -I lib/scripts/cli.py ingest|triage|purge|serve ...

# 设计规范与基准集
npx --yes @google/design.md lint DESIGN.md                      # 设计规范校验（必须 0 error / 0 warning）
.venv/bin/python -I scripts/sync_design_tokens.py                # DESIGN.md → lib/index.html 的 CSS 变量
.venv/bin/python -I scripts/sync_design_tokens.py --check        # 只检测漂移
.venv/bin/python -I scripts/make_benchmark.py                    # 生成合成基准集（可复现）
.venv/bin/python -I scripts/verify_thresholds.py --set synth     # 阈值复核（误收率/漏收率）
.venv/bin/python -m pytest                                       # 快测（不碰模型权重、不联网）
```

yt-dlp and ffmpeg paths are in `lib/config.json` (a trimmed ffmpeg with **no ffprobe** — durations come from `ffmpeg -i` stderr, see `ingest.probe_video`).

## Pipeline

`./add.sh` → `lib/scripts/ingest.py`.

- Routing: `collectors.resolve(url)` 按 `matches()` + `available()` 挑采集器。`ytdlp`（`matches` 恒 True）是默认兜底；`douyin_tabbit` 是可选插件，探测不到 `~/.local/bin/tabbit-cli` 就自动禁用、抖音链接退回 yt-dlp。第三方采集器走 entry point `photolib.collectors`。Creator pages only fetch ids not already in `data/library/items.json`.
- **Douyin is special**: yt-dlp gets 403, so the `douyin_tabbit` plugin (wrapping `lib/scripts/douyin.py`) drives the user's logged-in tabbit browser (`~/.local/bin/tabbit-cli`, task `photoshot-douyin`) to fetch `aweme_detail` from the page context, then downloads media with plain HTTP + Referer. For image posts use `images[].url_list` (no watermark, full size); `download_url_list` carries the `tplv-dy-water-v2` watermark. Stripping the `tplv-dy-aweme-images` template from `uri` returns 403. One detail request per item.
- **Risk control on Douyin** (user's own account — never loosen without asking): single-threaded, `DOUYIN_MAX = 20` items per run, `douyin_gap()` sleeps 8–15 s between creator-page items, read-only.
- Video ingest (`extract_frames`): detect photo segments → `photo_detect.dedupe` → `figure.photo_frames` gate over the whole candidate list (people preferred; landscape/object photos kept only when the video has no people at all) → copy the chosen full-resolution frame → `photos/<id>/fNN.jpg`. Videos shorter than 1.0 s are skipped (a single flash is not a photo). Item metadata (`data/library/items.json`) gets `analysis_payload()` from `analyze.py`, a `marks` entry per image (`auto`) and `people: {rel: {people, face, body, head}}` from `figure` (the gallery sorts portraits first from this; `--reanalyze` refreshes it).
- Image posts: download each webp, convert to jpg (quality 95), keep the people-first survivors, renumber them `fNN.jpg`.

## Photo detection (`photo_detect.py`) — the core

Two stages:

1. `scan()`: whole video piped as 8.4 fps, 96×64 grayscale rawvideo (frame `i` time = `(i+0.5)/fps`). The ffmpeg `tile` filter scrambles frames on long videos — do not use it. `still_runs()` finds segments that differ by ≤ `TAU` per adjacent frame, without a cut, bright, ≥ `MIN_LEN`.
2. Content: `clip_frames()` decodes each still segment once (`-ss t0` then sequential `-t`), `pick_targets()` keeps the `per_run` frames closest to the segment median (long runs > 3 s get `per_run + 2`; picking happens inside `clip_frames(pick=…)` over the decoded file list, because ffmpeg's `s%03d` numbering is not contiguous — never index `range(len(fs))` yourself), then NIMA (AVA aesthetic, timm InceptionResNetV2 from `lib/models/NIMA_*.pth`) and LAION CLIP ViT-B/16 (`lib/models/ck.safetensors`, `force_quick_gelu=True`) score every frame individually. `clip_gain()` embeds each prompt separately and takes `max(POS sims) − max(NEG sims)`; `POS`/`NEG` are dicts of named 1-line prompts (portrait / cinematic / candid / street / product vs slide / slide2 / note / talk / chat / blank / screencast / diagram). A frame passes (`passes()`) when grey std ≥ `MIN_STD` (not blank) **and** NIMA ≥ `NIMA_MIN` (5.2) **and** (gain ≥ `GAIN_MIN` 0.06 **or** gain ≥ `GAIN_ALT` 0.02 with NIMA ≥ `NIMA_ALT` 5.8 **or** gain ≤ `GAIN_LOWGAIN` 0.010 with NIMA ≥ `NIMA_LOWGAIN` 6.28) **and** it is not a screen frame. The third channel rescues environmental portraits whose CLIP gain sits near zero (measured on pq: portraits at gain +0.003…+0.010, NIMA 6.28–6.43); the 6.28 line deliberately excludes the Sugimoto book spread at 6.22/+0.005.
3. Screen test (`framey()`): tutorial slides are *designed* images — dark-template PPT pages score NIMA ≈ 6.35–6.6 and gain +0.03…+0.06, above real photos in the library (pqJQnzHL2rM photographs: NIMA 5.3–6.5, some gain only +0.044). NIMA/CLIP cannot separate them (tried CLIP ViT-L/14 via transformers — no better; linear score combinations — no separator). What does separate them is layout: `crop_pad()` mimics NIMA's center crop, `boxes()` finds near-uniform bright rectangles that touch the frame edge (slide pages, software windows) and `screen_margin()` measures an edge-connected flat colour band ≥ 30% of the frame; either one marks the frame as a screen. Verified: 0/13 library photos flagged, 8/12 pq lecture frames (43–70 s) flagged. The best passing frame per shot is kept; if none passes the shot keeps its best frame for inspection. **Do not go back to median-aggregation**: one photo shown for 20 s gets split into several still runs, and the median averages the genuine photo away. `dedupe()` drops the same photo repeated across runs (phash Hamming ≤ `DUP_HASH` 6, at most `MAX_REPEAT` 1 — one image, one entry; 5 near-identical frames 26 s apart were all kept before this was tightened). No accepted shot → `wide_grab` fallback picks one frame anyway.

Calibration notes (measured 2026-11-10 on 1080p Douyin samples, extreme case = a long video with many inserted photos): photos inserted in videos NIMA ≈ 5.86–6.27, gain +0.09…+0.14; PPT slides, talking heads, normal footage NIMA ≤ 5.4, gain ≤ +0.04 (one PPT run at 43.7 s scores NIMA 6.2 but gain −0.001 — NIMA alone cannot separate them). Blank / solid-colour runs have grey std ≤ 2–25 (e.g. 47.6 s NIMA 4.8 but std 20 — it is still a slide; keep `MIN_STD` low). Library stock photos (`lib/threshold_check/`): at the 2026-11-10 revised thresholds 46/100 pass; the old-label 25 passing stock photos were all verified genuine by eye (no false accepts). Review sets: `lib/threshold_check/` (100 stock photos, passed/rejected + scores.csv + 说明.md re-labelled to the current thresholds), `lib/pq_check/` (216 still segments of a long tutorial, with verdicts and per-frame notes; source `/private/tmp/proto/pq.mp4`).

Known residual false accepts, pq eye-review 2026-11-10 (accepted, not fixable with cheap features): designed pages whose inner photo dominates — 01782.9s magazine spread, 01570.0s minimal poster, 00130.5s/00136.2s collage slides, 00165.0s title slide, 00170.8s masked graphic. Five geometry/text routes (edge-connected bright-flat margin, bright-uniform fraction, edge flood-fill wrap, glyph counting, page-margin boxes) were measured against these and all overlap with bright-background portraits — do not retry them without a new feature. Genuine portraits still missed (CLIP gain +0.003…+0.017 below the channel-3 line while staying under NIMA 6.28): 00166.8s, 00656.0s, 01131.4s, 01469.3s.

Speed: ~15 s per minute of 1080p video (scan ≈ 6 s / 76 s clip + ~0.4–0.6 s per still segment). NIMA runs on CPU (faster than MPS here); per-frame seek+dump is ~1.4–1.8 s so never extract frames one-by-one.

## Layout

**代码资产 vs 个人数据是分开的**（`lib/scripts/paths.py` 是唯一权威，兼容新旧两种布局）：

- 个人数据（永远不进公开仓库）：`data/library/items.json`、`data/library/photos/`、
  `data/library/downloads/`、`data/library/archive/`。可用 `PHOTOLIB_DATA_DIR` 覆盖。
- 代码资产：`lib/`（页面 + 脚本）、`lib/data/schema.json`（标签词表）、
  `lib/data/items.seed.json`、`lib/models/`（权重，gitignore）、
  `lib/synth_check/`（合成基准集，gitignore，靠 `scripts/make_benchmark.py` 生成）。

`paths.resolve_rel()` 把 items.json 里 `photos/<id>/f00.jpg` 解析成绝对路径，
基准是 `photos_root()` 的父目录，所以新旧布局都对得上。

- `lib/index.html` — 单文件画廊，fetch `data/items.json` + `data/schema.json`，
  由 `open.sh` 经 `server.py` 提供。**设计规范是根目录的 `DESIGN.md`**
  （Google design.md 格式，`npx @google/design.md lint` 必须 0 error / 0 warning）。
  页面 `:root` 里的 token 由 `scripts/sync_design_tokens.py` 从 DESIGN.md 生成，
  **不要手改** `/* DESIGN-TOKENS:BEGIN */…END */` 区块。三条硬规则：
  ① 照片墙每组只给一行文字（解读，最多两行），标签/数值/来源全在灯箱；
  ② 筛选面板默认收起，收起时只显示已选项；
  ③ 强调色 `tertiary` 只用于「当前选中 / 当前这一个」，同屏不超过三处，绝不用作装饰。
  **Dark theme only**（用户定的）：`color-scheme:dark` + 固定 `html` 背景，
  不要加 `prefers-color-scheme` 分支。标题永不截断（用户否过 ellipsis）。
  不用阴影、相纸直角、不做装饰动效（背景光效/颗粒/聚光灯/玻璃反光/呼吸缩放都被否过）。
  Items with `review: true` 不在这里渲染。
- `lib/manage.html` — 管理工作台：加链接（POST `/api/add` 后台跑 ingest.py）、
  待审队列（`review: true`；通过翻转标记，退回删图 + 删条目）、清理候选。
- `lib/scripts/server.py` — 替代 `python3 -m http.server`：静态服务 `lib/`（越界校验）
  + `/photos/` → `paths.photos_root()` + `/data/items.json` → `paths.items_path()`
  （**迁移后 items.json 不在 lib/ 里了，别漏这条映射**），加本地 API
  GET `/api/state`、POST `/api/add` / `/api/review` / `/api/cleanup` / `/api/keep`。
  端口 8777，只绑 127.0.0.1。清理候选只报告，删除只在用户勾选后发生。
- `lib/scripts/collectors/` — 采集器插件：`base.py`（Collector/Ref/Post 协议）、
  `ytdlp.py`（默认兜底）、`douyin_tabbit.py`（可选，探测不到 tabbit-cli 自动禁用）、
  `__init__.py`（注册表 + entry point `photolib.collectors`）。
  采集器只负责**把媒体取回磁盘**；抽帧/打分/筛图/入库都在 `ingest.py`。
- `lib/scripts/ingest.py` — 收录入口。`ingest_post()` 统一处理视频抽帧与图文筛图。
  抖音风控参数（`max_per_run=20`、`pause()` 8–15 秒）在插件里，不在 ingest 里。
- `lib/scripts/cli.py` — `photolib` 统一入口：`ingest|triage|purge|serve|paths|collectors`。
- `lib/scripts/figure.py` — Haar 人脸 + HOG 人形闸，拦截图/信息图。
  `photo_frames()` 优先留有人的，整条都没有人时才留风景/静物。
- `lib/scripts/triage.py` — agent 友好：`pending` 列待标注、`show` 单条详情、
  `apply` 合并标注（只接受 `schema.json` 里的标签）、`purge` 重跑 figure。
- `lib/scripts/purge.py` — 全库清理（备份 items.json、归档到 `data/library/archive/`，
  永不删 `marks` ≠ `auto` 的图）。
- `lib/scripts/douyin.py` — 抖音底层桥接（tabbit-cli）。被 `collectors/douyin_tabbit.py`
  延迟导入；也可直接当 CLI 用（`info` / `fetch` / `list` / `favorites`）。
- `lib/scripts/sources.json` — 定时任务喂给 `./add.sh` 的链接清单。
- `scripts/setup.sh` — 一键搭环境（venv → 依赖 → 4 个模型 + SHA256 → config → 自检）。
- `scripts/migrate_layout.py` — 旧布局 → `data/library/`（先整份备份）。
- `scripts/make_benchmark.py` / `scripts/verify_thresholds.py` — 合成基准集与阈值复核。
- `scripts/sync_design_tokens.py` — DESIGN.md → 页面 CSS 变量。
