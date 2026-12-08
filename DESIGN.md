---
version: alpha
name: Darkroom Salon
description: 暗房沙龙——照片是唯一的主角，界面退到看不见；信息一次只给一层。
colors:
  primary: "#ECE8DF"
  secondary: "#8D9299"
  tertiary: "#E8B98A"
  neutral: "#14171C"
  surface: "#191D23"
  surface-warm: "#1F1B17"
  border: "rgba(236, 232, 223, 0.12)"
  border-strong: "rgba(236, 232, 223, 0.26)"
typography:
  display:
    fontFamily: Georgia, "Songti SC", "Noto Serif SC", serif
    fontSize: 3.25rem
    fontWeight: 400
    lineHeight: 1.1
    letterSpacing: 0.02em
  plate:
    fontFamily: Georgia, "Songti SC", "Noto Serif SC", serif
    fontSize: 1.125rem
    fontWeight: 400
    lineHeight: 1.45
  plate-no:
    fontFamily: Georgia, "Songti SC", "Noto Serif SC", serif
    fontSize: 1.375rem
    fontWeight: 400
    lineHeight: 1
  figure:
    fontFamily: Georgia, "Songti SC", "Noto Serif SC", serif
    fontSize: 1.875rem
    fontWeight: 400
    lineHeight: 1
  body:
    fontFamily: Georgia, "Songti SC", "Noto Serif SC", serif
    fontSize: 0.9375rem
    fontWeight: 400
    lineHeight: 1.7
  ui:
    fontFamily: -apple-system, "PingFang SC", "Noto Sans SC", sans-serif
    fontSize: 0.8125rem
    fontWeight: 400
    lineHeight: 1.5
  meta:
    fontFamily: -apple-system, "PingFang SC", "Noto Sans SC", sans-serif
    fontSize: 0.75rem
    fontWeight: 400
    lineHeight: 1.5
    letterSpacing: 0.06em
  label:
    fontFamily: -apple-system, "PingFang SC", "Noto Sans SC", sans-serif
    fontSize: 0.6875rem
    fontWeight: 500
    lineHeight: 1.45
    letterSpacing: 0.04em
  numeral:
    fontFamily: ui-monospace, Menlo, monospace
    fontSize: 0.6875rem
    fontWeight: 400
    lineHeight: 1.45
    letterSpacing: 0.03em
rounded:
  none: 0px
  sm: 2px
  md: 4px
spacing:
  base: 8px
  xs: 4px
  sm: 8px
  md: 16px
  lg: 24px
  xl: 40px
  gutter: 26px
components:
  chip:
    textColor: "{colors.secondary}"
    backgroundColor: "transparent"
    typography: "{typography.label}"
    rounded: "{rounded.sm}"
    padding: 4px
  chip-hover:
    textColor: "{colors.primary}"
    backgroundColor: "transparent"
    typography: "{typography.label}"
    rounded: "{rounded.sm}"
    padding: 4px
  chip-selected:
    textColor: "{colors.tertiary}"
    backgroundColor: "{colors.surface-warm}"
    typography: "{typography.label}"
    rounded: "{rounded.sm}"
    padding: 4px
  link:
    textColor: "{colors.secondary}"
    backgroundColor: "transparent"
    typography: "{typography.meta}"
    rounded: "{rounded.none}"
    padding: 4px
  link-hover:
    textColor: "{colors.primary}"
    backgroundColor: "transparent"
    typography: "{typography.meta}"
    rounded: "{rounded.none}"
    padding: 4px
  bar:
    textColor: "{colors.primary}"
    backgroundColor: "{colors.neutral}"
    typography: "{typography.ui}"
    rounded: "{rounded.none}"
    padding: 12px
  frame:
    textColor: "{colors.primary}"
    backgroundColor: "{colors.surface}"
    typography: "{typography.body}"
    rounded: "{rounded.none}"
    padding: 0px
  lightbox:
    textColor: "{colors.primary}"
    backgroundColor: "rgba(10, 11, 13, 0.96)"
    typography: "{typography.body}"
    rounded: "{rounded.none}"
    padding: 24px
  divider:
    backgroundColor: "{colors.border}"
    rounded: "{rounded.none}"
    height: 1px
  divider-strong:
    backgroundColor: "{colors.border-strong}"
    rounded: "{rounded.none}"
    height: 1px
---

# Darkroom Salon

## Overview

这是一个**个人摄影参考图鉴**的界面：用户翻看自己从视频里筛出来的照片，边看边想
「这张的光从哪里来、人怎么站」。所以界面只有一个目标——**让照片自己说话**。

