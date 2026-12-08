#!/usr/bin/env python3
"""从视频里找出真正的摄影作品，而不是所有出现人的画面。

三步：
  1. 稳定性触发：全片 8fps 缩成 96x64 灰图，相邻帧差别极小的一段 = 镜头里
     放了一张静止的图片（照片、截图、PPT 都满足）。人说话、走动、运镜都不会静止。
  2. 内容判断：把这段里的帧按原分辨率重取出来，用两个开源模型打分：
       NIMA（AVA 人类审美评分，timm InceptionResNetV2）→ 是不是"好看的影像"
       LAION ViT-B/16 CLIP 零样本 → 逐条比较 摄影描述 vs 幻灯片/文档/口播/空白/录屏
     逐帧判断，两者都过线才算摄影作品；截图、说话、空白页、录屏都会被挡掉。
  3. 屏幕判定：一帧若在静态框线外面还带着大片均匀底色（幻灯片页边、软件窗口的
     灰底），它是一块屏幕而不是一张照片，挡掉。
     同一张照片被切成好几段静止时只留一张（dedupe）。

    python photo_detect.py VIDEO --out DIR [--ffmpeg PATH]

输出 JSON：{"duration", "shots": [{t0, t1, nima, gain, accept, frames}], "accepted"}
--out 把通过的帧另存为 jpg。
"""
import argparse
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

MODELS = Path(__file__).resolve().parent.parent / "models"
NIMA_CK = MODELS / "NIMA_InceptionV2_ava-b0c77c00.pth"
CLIP_CK = MODELS / "ck.safetensors"
CLIP_ARCH = "ViT-B-16"

# 每条 prompt 单独算相似度再取最大，比一句笼统的"摄影作品"校准得准（实测 2026-11-10）
POS = {
    "dslr": "a photograph taken with a professional camera",
    "portrait": "a portrait photograph of a person posing for the camera",
    "cinematic": "a cinematic photograph with beautiful lighting and depth of field",
    "candid": "a candid photo of people in a beautiful place",
    "street": "a street or travel photograph",
    "product": "a product photograph with clean lighting",
}
NEG = {
    "slide": "a presentation slide with a title and bullet points",
    "slide2": "a powerpoint slide of a lecture with an example photo and a caption",
    "note": "a screenshot of typed notes or a document with text",
    "talk": "a screenshot of a person talking in a video tutorial",
    "chat": "a screenshot of a chat conversation",
    "blank": "a blank white screen",
    "screencast": "a screen recording of a software interface",
    "diagram": "a whiteboard with a diagram or a flowchart",
}

SCAN_FPS = 8.4        # 扫描帧率
SW, SH = 96, 64       # 扫描分辨率
TAU = 1.0             # 相邻帧平均差 ≤ 它算"静止"（照片硬切进场后差值是 0.0-0.5）
CUT_DIFF = 60.0       # 单帧跳变超过它立刻切断静段（场景切换/黑场）
MIN_LEN = 0.3         # 静段最短秒数（抖音硬切照片常 0.5s）
BRIGHT = 30.0         # 静段必须亮：手机视频常以 0.3-0.8s 全黑开场，黑帧不算
# 接受条件（单帧）：画面不是空白，NIMA ≥ 5.5，且下面一条：
#    CLIP 差值 ≥ 0.06                （照片 +0.07…+0.14）
#    或 差值 ≥ 0.02 且 NIMA ≥ 5.8     （构图特殊、术语不在 prompt 里的好照片）
# 实测：视频里的照片 5.86-6.27 / +0.093…+0.136；PPT、口播定格、普通视频帧 ≤ 5.4 / ≤ +0.04，
# 深色模板课件页最高 5.95 / +0.052（43.7s、65-75s 两段），5.5 / 0.06 是能挡住它的最低线
# （lib/threshold_check 的 100 张图库里 25 张好照片全过，误收的"不知道在拍什么"从 16 张降到 8 张）
NIMA_MIN = 5.2
NIMA_ALT = 5.8
GAIN_MIN = 0.06
GAIN_ALT = 0.02
# 通道3：真人照片里有一批 CLIP 分数贴地（gain ≤0.01）但 NIMA 很高的
# 环境人像。NIMA 下限卡 6.28 是实测线：书中跨页 01850.1s（6.22/+0.005）
# 会被它放进来，所以下限要压住它。所有廉价版面特征（白底平坦区、文字块、
# 贴边色带）都与亮背景真人像重叠，分不开——2026-11-10 实测五条路线全败。
NIMA_LOWGAIN = 6.28
GAIN_LOWGAIN = 0.010
MIN_STD = 8.0         # 灰阶标准差下限：空白页/纯色画面（实测 ≤ 2）不要
MAX_REPEAT = 1        # 同一张图在视频里被切成几段静止、又都过了线时，最多取几张
DUP_HASH = 6          # 感知哈希汉明距离 ≤ 它算同一张图


