#!/usr/bin/env bash
# 一条命令把环境搭起来：建 venv → 装依赖 → 下模型（校验 SHA256）→ 写 config.json
#
#   ./scripts/setup.sh              # 全装
#   ./scripts/setup.sh --no-models  # 只装 Python 依赖（模型以后再下）
#   ./scripts/setup.sh --models-only
#
# 国内网络 huggingface.co 连不上时，脚本默认走 hf-mirror；
# 换镜像：PHOTOLIB_HF_ENDPOINT=https://huggingface.co ./scripts/setup.sh
set -euo pipefail

cd "$(dirname "$0")/.."
ROOT="$(pwd)"

HF_ENDPOINT="${PHOTOLIB_HF_ENDPOINT:-https://hf-mirror.com}"
MODELS="$ROOT/lib/models"
DO_PY=1
DO_MODELS=1
for a in "$@"; do
  case "$a" in
    --no-models)   DO_MODELS=0 ;;
    --models-only) DO_PY=0 ;;
    -h|--help)     sed -n '2,10p' "$0"; exit 0 ;;
    *) echo "未知参数：$a" >&2; exit 2 ;;
  esac
done

say()  { printf '\033[1;34m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[!]\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31m[x]\033[0m %s\n' "$*" >&2; exit 1; }

# ---------------------------------------------------------------- Python ---
if [ "$DO_PY" = 1 ]; then
  say "检查 Python"
  PY=""
  for c in python3.13 python3.12 python3.11 python3; do
    if command -v "$c" >/dev/null 2>&1; then
      v="$("$c" -c 'import sys;print(f"{sys.version_info[0]}.{sys.version_info[1]}")' 2>/dev/null || true)"
      case "$v" in
        3.11|3.12|3.13|3.14) PY="$c"; break ;;
      esac
    fi
  done
  [ -n "$PY" ] || die "需要 Python 3.11+（3.9 已 EOL，拿不到当前 torch）。装一个：brew install python@3.12"
  say "用 $PY ($("$PY" -V 2>&1))"

  if [ ! -x .venv/bin/python ]; then
    say "建 .venv"
    "$PY" -m venv .venv
  else
    say ".venv 已存在，跳过"
  fi

  say "装依赖（core + detect + llm + dev）"
  .venv/bin/python -m pip install --upgrade pip -q
  .venv/bin/python -m pip install -e ".[detect,llm,dev]"
  say "依赖装好了"
fi

[ -x .venv/bin/python ] || die ".venv 不存在，先跑一次不带 --models-only 的 setup"

# ---------------------------------------------------------------- 模型 ---
# name|url|sha256（sha256 留空表示不校验）
MODEL_LIST=(
  "haarcascade_frontalface_default.xml|https://cdn.jsdelivr.net/gh/opencv/opencv@4.x/data/haarcascades/haarcascade_frontalface_default.xml|"
  "haarcascade_profileface.xml|https://cdn.jsdelivr.net/gh/opencv/opencv@4.x/data/haarcascades/haarcascade_profileface.xml|"
  "NIMA_InceptionV2_ava-b0c77c00.pth|${HF_ENDPOINT}/chaofengc/IQA-PyTorch-Weights/resolve/main/NIMA_InceptionV2_ava-b0c77c00.pth|b0c77c00c789565be8e6af96c1641bbad716c1592bff1cdc749c6006b95bd34e"
  "ck.safetensors|${HF_ENDPOINT}/laion/CLIP-ViT-B-16-laion2B-s34B-b88K/resolve/main/open_clip_model.safetensors|3f25d29d3cc74e1d25d47e0593b4dd0864ced1e9b4d8e486a247ca4502f227f1"
)

sha256_of() {
  if command -v shasum >/dev/null 2>&1; then shasum -a 256 "$1" | awk '{print $1}'
  elif command -v sha256sum >/dev/null 2>&1; then sha256sum "$1" | awk '{print $1}'
  else echo ""; fi
}