- **气质**：暗房。背景压到接近黑，照片是画面里唯一亮的东西；界面像显影液里的相纸，
  你注意到的是影像，不是相纸。
- **密度**：照片密，文字疏。一屏可以有很多张照片，但任何一张照片旁边最多只有一行字。
- **绝对不做**：不做仪表盘、不做卡片信息流、不做「每张照片下面挂一串标签和数字」。
  一张照片的解读、标签、数值是**三层信息**，必须分三次给：墙面只给第一层，
  点开才给第二层和第三层。
- **判断依据**：任何时候截图，如果第一眼看到的不是照片，就是设计错了。

## Colors

暗色单色阶 + 一个暖色强调。强调色是稀缺资源，见 Do's and Don'ts。

- **primary (#ECE8DF)「相纸白」**——正文、标题、组名。带一点暖，比纯白柔和，
  在近黑底上不刺眼。
- **secondary (#8D9299)「石板灰」**——作者、来源、字段名、未选中的筛选项。
  所有「次要但要知道」的信息都用它，不要发明新的灰。
- **tertiary (#E8B98A)「暖砂」**——唯一的交互强调色。它出现就意味着「这是你当前选中的 /
  你正在看的这一个」，外加整页唯一一次品牌时刻（序章标题里的「拾遗」）。
  **绝不用作装饰**：不染边框、不染背景、不做 hover 光效。
- **neutral (#14171C)「暗房黑」**——页面底色。带一点蓝，比纯黑耐看。
- **surface (#191D23)「片基」**——照片加载前的占位底色、灯箱里的分隔。
- **border / border-strong**——1px 细线，表达分隔。层级靠线表达，不靠阴影。

## Typography

三套字体，各有明确分工，不许串：

- **衬线（Georgia / 宋体）**——一切「值得读」的东西：序章大标题、组标题、解读正文。
  衬线 = 内容。
- **无衬线（PingFang SC）**——一切「用来操作」的东西：搜索框、按钮、筛选项、字段名。
  无衬线 = 界面。
- **等宽（Menlo）**——只给数值：亮度、对比、色温、饱和、像素尺寸。等宽 = 数据。

层级只有九档（display / plate / plate-no / figure / body / ui / meta / label / numeral），
组件里**必须引用 token，不许写死字号**。行高一并写在 token 里：解读 1.7、界面 1.5，不要随手调。

- `plate-no` 只给组编号，`figure` 只给序章的统计数字——它们是「数字」，不是标题。

标题**永不截断**（不用 ellipsis）：宁可换行，不省略。组名用 `overflow-wrap: anywhere`。

## Layout

- **墙面**：CSS 多列瀑布流，列宽下限 300px，列间距 `gutter`（26px）。
  照片**保持原始宽高比**，永远不裁切成统一尺寸——画幅本身就是构图信息。
- **一组 = 一个作品**：组标题（编号 + 作品名 + 作者）→ 一张主图 → 其余小图缩略排一行。
  主图是「人像优先」排序里得分最高的那张。
- **页面左右留白**：`6vw`（窄屏 `5vw`）。留白让照片之间有呼吸，不要为了塞更多图而压缩。
- **节奏**：组与组之间 `xl`（40px），组内图与图之间 `md`（16px），
  标题与主图之间 `sm`（8px）——间距小表示「属于同一组」，间距大表示「换一组了」。
- **灯箱**：固定全屏，两行两列——左大图（占满）、右信息栏（固定 360px 上限）、
  底部缩略图条。信息栏内部滚动，**再长的解读也不会把缩略图条挤下去**。

## Elevation & Depth

**不用阴影。** 层级只靠三样东西表达：

1. **色调层**：页面 `neutral`，照片占位 `surface`，灯箱 `rgba(10,11,13,.96)`。
2. **1px 细线**：`border` 用于分隔，`border-strong` 用于「可交互」的提示。
3. **对比**：照片本身比任何界面元素都亮，这就是最大的层级。

唯一允许的「浮起」是照片进场时的一次性上浮动画（见 Motion），不是持续的阴影。

## Shapes

**相纸直角。** 照片、灯箱、搜索框、工具条一律 `rounded.none`（0px）。
只有筛选项 chip 用 `rounded.sm`（2px）——因为它需要看起来像「可以按的东西」，
而照片不需要。

同一屏内不许混用直角和圆角。

## Motion & Micro-interaction

克制到几乎不动。**没有纯装饰的动画。**

- **会动的**：照片进场（上浮 + 淡入，一次性，错开 55ms）、灯箱开合（淡入淡出）、
  chip 的颜色变化。
- **不会动的**：没有背景光效、没有胶片颗粒、没有呼吸缩放、没有跟随鼠标的聚光灯、
  没有玻璃反光扫过。这些都是「为了炫」而不是「为了看懂」。
- **时长与曲线**（当前 `@google/design.md` 的 CLI 还不认 `motion` token，
  所以这些值写在正文里，代码里用 CSS 变量 `(--motion-state / --motion-enter / --motion-exit)` 落）：
  - 状态变化：`120ms ease-out`
  - 照片进场：`600ms cubic-bezier(0.2, 0.7, 0.2, 1)`（减速进场）
  - 灯箱退出：`180ms cubic-bezier(0.3, 0, 1, 1)`（加速离场）
- 进场慢于状态变化，因为它是「内容出现」，不是「响应操作」。
- **必须**尊重 `prefers-reduced-motion`：开启时所有动画关掉。

## Voice & Content Strategy

- **语气**：安静、具体、像摄影师之间的对话。不用感叹号，不用「精彩」「震撼」这类词。
- **术语**：一个概念一个词。库里一条记录叫「作品」，一组照片叫「一组」，
  一段解读叫「解读」。不要混用「条目 / 内容 / 卡片」。
- **按钮**：动词短语，说清结果——「清空筛选」「人像优先」「工作台」。
  不要「确定」「提交」。
- **空状态**：说清这里该有什么、下一步做什么。例：
  「还没有可以看的照片。运行 `./add.sh 链接` 导入，然后刷新这一页。」
- **缺图**：直说「这张图片找不到了」，不要显示破损图标。
- **数字**：数值与单位之间留空格（`1920 × 1080`、`视频 43s`）；计数用「12 组 · 34 张」。

## Components

- **chip（筛选项）** → 默认 `chip`，悬停 `chip-hover`，选中 `chip-selected`。
  默认态是纯文字（`secondary`），**没有边框、没有底色**——只有选中才有底色和强调色。
  大量未选中的 chip 必须是安静的，否则筛选区会变成一屏噪音。
- **link（文字按钮）** → 工具条里的「清空筛选」「人像优先」。下划线在悬停时出现。
- **bar（工具条）** → 吸顶，`neutral` 底 + 底部 1px 线 + 背景模糊。
- **frame（照片框）** → `surface` 底占位，无圆角，无阴影。
- **lightbox（灯箱）** → `lightbox` token；左图右文，底部缩略图条。

## Do's and Don'ts

**信息分层（最重要，违反即返工）**

- Do 照片墙上一组只给**一行**文字：解读，最多两行。
- Don't 在照片墙上放标签、数值、来源链接、画幅徽标——它们全部属于灯箱。
- Do 筛选面板**默认收起**，收起时只显示已选的筛选项（可点掉）和一个「筛选」入口。
- Don't 把九个维度的全部标签默认铺开——那是几十个词的信息墙。
- Do 强调色 `tertiary` 只用于「当前选中 / 当前这一个」：选中的筛选项、当前组编号、
  灯箱里当前那张缩略图、筛选按钮上的已选计数；外加整页唯一一次品牌时刻（序章标题里的「拾遗」）。
- Do 保证**同一屏内强调色不超过三处**——超过三处就等于没强调。
- Don't 拿强调色做装饰：不要染边框、不要染背景、不要做 hover 光效。

**照片**

- Do 保持照片原始宽高比，竖幅就是竖幅。
- Do 一组里主图大、其余小图缩略并排——主次一眼分明。
- Don't 裁切照片、Don't 给照片加圆角、Don't 给照片加阴影。

**文字**

- Do 标题宁可换行也不截断。
- Don't 用省略号截断标题；Don't 在标题里混排斜体单词。
- Do 组件里引用 typography token；Don't 写死 `font-size: 13px`。

**颜色**

- Do 用 `secondary` 表达「次要」，不要发明新的灰。
- Don't 用强调色做装饰（不要拿它染边框、背景、hover 光效）。
- Do 保证正文对比度 ≥ 4.5:1（`primary` on `neutral` ≈ 14:1）。

**动效**

- Do 只为「内容出现」和「响应操作」做动画。
- Don't 加背景光效、颗粒、聚光灯、玻璃反光、呼吸缩放等装饰动效。
- Do 支持 `prefers-reduced-motion`。