def duration(ffmpeg, path):
    r = subprocess.run([ffmpeg, "-hide_banner", "-i", path], capture_output=True, text=True)
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", r.stderr)
    return int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else 0.0


def scan(ffmpeg, video, fps=SCAN_FPS, w=SW, h=SH):
    """全片扫描：fps 下缩到 96x64 灰图，原始像素直接走管道，不落盘。

    tile 滤镜在长视频上会把各块混到一起（块里不是连续帧），不能用来拼图；
    逐帧成图又要写几万张 PNG。所以直接读 rawvideo：帧号 i 的时间 = (i+0.5)/fps，
    和全片时间线严格对齐。
    """
    # 每个 CPU 核一个解码线程：多线程解码和单线程结果逐位一致，只是快得多
    # （AV1 长视频单线程一行要几分钟）
    p = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-threads", "0",
                        "-i", video, "-vf",
                        f"fps={fps},scale={w}:{h},format=gray",
                        "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                       capture_output=True, check=True)
    n = len(p.stdout) // (w * h)
    if n == 0:
        return np.zeros((0, h, w), np.float32)
    return np.frombuffer(p.stdout[:n * w * h], np.uint8).reshape(n, h, w).astype(np.float32)


def still_runs(G, fps=SCAN_FPS):
    """静止段：相邻帧差 ≤ TAU、没有跳变、不黑、够长。返回 [(t0, t1, i0, i1)]。

    镜头里放一张照片时硬切进场，之后每一帧都一样（差值 0.0-0.5）；
    运镜、走路、慢推偶尔也会有低差值帧，但连续不到 MIN_LEN 秒。
    t0/t1 是画面稳定的区间，i0..i1（含）是区间内的帧号。
    """
    if len(G) < 2:
        return []
    D = np.concatenate([[0.0], np.abs(np.diff(G, axis=0)).mean(axis=(1, 2))])
    B = G.mean(axis=(1, 2))
    runs, cur = [], None
    for i in range(1, len(D)):
        ok = D[i] <= TAU and D[i] < CUT_DIFF and B[i] >= BRIGHT
        if ok:
            cur = [i, i] if cur is None else [cur[0], i]
        elif cur is not None:
            runs.append(cur)
            cur = None
    if cur:
        runs.append(cur)
    return [(a / fps, (b + 1) / fps, a, b) for a, b in runs if (b - a + 1) / fps >= MIN_LEN]


def nima_model():
    import timm
    import torch
    m = timm.create_model("inception_resnet_v2", pretrained=False, num_classes=10)
    raw = torch.load(NIMA_CK, map_location="cpu", weights_only=True)["params"]
    ck = {k[len("base_model."):]: v for k, v in raw.items() if k.startswith("base_model.")}
    ck["classif.weight"] = raw["classifier.2.weight"]
    ck["classif.bias"] = raw["classifier.2.bias"]
    m.load_state_dict(ck, strict=True)
    return m.eval()


