# 贡献指南

## 怎么开始

```bash
./scripts/setup.sh          # 搭环境
./scripts/setup.sh --no-models   # 只想改前端/文档时，跳过 800MB 模型下载
```

跑测试：

```bash
.venv/bin/python -m pytest            # 快测（不碰模型权重、不联网）
.venv/bin/python -m pytest -m slow    # 含模型推理的回归测试
```

代码风格用 ruff，配置在 `pyproject.toml`：

```bash
.venv/bin/python -m ruff check .
```

## 最需要帮助的三件事

### 1. 标注规范（最欢迎）

`docs/标注规范.md` 是给视觉 LLM 看的"怎么看照片"教程。**你是个摄影师，比我们更知道哪里标错了。**

发现标注结果不对时，请：

1. 记下具体的错（"这张明明是硬光，却标了柔光"）
2. 直接改规范里对应的段落
3. 如果是词表缺词，改 `lib/data/schema.json` 并说明为什么需要

规范是段落式的——请保持叙述连贯，不要退化成规则清单。理由见规范开头的"为什么是段落"。

### 2. 阈值复核

改了 `lib/scripts/photo_detect.py` 里的 `NIMA_MIN` / `GAIN_MIN` / `GAIN_ALT` / `NIMA_LOWGAIN`
或屏幕帧判定之后，必须跑一遍并说明通过率变化：

```bash
# 推荐：合成集，ground truth 已知，能算精确的误收率/漏收率
.venv/bin/python -I scripts/make_benchmark.py          # 先按固定种子生成（约 1 分钟）
.venv/bin/python -I scripts/verify_thresholds.py --set synth
```

`lib/synth_check/` 是**合成基准集**，由 `scripts/make_benchmark.py` 生成（固定随机种子 +
固定 picsum id，任何人跑一遍得到同一份）：

- 负样本（幻灯片 / 课件 / 口播 / 聊天记录 / 录屏 / 纯色 / 幻灯片嵌真实照片）全部由脚本绘制，
  ground truth 写在 `ground_truth.csv` 里，不靠肉眼复核；
- 正样本是 picsum.photos 的真实照片，按 URL 下载，仓库里不放图。

⚠️ 判读时必须知道三件事：

1. **正样本的「漏收」大多不是 bug。** picsum 是普通图库照片，NIMA 普遍 4.5–5.1，低于
   `NIMA_MIN` 5.2 —— 这个库只收值得学的摄影参考，普通照片被拒是设计意图。
   所以这套集子**主要测误收率**（负样本是否全被拦住）。
2. **负样本 `talk`（口播）偏弱。** 人形是画的色块，不像真实口播画面，只保留了
   「字幕条 + 低细节背景」两个特征。要测真实口播请用你自己的样片。
3. **`lib/threshold_check/scores.csv` 里的 CLIP 差值不可复现**——它是用一份已丢失的私有权重
   算的，和任何标准 LAION ViT-B/16 都对不上（相关性仅 0.67）。只把它当 NIMA 的基准
   （偏差 ≤ 0.005），不要拿它当 CLIP 的回归基准。

### 3. 新采集器

加一个平台只要继承 `lib/scripts/collectors/base.py` 的 `Collector`，实现两个方法：

```python
from collectors.base import Collector, Post, Ref

class MyCollector(Collector):
    name = "mysite"

    def matches(self, url: str) -> bool: ...          # 这个链接归不归我管
    def discover(self, url, limit, favorites=False) -> list[Ref]: ...   # 链接背后有哪些作品
    def fetch(self, ref: Ref, workdir: Path) -> Post | None: ...        # 下载到 workdir
```

可选覆盖：`available()`（返回 `(False, 原因)` 就会自动禁用）、`max_per_run`、
`pause()`（两条之间歇多久，风控敏感的平台用）。

第三方采集器不用改本仓库，用 entry point 注册即可：

```toml
# 你的包的 pyproject.toml
[project.entry-points."photolib.collectors"]
mysite = "mypkg.collector:MyCollector"
```

参考 `lib/scripts/collectors/ytdlp.py`（通用，默认兜底）和
`lib/scripts/collectors/douyin_tabbit.py`（需要登录态的可选插件）。

采集器只负责**把媒体取回磁盘**；抽帧、审美打分、人像筛、入库都在 `ingest.py`，
新采集器不需要碰这些。

## 提交前

- [ ] `ruff check .` 干净
- [ ] `pytest` 通过
- [ ] 改了筛选阈值 → 附上复核结果
- [ ] 改了标注规范 → 附一条"改前标错、改后标对"的真实例子
- [ ] **不要提交 `data/`、`lib/models/`、`lib/{threshold,pq,synth}_check/`、`.env`**

## 报告问题

带上这几样能省一轮往返：

- Python 版本（`.venv/bin/python -V`）和 `photolib` 版本（`pyproject.toml` 里的 `version`）
- `.venv/bin/python -I lib/scripts/cli.py collectors` 的输出（采集器可用性）
- 复现命令和完整输出
- 出问题的作品链接（如果是抓取/筛选问题）
- 库里的条目 id（如果是标注问题）

## 许可

提交即表示你同意你的贡献以 MIT 许可发布。
注意：不要提交任何你没有权利分发的图片或视频文件。
