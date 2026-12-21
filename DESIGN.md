---
name: Microbial NGS
description: 细菌基因组 de novo 组装科研工作台 — 精确、克制、数据优先
colors:
  paper: "#F4F6FA"
  surface: "#FFFFFF"
  ink: "#152038"
  muted: "#5C657A"
  faint: "#616A80"
  line: "#D8DCE8"
  soft: "#EBEEF6"
  brand: "#3C4F9C"
  brand-deep: "#2A3A7A"
  brand-soft: "#E6EAF6"
  sidebar: "#141B3A"
  sidebar-text: "#C9D0E8"
  sidebar-line: "#2A3560"
  sidebar-accent: "#A8B4E8"
  log-bg: "#0F172A"
  log-line: "#1E293B"
  log-text: "#E2E8F0"
  log-dim: "#94A3B8"
  log-faint: "#64748B"
  success: "#1F7A52"
  success-soft: "#E2F3EB"
  warn: "#8A6419"
  warn-soft: "#F8F0DE"
  danger: "#B83B3B"
  danger-soft: "#FCEAEA"
  info: "#3D56B8"
  accent: "#1B7F79"
  accent-soft: "#E3F2F0"
  focus: "#3C4F9C"
typography:
  display:
    fontFamily: "Source Sans 3, Noto Sans SC, ui-sans-serif, system-ui, sans-serif"
    fontSize: "2rem"
    fontWeight: 650
    lineHeight: 1.2
    letterSpacing: "-0.02em"
  body:
    fontFamily: "Source Sans 3, Noto Sans SC, ui-sans-serif, system-ui, sans-serif"
    fontSize: "0.9375rem"
    fontWeight: 400
    lineHeight: 1.55
    letterSpacing: "0"
  mono:
    fontFamily: "IBM Plex Mono, ui-monospace, SFMono-Regular, Menlo, monospace"
    fontSize: "0.8125rem"
    fontWeight: 500
    lineHeight: 1.45
    letterSpacing: "0"
rounded:
  sm: "6px"
  md: "10px"
  lg: "12px"
spacing:
  xs: "4px"
  sm: "8px"
  md: "16px"
  lg: "24px"
  xl: "32px"
  section: "28px"
components:
  button-primary:
    backgroundColor: "{colors.brand}"
    textColor: "#FFFFFF"
    rounded: "{rounded.sm}"
    padding: "0 18px"
    height: "42px"
  button-ghost:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.sm}"
    padding: "0 18px"
    height: "42px"
  status-pill:
    backgroundColor: "{colors.soft}"
    textColor: "{colors.muted}"
    rounded: "999px"
    padding: "4px 10px"
  input:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.sm}"
    height: "40px"
    padding: "0 12px"
---

# Design System — Microbial NGS

## Product

产品用途见 [README.md](README.md)。术语以 `CONTEXT.md` 为准。任务状态字面量见 `docs/api_contract.md`。

定位：科研分析工作台（Operate）。信息与数据优先于装饰。品牌色主色约 `#3C4F9C`。界面文案为简体中文，口吻精确、克制。无障碍目标 WCAG 2.1 AA。前端为 Flask + Jinja2 模板 + 静态 CSS/JS。指标与进度只展示后端真实字段。

## Overview

Operate 模式：科研人员在侧栏导航的工作台中完成上传、配置、排队监控与报告阅读。视觉世界是**实验室测序台账 + 生命科学 SaaS 数据台**的克制合成：浅纸面、深蓝侧栏、单一品牌蓝作为行动色，表格与状态标签承担信息结构。仪表盘式装饰图和额外卡片层都不进入这套界面。

签名：侧栏品牌条 + 清晰页面标题（无英文 eyebrow）+ 状态 pill（色点 + 文字）+ 等宽数字/任务 ID。

## Colors

| Token | Hex | 用途 |
|-------|-----|------|
| paper | `#F4F6FA` | 页面底 |
| surface | `#FFFFFF` | 面板、表单、表格 |
| ink | `#152038` | 主文字 |
| muted | `#5C657A` | 次要说明（≥4.5:1） |
| brand | `#3C4F9C` | 主按钮、链接、焦点 |
| sidebar | `#141B3A` | 主导航底；`sidebar-text` 文字、`sidebar-line` 分隔线、`sidebar-accent` 强调（均在深色底上使用） |
| success / warn / danger / info | 见 frontmatter（各有 `-soft` 底色） | 状态；必须配合文字标签 |
| accent / accent-soft | `#1B7F79` / `#E3F2F0` | 青绿辅助色，只用于图表数据色与指标强调（报告关键指标、首页柱图）；不用于按钮、导航、链接或状态。`accent` 在白底上对比度约 4.8:1，不要把它写在 `accent-soft` 底上 |
| log-* | 见 frontmatter | 仅运行日志面板 |

组件只引用 token，不写新的十六进制色；`tests/test_design_system.py` 检查 `:root` 与本文件一致，并限制 `:root` 之外的十六进制色数量只减不增。禁止大面积紫蓝渐变与玻璃拟态。选中文本使用 brand-soft 底 + ink 字。

**主题**：只有浅色主题。所有颜色都是 `:root` 里的 token，页面里的 `color-scheme: light` 是唯一的主题声明；组件里不写十六进制色（测试里的棘轮保证这一点）。运行日志面板与侧栏本来就是深色。

## Typography