def nima_score(model, imgs):
    import torch
    import torch.nn.functional as F
    xs = []
    for im in imgs:
        im = im.convert("RGB")
        s = 256 / min(im.size)
        im = im.resize((max(224, round(im.size[0] * s)), max(224, round(im.size[1] * s))), Image.BICUBIC)
        w, h = im.size
        l, t = (w - 224) // 2, (h - 224) // 2
        im = im.crop((l, t, l + 224, t + 224))
        xs.append(torch.from_numpy(np.asarray(im, dtype=np.float32) / 255.0).permute(2, 0, 1))
    x = torch.stack(xs)
    x = (x - 0.5) / 0.5
    with torch.no_grad():
        p = F.softmax(model(x), 1).cpu()
    return (p * torch.arange(1, 11)).sum(1).tolist()


def clip_model():
    import open_clip
    m, _, pre = open_clip.create_model_and_transforms(
        CLIP_ARCH, pretrained=str(CLIP_CK), device="cpu", force_quick_gelu=True)
    return m.float().eval(), pre, open_clip.get_tokenizer(CLIP_ARCH)


def clip_gain(model, pre, tok, imgs):
    """每帧：(最像的摄影 prompt 相似度) − (最像的非摄影 prompt 相似度)。

    逐条 prompt 算、各自取最大，而不是把 prompt 拼成一句——拼起来的长句会
    把照片和 PPT 的分数挤到一起。
    """
    import torch

    def enc(t):
        with torch.no_grad():
            x = model.encode_text(t)
        return x / x.norm(dim=-1, keepdim=True)

    tp, tn = enc(tok(list(POS.values()))), enc(tok(list(NEG.values())))
    # 和 NIMA / framey 一样先居中变形到正方形：1080 长边的竖屏贴图（画中画）本来就占画面中央，
    # 默认的短边缩放会把左右两条模糊虚化也带进来
    x = torch.stack([pre(squarify(im)) for im in imgs])
    with torch.no_grad():
        xi = model.encode_image(x)
    xi = xi / xi.norm(dim=-1, keepdim=True)
    return [float(v) for v in ((xi @ tp.T).max(1).values - (xi @ tn.T).max(1).values).numpy()]


def grab(ffmpeg, video, t, out):
    subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-ss", f"{t:.3f}", "-i", video,
                    "-frames:v", "1", "-q:v", "2", "-y", str(out)], check=True)
    return Path(out) if Path(out).exists() else None


def framey(im):
    """和 compare.py 同一套：整帧是不是本身就长了一块幻灯片/软件窗口的样子。"""
    return (inset(im) or mirrored(im) or framed(boxes(crop_pad(im)))
            or screen_margin(im) >= 0.30)


def score_frames(nima, oc, pre, tok, fs):
    imgs = [Image.open(f) for f in fs]
    ns, gs, stds, fr = [], [], [], []
    for i in range(0, len(imgs), 6):
        ns += nima_score(nima, imgs[i:i + 6])
        gs += clip_gain(oc, pre, tok, imgs[i:i + 6])
        stds += [float(np.asarray(im.convert("L").resize((96, 64)), np.float32).std())
                 for im in imgs[i:i + 6]]
        fr += [framey(im) for im in imgs[i:i + 6]]
    return ns, gs, stds, fr


def squarify(im):
    """居中裁成正方形再缩放（框里已有画面时用，比如竖屏视频里居中贴的横照片）。"""
    im = im.convert("RGB")
    w, h = im.size
    s = min(w, h)
    l, t = (w - s) // 2, (h - s) // 2
    return im.crop((l, t, l + s, t + s))