if [ "$DO_MODELS" = 1 ]; then
  say "下载模型到 lib/models/（约 800MB，首次会慢）"
  mkdir -p "$MODELS"
  for entry in "${MODEL_LIST[@]}"; do
    IFS='|' read -r name url want <<< "$entry"
    dest="$MODELS/$name"
    if [ -f "$dest" ]; then
      if [ -n "$want" ]; then
        got="$(sha256_of "$dest")"
        if [ "$got" = "$want" ]; then say "  ✓ $name（已就位）"; continue
        else warn "  $name 校验不符，重下（got ${got:0:12}… want ${want:0:12}…）"; fi
      else
        say "  ✓ $name（已就位）"; continue
      fi
    fi
    say "  ↓ $name"
    # --http1.1：GitHub release / 部分镜像在 HTTP/2 下会报 framing layer 错误
    curl -L --http1.1 --fail --retry 3 --retry-delay 2 -o "$dest.part" "$url" \
      || die "下载失败：$name\n  换镜像重试：PHOTOLIB_HF_ENDPOINT=https://huggingface.co ./scripts/setup.sh"
    mv "$dest.part" "$dest"
    if [ -n "$want" ]; then
      got="$(sha256_of "$dest")"
      [ "$got" = "$want" ] || { rm -f "$dest"; die "$name SHA256 不符，文件已删除。got=$got want=$want"; }
      say "    校验通过"
    fi
  done
fi

# ------------------------------------------------------------ config.json ---
say "写 lib/config.json（外部工具路径）"
FFMPEG="$(.venv/bin/python -c 'import imageio_ffmpeg;print(imageio_ffmpeg.get_ffmpeg_exe())' 2>/dev/null || true)"
YTDLP="$ROOT/.venv/bin/yt-dlp"
[ -x "$YTDLP" ] || YTDLP="$(command -v yt-dlp || true)"
cat > "$ROOT/lib/config.json" <<JSON
{
  "ytdlp": "${YTDLP}",
  "ffmpeg": "${FFMPEG}"
}
JSON
# photo_detect.py 独立 CLI 默认找 PATH 里的 ffmpeg；venv 里补一个软链
if [ -n "$FFMPEG" ] && [ -f "$FFMPEG" ]; then
  ln -sf "$FFMPEG" "$ROOT/.venv/bin/ffmpeg" 2>/dev/null || true
fi

# ---------------------------------------------------------------- 数据 ---
if [ ! -d "$ROOT/data/library" ]; then
  say "建数据目录 data/library/"
  mkdir -p "$ROOT/data/library"
  if [ -f "$ROOT/lib/data/items.seed.json" ]; then
    cp "$ROOT/lib/data/items.seed.json" "$ROOT/data/library/items.json"
    say "  已用 items.seed.json 初始化空库"
  else
    echo "[]" > "$ROOT/data/library/items.json"
  fi
fi
[ -f "$ROOT/.env" ] || { cp "$ROOT/.env.example" "$ROOT/.env"; say "已生成 .env（按需改 LLM 配置）"; }

# ---------------------------------------------------------------- 自检 ---
say "自检"
.venv/bin/python -I - <<'PY'
import importlib, sys
need = ["numpy", "PIL", "cv2", "imagehash", "torch", "timm", "open_clip", "yt_dlp"]
bad = []
for m in need:
    try:
        importlib.import_module(m)
    except Exception as e:
        bad.append(f"{m}: {type(e).__name__}: {e}")
if bad:
    print("  以下依赖导入失败：", file=sys.stderr)
    for b in bad:
        print("   -", b, file=sys.stderr)
    sys.exit(1)
# figure.py 实际用到的符号。OpenCV 5.x 把 objdetect 的类提到了 cv2 顶层，
# 所以不能查 cv2.objdetect 存不存在，要查这两个类
import cv2
missing = [n for n in ("CascadeClassifier", "HOGDescriptor") if not hasattr(cv2, n)]
if missing:
    print(f"  OpenCV 缺 {missing}：必须装 opencv-contrib-python-headless"
          "（普通 headless 版没有人脸/人体检测）", file=sys.stderr)
    sys.exit(1)
print(f"  依赖 OK（cv2 {cv2.__version__}）")
PY

echo
say "完成。接下来："
echo "  ./open.sh                              # 看图鉴"
echo "  ./add.sh \"<抖音/YouTube/小红书链接>\"     # 收录一条"
echo "  配 LLM 标注：编辑 .env 里的 PHOTOLIB_LLM_*（本地 Ollama 或云端 API 都行）"
