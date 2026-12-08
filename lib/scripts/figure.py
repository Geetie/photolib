#!/usr/bin/env python3
"""判断一张图里有没有人、多大，顺手识别截图/信息图/纯风景这类不该入库的帧。

    python figure.py photos/<id>/f00.jpg

    {"people": 1, "face": 0.021, "body": 0.34, "keep": true, "why": ""}

face 是最大人脸框占画面的比例，body 是最大人形外接框的比例。
只有脸没有身体（大半身特写）也算有人：把脸框往下延伸成人形去估 body。
keep=false 表示没有人/是截图/是信息图。
"""
import json
import sys
from pathlib import Path

import cv2
import numpy as np

MIN_FACE = 0.001    # 脸小于画面的 0.1%（1080p 里约 52px）：远景路人
MIN_BODY = 0.02
MAX_BODIES = 8      # 人形框多于这个数、又都小于画面 5%：文字行被当成了人


def analyze(path):
    im = cv2.imread(str(path))
    if im is None:
        return {"people": 0, "face": 0.0, "body": 0.0, "head": 0.0, "keep": False, "why": "读不出来"}
    gray = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
    if max(gray.shape) > 1600:
        s = 1600 / max(gray.shape)
        gray = cv2.resize(gray, None, fx=s, fy=s)
    h, w = gray.shape
    area = float(w * h)

    faces = _faces(gray, h)
    bodies = _bodies(gray)
    small = [b for b in bodies if _clip_area(b, w, h) / area < 0.05]
    if len(small) > MAX_BODIES:                      # 一堆小框：文字行，整批作废
        bodies = [b for b in bodies if _clip_area(b, w, h) / area >= 0.05]
    boxes = bodies + [_face_to_body(f, w) for f in faces if not _inside_any(f, bodies)]
    boxes = [[max(0, v) for v in b] for b in _dedupe(boxes)]

    face = max([f[2] * f[3] / area for f in faces], default=0.0)
    body = max([_clip_area(b, w, h) / area for b in boxes], default=0.0)
    people = max(len(bodies), len(faces))
    head = max([f[3] / h for f in faces], default=0.0)   # 脸高占画面高：口播大头像接近 1

    why = ""
    keep = True
    if face < MIN_FACE and body < MIN_BODY:
        keep, why = False, "信息图/截图" if _infographic(gray) else "没有人"
    return {"people": people, "face": round(face, 4), "body": round(body, 3),
            "head": round(head, 3), "keep": keep, "why": why}


MODELS = Path(__file__).resolve().parent.parent / "models"


def _faces(gray, h):
    raw = []
    ms = (int(h * .05),) * 2
    for name in ("haarcascade_frontalface_default.xml", "haarcascade_profileface.xml"):
        cascade = cv2.CascadeClassifier(str(MODELS / name))
        if cascade.empty():
            raise SystemExit(f"缺模型 {MODELS / name}，重新下载见 使用说明.md")
        for g in (gray, cv2.equalizeHist(gray)):    # 逆光、偏暗的画面均衡后能救一些
            raw += list(cascade.detectMultiScale(g, 1.1, 5, minSize=ms))
    return [tuple(map(int, f)) for f in _dedupe(raw)]


def _bodies(gray):
    hog = cv2.HOGDescriptor()
    hog.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())
    out = []
    for g in (gray, cv2.equalizeHist(gray)):
        rects, weights = hog.detectMultiScale(g, winStride=(8, 8), padding=(8, 8), scale=1.05)
        out += [tuple(map(int, r)) for r, wt in zip(rects, weights) if wt >= 0.3]
    return _dedupe(out)


def _dedupe(boxes, atol=6):
    out = []
    for b in boxes:
        if not any(np.allclose(b[:4], o[:4], atol=atol) for o in out):
            out.append(tuple(b))
    return out


def _face_to_body(f, w):
    x, y, bw, bh = f
    bh2 = bh * 5.0                                   # 脸宽约身高 1/5，取到胸口
    bw2 = min(w - x, bw * 2.6)
    return (x, y - int(bh * .3), int(bw2), int(bh2))


def _inside_any(f, bodies):
    cx, cy = f[0] + f[2] / 2, f[1] + f[3] / 2
    return any(x - 6 <= cx <= x + bw + 6 and y - 6 <= cy <= y + bh * .35 for x, y, bw, bh in bodies)


def _clip_area(b, w, h):
    x, y, bw, bh = b
    return max(0, min(x + bw, w) - x) * max(0, min(y + bh, h) - y)


def _infographic(gray):
    """截图/PPT/封面：只有横向长直线（文字行基线、表格线、UI 分隔线）。"""
    w = gray.shape[1]
    edges = cv2.Canny(gray, 60, 180)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 180, threshold=80,
                            minLineLength=w * .45, maxLineGap=6)
    if lines is None:
        return False
    horiz = sum(1 for l in np.asarray(lines).reshape(-1, 4) if abs(l[1] - l[3]) < 4)
    return horiz >= 6


if __name__ == "__main__":
    for p in sys.argv[1:]:
        print(p, json.dumps(analyze(p), ensure_ascii=False))