def clip_frames(ffmpeg, video, t0, t1, outdir, pick=None):
    """把 [t0-0.05, t1+0.05) 秒内的原分辨率帧一次解出来存成 jpg（编号 s000…）。

    不能拿已经按 8.4fps 降过的扫描帧来打分：8.4 不是视频帧率的整数倍，
    降帧后的图是两帧插出来的重影，会低估 NIMA。整段只 seek 一次、顺序解码，
    比每帧单独 seek 快一个量级。
    """
    outdir.mkdir(parents=True, exist_ok=True)
    for old in outdir.glob("s*.jpg"):
        old.unlink()
    subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-threads", "0",
                    "-ss", f"{max(0, t0 - 0.05):.3f}",
                    "-i", video, "-t", f"{t1 - t0 + 0.15:.3f}", "-q:v", "2", "-y",
                    str(outdir / "s%03d.jpg")], check=True)
    fs = sorted(outdir.glob("s*.jpg"))
    return [fs[i] for i in pick_targets(fs, pick)] if pick else fs


def pick_targets(fs, n):
    """从整段帧里挑 n 帧用来打分：静段恒定不变（照片）时均匀铺开，
    否则挑最稳的几帧（照片中途有缓慢运动/变焦时也能落到照片上）。

    返回按时间排序的下标。
    """
    m = len(fs)
    if m <= n:
        return list(range(m))
    small = np.stack([np.asarray(Image.open(f).convert("L").resize((48, 32)), np.float32) for f in fs])
    med = np.median(small, axis=0)
    order = np.argsort([np.abs(small[i] - med).mean() for i in range(m)])
    return sorted(order[:n].tolist())


def crop_pad(im):
    """NIMA 的取景方式：短边放大到 256，再居中裁 224。用它判断"整帧"够不够看。"""
    s = 256 / min(im.size)
    im = im.convert("RGB").resize((max(224, round(im.size[0] * s)), max(224, round(im.size[1] * s))),
                                  Image.BICUBIC)
    w, h = im.size
    l, t = (w - 224) // 2, (h - 224) // 2
    return im.crop((l, t, l + 224, t + 224))


def boxes(img):
    """镜头里框起来的照片：几块亮、颜色均匀的长方形区域（白框、幻灯片里的照片）。

    返回 [(占比, 长宽比)]。幻灯片页边、软件窗口的白底色也会被当成框——
    它们本来就不是照片。
    """
    import cv2
    a = np.asarray(img.convert("RGB").resize((480, 270), Image.BILINEAR), np.float32)
    H, W = a.shape[:2]
    q = (a / 20).round().astype(np.int32)
    gray = a.mean(2)
    out = []
    for lo in range(-13, 14):
        n, lab, st, cent = cv2.connectedComponentsWithStats(
            cv2.morphologyEx(((q == lo).all(2)).astype(np.uint8) * 255, cv2.MORPH_CLOSE,
                             np.ones((7, 7), np.uint8)))
        for c in range(1, n):
            x_, y_, w_, h_, A = st[c]
            if w_ < 40 or h_ < 30 or not (x_ < 10 or y_ < 10 or x_ + w_ > W - 10 or y_ + h_ > H - 10):
                continue
            fill = A / float(w_ * h_)
            if fill < 0.82:
                continue
            m = gray[lab == c]
            if m.mean() >= 90 and m.std() <= 6:
                out.append((A / float(H * W), w_ / float(h_)))
    return out