- **UI / 标题**：Source Sans 3（拉丁，变量体，自托管）；中文走系统黑体栈：Noto Sans SC（已安装时优先）、PingFang SC、Microsoft YaHei、Noto Sans CJK SC。
- **数据 / ID / 路径**：IBM Plex Mono（400 / 500 / 600，自托管）。
- 字体文件在 `web/static/fonts/`，`assets/fonts/` 是静态预览用的镜像（`scripts/sync_pages_style.sh`）；两处 `@font-face` 都用相对路径 `fonts/…`，`font-display: swap`，不依赖外部站点（线上 CSP 为 `'self'`，内网也无外网）。
- 小字号用三档 token：`--text-xs` 12px、`--text-sm` 13px、`--text-md` 15px（正文）；全站没有小于 12px 的文字，标题与大数字使用更大的尺寸。表格和数字加 `font-variant-numeric: tabular-nums`。
- 等宽标签的字距不超过 `.04em`，不做英文大写 eyebrow。
- 页面 H1 约 1.75–2rem，H2 约 1.125–1.25rem。
- 触屏宽度（≤768px）下所有输入框、下拉框和文本域使用 16px，避免 iOS 聚焦时自动放大页面；桌面端控件保持 14px。
- 不使用 Inter / Sora 作为品牌字体。

## Layout

- 壳：固定侧栏（桌面）+ 顶栏通知/账号 + `main.dashboard` 内容宽 `min(1440px, 100% - 边距)`。
- 断点：1440 / 1280 / 1024 / 768 / 390。平板以下侧栏收为抽屉；数据表横向滚动，不挤压列至不可读（任务列表窄屏例外，见下）。
- 任务列表在窄屏（≤680px）把每行堆叠为卡片（含勾选框与多行内容）；其他数据表仍横向滚动。
- 间距：区块间距 `--section-gap`（28px）；组内更紧、组间更疏。
- 页面首屏：标题 + 一句说明 + 主 CTA；避免指标卡淹没操作入口。

## Elevation & Depth

- 默认用 1px `line` 描边界定表面；阴影 `--shadow` 仅用于浮层（通知、确认框）与需要抬起的主面板，单层、有偏移。
- 禁止双边框+大阴影叠出的“幽灵卡片”，禁止左侧色条等装饰性色边；状态只用 pill 的色点与文字表达，错误提示用整圈 1px danger 描边。

## Shapes

- 圆角只有三档：`--radius-sm` 6px（控件、标签、小徽章）、`--radius-md` 10px、`--radius` 12px（面板）；状态 pill 与圆点用 999px / 50%。
- 避免过大圆角（>16px）与圆角胶囊按钮作为默认。

## Components

- **Button**：primary（实心 brand）、ghost（描边）、cancel（danger 描边）、danger（实心危险）。禁用态降低透明度并 `cursor: not-allowed`/`wait`。
- **Input / Select**：明确 label、焦点 3px brand outline；错误用 `role="alert"` 文案关联。
- **Status pill**：色点 + 中文状态名；partial_success / cancelling 不得伪装成 succeeded / cancelled。
- **Data table**：表头 soft 底、行 hover 轻底；空状态一句说明 + 可选 CTA。
- **Wizard tabs**：组装提交流程四步；当前步 `aria-selected`。
- **运行日志面板**：唯一的深色终端风格表面，使用 `log-*` token（`log-bg` 底、`log-text` 字、`log-dim` / `log-faint` 次要文字、`log-line` 描边），其他位置不用深色块。
- **Step bar（步骤进度）**：一段一个流水线阶段（ValidateFastq、fastp、各组装方法、分析汇总），色块表示该阶段的真实状态（成功 / 进行中 / 失败 / 取消或跳过 / 未开始），旁边必须有文字「已完成 N / 共 M 步 · 当前阶段」。没有后端上报的百分比时不画百分比。
- **Alert**：行内提示，四种语气（info / success / warn / danger），整圈 1px 描边 + 对应 soft 底；错误用 `role="alert"`，其他用 `role="status"`。
- **Tooltip**：`?` 触发钮（可聚焦）+ `role="tooltip"` 文本，悬停或键盘聚焦时显示，按 Esc 关闭；只放补充说明，不放必须阅读的内容。
- **Skeleton**：异步加载占位，减弱动效时不动。
- **Metric tile**：报告摘要中 N50 / L50 / GC (%) / Largest contig 使用 `is-accent`（`--accent` 字色与描边），其他指标保持中性。
- **Gauge / Chart**：用原生 `<progress>` 与内联 SVG 表达占用率和柱图，数值写在属性里（CSP 禁止内联 `style`）；图表只画后端真实数据，旁边有可读的文字数值。
- **File uploader**：拖放与键盘可选文件并存；显示文件名截断、大小、进度与校验状态。

## Do's and Don'ts

**Do**

- 指标与进度只展示后端提供的字段。
- 用文字区分 queued / running / cancelling / partial_success。
- 保持中文主导航与页面标题；英文仅用于软件名（fastp、QUAST、SPAdes）与等宽 ID。唯一的英文大写例外是品牌字标 `MICROBIAL NGS`（顶栏、登录页、预览页侧栏）。
- 保证键盘可达与可见焦点。

**Don't**

- 英文 ALL-CAPS eyebrow / kicker / 页脚压在中文页面上（品牌字标除外）。
- 用 N50 或红绿自动“推荐最佳组装”。
- 编造 CPU/内存/进度百分比。
- 引入新前端框架或大型 UI 库。
- 卡片套卡片、无意义装饰图标行、大面积渐变。
