# BytePhotoLearning · 摄影参考图鉴

> A self-running photography reference library: pull videos, keep only the frames that are
> real photographs, tag them with a vision LLM, and turn the pile into a learning record.

把看到的摄影教程视频，变成一个**能自己长大**的参考库：自动抓取 → 只留真正的摄影作品 →
AI 打标签写解读 → 沉淀成可回看的学习记录。

不是又一个"图片收藏夹"。它要回答的是「我想拍侧逆光人像，库里有哪些参考、为什么好看」，
以及「我收集的东西集中在哪、还缺什么」。

---

## 它解决什么

刷到一条摄影教程视频，里面真正有价值的往往只有几张定格照片，其余是口播、PPT、录屏。
手工截图、命名、写备注，几条就放弃了。

这个项目把整条链路自动掉：

| 环节 | 做什么 |
|---|---|
| **抓取** | 抖音 / YouTube / X / Instagram / 小红书，单条视频、作者主页、图文帖都支持 |
| **筛选** | 静止段检测 → NIMA 审美分 → CLIP 摄影差值 → 屏幕帧判定，只留真照片 |
| **标注** | 视觉 LLM 按 9 维标签体系打标签 + 写「为什么好看」的解读 |
| **沉淀** | 标签分布统计、缺口提示、学习报告 |
| **回看** | 本地画廊，按人像优先排序，标签筛选 |

## 快速开始

```bash
git clone https://github.com/Geetie/BytePhotoLearning.git
cd BytePhotoLearning
./scripts/setup.sh      # 建 venv + 装依赖 + 下模型（约 800MB，校验 SHA256）
./open.sh               # 打开图鉴 http://127.0.0.1:8777
```

要求：Python 3.11+、macOS 或 Linux。模型跑 CPU，不需要显卡。

收录第一条：

```bash
./add.sh "https://www.youtube.com/watch?v=xxxxx"
```

## 筛选是怎么做的

视频不再"每几秒抓一帧"，而是四道闸：

1. **静止触发**——全片按 8.4fps 缩成 96×64 灰图，找相邻帧几乎不动的片段。镜头里放了一张照片时画面完全静止；人说话、运镜都不会。
2. **NIMA**（AVA 人类审美评分）——分数太低说明不是"好看的影像"。
3. **CLIP 摄影差值**——把帧和一组摄影描述（人像/电影感/街拍…）与一组非摄影描述（幻灯片/口播/聊天记录/录屏…）比相似度，取最像的那条相减。
4. **屏幕帧判定**——课件式教程里，幻灯片本身就是一张很好看的图（NIMA 能到 6.4），前两个模型分不出来。所以另看"这帧是不是一块屏幕"：画面边上有连到边的大块均匀底色就算屏幕。

实测（见 [`docs/阈值校准.md`](docs/阈值校准.md)）：长教程 216 段画面里拦下 100 段课件页；
合成基准集 44 张非照片**全部拒绝**（误收率 0%）。

## LLM 标注：本地或云端，你选

标注器走 **OpenAI 兼容接口**，改 `.env` 就能切换，代码不用动。

**本地（照片不出本机）**

```bash
brew install ollama && ollama serve
ollama pull qwen3-vl:8b        # 6.1GB，建议 16GB 内存
```

```ini
# .env
PHOTOLIB_LLM_BASE_URL=http://127.0.0.1:11434/v1
PHOTOLIB_LLM_MODEL=qwen3-vl:8b
```

**云端（照片会发给服务商）**——任何 OpenAI 兼容的视觉模型都行：

```ini
PHOTOLIB_LLM_BASE_URL=https://api.example.com/v1
PHOTOLIB_LLM_API_KEY=sk-xxxx
PHOTOLIB_LLM_MODEL=your-vision-model
```

不配 LLM 也能用：抓取、筛选、浏览都正常，只是没有自动标签和解读。

标注规范见 [`docs/标注规范.md`](docs/标注规范.md)——讲"怎么看照片"，不是规则清单。
标签词表在 `lib/data/schema.json`（9 个维度，约 250 个标签）。

## 抖音通道（可选插件）

抖音的详情接口要页面内同源 fetch + 签名，yt-dlp 直连会 403。所以抖音走
[`tabbit-cli`](https://github.com/…) 驱动**你自己登录的浏览器**取直链，再用普通 HTTP 下载。

这是作者个人的通道，**不是开箱即用功能**：

- 依赖 tabbit-cli + 你的抖音登录态（扫码一次，之后复用 cookie）
- 走的是你自己的账号，所以有风控约束：单线程、每次最多 20 条、两条之间歇 8–15 秒
- 探测不到 tabbit-cli 时插件自动禁用，抖音链接退回 yt-dlp（多半拿不到媒体），
  但其他平台完全不受影响

采集器是插件化的（`lib/scripts/collectors/`）：`ytdlp` 是默认兜底，`douyin_tabbit`
是可选插件，第三方平台用 entry point 注册即可，不用改本仓库。看当前有哪些能用：

```bash
.venv/bin/python -I lib/scripts/cli.py collectors
```

## 目录结构

```
lib/scripts/          采集器 / 检测 / 标注 / 沉淀 / 本地服务（对外是 photolib 包）
  collectors/         采集器插件：base 协议 + ytdlp（默认）+ douyin_tabbit（可选）
lib/                  画廊静态页（index.html / manage.html）、模型权重（gitignore）
data/library/         你的个人库：items.json + photos/（gitignore，不进公开仓库）
docs/                 标注规范、阈值校准、页面截图
scripts/setup.sh      一键搭环境
```

## 数据与隐私

**你的库不会上传。** `data/library/`（`items.json` + `photos/`）默认在 `.gitignore` 里，
公开仓库只含代码、标签体系、标注规范和阈值校准文档。

⚠️ 但有两件事你要知道：

1. **你抓来的照片是别人的作品。** 照片版权在原作者手里，照片里是可识别的真人（肖像权）。
   自己学习看没问题，**别把 `data/` 推到公开仓库**。
2. **用云端 LLM 标注时，照片会发给模型服务商。** 介意就走本地 Ollama。

## 许可证

代码：**MIT**（见 [LICENSE](LICENSE)）。

但筛选管线依赖的模型权重有自己的许可：

| 权重 | 许可 | 影响 |
|---|---|---|
| NIMA `NIMA_InceptionV2_ava-b0c77c00.pth` | **CC BY-NC-SA 4.0** | **非商用 + 传染** |
| LAION CLIP ViT-B/16 | MIT | 无 |
| OpenCV Haar cascades | Apache-2.0 / BSD | 无 |

**用 NIMA 权重就意味着整个项目不能商用。** 本项目定位是个人学习工具，没问题。
要商用得换掉 NIMA 并重新校准阈值。

## 贡献

见 [CONTRIBUTING.md](CONTRIBUTING.md)。最需要帮助的三件事：

1. **标注规范**——你是个摄影师，看标注结果觉得哪里不对，直接改 `docs/标注规范.md`
2. **阈值复核**——`lib/threshold_check/` 有 100 张基准图，`lib/pq_check/` 有 216 段课件画面
3. **新采集器**——加一个平台只要实现 `Collector` 协议

## 已知限制

- 抖音作者主页只能抓前 20 条新作品（风控约束，不是技术限制）
- 阈值按 1080p 抖音样片校准，灰度高或重滤镜的照片可能过不了线
- 人脸/人形检测对背影、戴面具、极暗画面会漏判
- 速度：1 分钟视频约 15 秒（主要花在解码）