def inset(img):
    """画面正中贴着一块横式画面（竖屏视频里嵌的横照片/画中画）。

    左右必须各有一条与这块画面颜色不同、颜色近乎均匀的带子；实拍里
    两侧只可能是虚化或更暗的背景，不会又平又同色，所以不会误伤满屏照片。
    纯白/纯黑的带子只认很窄的（宽黑边、白页边），灰色/彩色带子放得宽些：
    灰页边几乎是"照片展示"的固定签名。
    带子必须贯穿整幅高度；而且如果是拼贴/拆解画面（核心区里还有别的照片
    或插图），那它就是教程页，不算"照片里自己带白边"。
    """
    a = np.asarray(img.convert("RGB").resize((480, 270), Image.BILINEAR), np.int16)
    gray = np.asarray(img.convert("L").resize((480, 270), Image.BILINEAR), np.float32)
    H, W = a.shape[:2]
    core = a[:, W // 2 - 60:W // 2 + 60].reshape(-1, 3).mean(0)
    q = a // 16
    for L in (int(W * f) for f in (0.03, 0.06, 0.10, 0.14, 0.18, 0.24, 0.30)):
        left, right = a[:, :L], a[:, W - L:]
        if np.abs(left - core).mean() < 18 or np.abs(right - core).mean() < 18:
            continue
        if not all((b.reshape(-1, 3).max(0) - b.reshape(-1, 3).min(0)).max() <= 1
                   for b in (q[:, :L], q[:, W - L:])):
            continue
        # 整幅高度都得是这条带子，不能只是某一段
        if any(np.abs(gray[:, x].mean() - band.mean()) > 12
               for x, band in ((slice(0, L), left), (slice(W - L, W), right))):
            continue
        tone = left.mean()
        if (18 <= tone <= 238 and L <= 0.08 * W) or L >= 0.15 * W:
            return True
    return False


def framed(bxs):
    """整帧本身像一块（或一大半是）贴着边、颜色均匀的框：幻灯片页、软件窗口、课程界面。

    一块照片内部的白/亮色矩形（天空、白墙）不贴着画面边，不会算进来，
    所以镜头放在幻灯片里的照片不会被误伤。
    """
    return any(area >= 0.55 or (area >= 0.30 and 0.55 <= r <= 1.8) for area, r in bxs)


def mirrored(img):
    """左右两栏各放一张照片（并排对比图）：没有一块平的底色，但两半互为镜像。

    实拍左右两侧是连续的实景，镜像后会差很多；视频作者常把两张同名照
    左右拼起来，右半约等于左半的镜像。
    """
    import cv2
    a = np.asarray(img.convert("L").resize((320, 180), Image.BILINEAR), np.float32)
    H, W = a.shape
    blur = lambda x: cv2.GaussianBlur(x, (9, 9), 0)  # 压掉毛边/局部差异，只看结构
    l, r = blur(a[:, :W // 2]), blur(a[:, W // 2:][:, ::-1])
    return np.abs(l - r).mean() < 9.0


def collage(img):
    """左右两栏各放一张照片（对比视频常见）：两栏之间一条贯穿全高的笔直接缝，
    两侧亮度整列对不上，而各自都是连贯的一块。

    实拍里的竖边缘（树干、墙棱、天际线）只会在一段高度上跳；实测这段还没能把
    自然风景完全分开，所以暂不接进 framey，留作试验。
    """
    a = np.asarray(img.convert("RGB").resize((320, 180), Image.BILINEAR), np.float32)
    m = int(a.shape[1] * 0.02)                        # 带子宽度 ≈ 2%
    col = a.mean(0)                                   # 每列平均颜色
    lum = col.mean(1)
    tol = float(a.mean(2).std()) * 0.1                # 同一块底内部允许的起伏
    for i in range(int(len(col) * 0.42), int(len(col) * 0.58)):
        seam = abs(float(lum[i] - lum[i - 1]))
        if seam < 8 or seam < 1.5 * max(abs(lum[i - 2] - lum[i - 1]),
                                        abs(lum[i + 1] - lum[i + 2])):
            continue
        band = min(abs(float(lum[i - m:i].mean() - lum[i - 1])),
                   abs(float(lum[i + 1:i + 1 + m].mean() - lum[i])))
        if band <= tol:
            return True
    return False


def screen_margin(img):
    """画面四周属于"屏幕底色"（均匀色块）的比例。

    镜头拍一张照片（哪怕加了白边、放在幻灯片里）时，照片以外最多是幻灯片背景、
    软件窗口或黑边；幻灯片本身几乎总有一条实心页边。把边缘连通的、颜色均匀的
    区域找出来：落在一个静态长边上的就是屏幕/软件窗口那块底色。
    """
    import cv2
    a = np.asarray(img.convert("RGB").resize((480, 270), Image.BILINEAR), np.float32)
    k = np.ones((15, 15), np.uint8)
    q = (a / 20).round().astype(np.int32)  # 颜色量化成 20 一档
    M = np.zeros(a.shape[:2], np.uint8)
    gray = a.mean(2)
    H, W = M.shape
    for lo in range(-13, 14):  # 每档单独连通：底色跨一两档时会分成几块，各块分别量
        mc = cv2.morphologyEx(((q == lo).all(2)).astype(np.uint8) * 255, cv2.MORPH_CLOSE, k)
        n, lab, st, _ = cv2.connectedComponentsWithStats(mc)
        for c in range(1, n):
            if st[c, 4] < 0.01 * H * W:
                continue
            x_, y_, w_, h_ = st[c, :4]
            if w_ < 0.8 * W and h_ < 0.8 * H:
                continue
            m = lab == c
            b = gray[m].mean()
            if b >= MIN_STD and gray[m].std() <= 3.0:
                return float(st[c, 4]) / (H * W)
    return 0.0


def phash(path):
    import imagehash
    return imagehash.phash(Image.open(path))


def passes(n, g, std, frame=False):
    return (std >= MIN_STD and n >= NIMA_MIN and not frame
            and (g >= GAIN_MIN or (g >= GAIN_ALT and n >= NIMA_ALT)
                 or (g <= GAIN_LOWGAIN and n >= NIMA_LOWGAIN)))


def detect(ffmpeg, video, wd, log=print, per_run=6):
    """返回 (accepted_shots, all_shots)。每个 shot 带区间、分数、是否通过、原分辨率帧路径。

    每段静止取 per_run 帧（超过 3 秒的长段取 per_run+2 帧，按时间顺序）逐帧打分：一张照片放进视频后常被切成
    好几段静止（中途跳一下、字幕闪），取中位数会把这些真正的照片一起平均掉，
    所以看每帧自己的分数。shot 的 nima/gain/std 是这段里最好的那一帧的。
    accept=False 时 frames 里仍带着最好的那帧，调用方决定要不要兜底。
    """
    G = scan(ffmpeg, video)
    runs = still_runs(G)
    log(f"  扫描 {len(G)} 帧，静止段 {len(runs)} 个")
    if not runs:
        return [], []
    nima = nima_model()
    oc, pre, tok = clip_model()
    shots = []
    for k, (t0, t1, i0, i1) in enumerate(runs):
        # 长静段（同一张照片停十几秒）多取两帧：PPT 页里某一段可能碰巧过线，
        # 但一张图只看两帧，很容易漏掉
        fs = clip_frames(ffmpeg, video, t0, t1, Path(wd) / f"d{k:02d}",
                         pick=per_run + (2 if t1 - t0 > 3 else 0))
        if not fs:
            continue
        ns, gs, ss, fr = score_frames(nima, oc, pre, tok, fs)
        ok = [passes(n, g, s, f) for n, g, s, f in zip(ns, gs, ss, fr)]
        rank = [n + 10 * g for n, g in zip(ns, gs)]
        if any(ok):
            j = max((i for i in range(len(fs)) if ok[i]), key=lambda i: rank[i])
        else:
            j = int(np.argmax(rank))
        accept = bool(ok[j])
        why = ("" if accept else "空白/纯色" if ss[j] < MIN_STD
               else "屏幕/幻灯片/软件窗口" if fr[j] else "截图/口播/幻灯片/普通视频帧")
        shots.append({"t0": round(t0, 2), "t1": round(t1, 2), "at": round(t0 + (t1 - t0) * j / max(1, len(fs) - 1), 2),
                      "nima": round(ns[j], 2),
                      "gain": round(gs[j], 3), "std": round(ss[j], 1), "frame": bool(fr[j]), "accept": accept,
                      "frames": [str(fs[j])]})
        log(f"  {t0:7.2f}-{t1:7.2f}s  NIMA {ns[j]:4.2f}  CLIP {gs[j]:+.3f}  std {ss[j]:5.1f}"
            f"{'  整帧' if fr[j] else ''}  {'摄影作品' if accept else '不是（' + why + '）'}")
    return [s for s in shots if s["accept"]], shots


def dedupe(acc, log=print):
    """同一张照片在视频里停留得久、被切成几段静止时只留一张。

    同一文件里相隔十几秒、感知哈希几乎一样的就是同一张；最多留 MAX_REPEAT 张。
    先按分数排，分数高的留下。
    """
    out = []
    for s in sorted(acc, key=lambda s: -(s["nima"] + 10 * s["gain"])):
        if not Path(s["frames"][0]).exists():
            out.append(s)  # 原帧已随临时目录删掉（入库后重算时），没法比对，留着
            continue
        h = phash(s["frames"][0])
        same = [o for o in out if int(h - o["_h"]) <= DUP_HASH]
        if len(same) >= MAX_REPEAT:
            log(f"  去掉 {s['t0']:.2f}s：和 {same[0]['t0']:.2f}s 是同一张图（重复收录）")
            continue
        s["_h"] = h
        out.append(s)
    for s in out:
        s.pop("_h", None)
    return sorted(out, key=lambda s: s["t0"])


def wide_grab(ffmpeg, video, wd, dur, n=16):
    """全片均匀取 n 帧（大图），给没有正经摄影作品时兜底选一帧。"""
    out = []
    for i in range(n):
        t = dur * (i + 0.5) / n
        p = grab(ffmpeg, video, t, Path(wd) / f"w{i:02d}.jpg")
        if p:
            out.append(p)
    return out


def main():
    global NIMA_MIN, GAIN_MIN
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--ffmpeg", default="ffmpeg")
    ap.add_argument("--json", help="把结果 JSON 写到这个文件")
    ap.add_argument("--compact", action="store_true", help="JSON 不打印到屏幕，只写 --json")
    ap.add_argument("--out", help="把通过的帧另存一份到这里")
    ap.add_argument("--nima-min", type=float, default=NIMA_MIN)
    ap.add_argument("--gain-min", type=float, default=GAIN_MIN)
    a = ap.parse_args()
    NIMA_MIN, GAIN_MIN = a.nima_min, a.gain_min
    dur = duration(a.ffmpeg, a.video)
    with tempfile.TemporaryDirectory(prefix="photodetect-") as wd:
        acc, allr = detect(a.ffmpeg, a.video, wd)
        acc = dedupe(acc)
        if not acc:
            # 整片没有静止的摄影作品（运镜、手持、特效）：兜底按分数挑一帧，
            # 宁可给一张一般的图，也不给空
            fs = wide_grab(a.ffmpeg, a.video, wd, dur)
            nima = nima_model()
            oc, pre, tok = clip_model()
            ns, gs, ss, _ = score_frames(nima, oc, pre, tok, fs)
            if ns:
                score = [n + 10 * g for n, g in zip(ns, gs)]
                j = int(np.argmax(score))
                allr.append({"t0": dur * (j + 0.5) / len(fs), "t1": None, "nima": round(ns[j], 2),
                             "gain": round(gs[j], 3), "std": round(ss[j], 1), "accept": True,
                             "fallback": True, "frames": [str(fs[j])]})
                acc = allr[-1:]
                print(f"  没有静止的摄影作品，兜底选 {allr[-1]['t0']:.2f}s 一帧")
        out = {"duration": dur, "shots": allr, "accepted": len(acc)}
        if a.json:
            Path(a.json).write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")
        if not a.compact:
            print(json.dumps(out, ensure_ascii=False))
        if a.out:
            Path(a.out).mkdir(parents=True, exist_ok=True)
            i = 0
            for s in acc:
                for f in s["frames"]:
                    shutil.copy(f, Path(a.out) / f"f{i:02d}.jpg")
                    i += 1


if __name__ == "__main__":
    main()
