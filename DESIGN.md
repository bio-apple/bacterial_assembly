---
name: Microbial NGS
description: 细菌基因组 de novo 组装科研工作台 — 精确、克制、数据优先
colors:
  paper: "#F4F6FA"
  surface: "#FFFFFF"
  ink: "#152038"
  muted: "#5C657A"
  faint: "#8B93A7"
  line: "#D8DCE8"
  soft: "#EBEEF6"
  brand: "#3C4F9C"
  brand-deep: "#2A3A7A"
  brand-soft: "#E6EAF6"
  sidebar: "#141B3A"
  sidebar-text: "#C9D0E8"
  success: "#1F7A52"
  success-soft: "#E2F3EB"
  warn: "#A87920"
  warn-soft: "#F8F0DE"
  danger: "#B83B3B"
  danger-soft: "#FCEAEA"
  info: "#3D56B8"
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

## Overview

Operate 模式：科研人员在侧栏导航的工作台中完成上传、配置、排队监控与报告阅读。视觉世界是**实验室测序台账 + 生命科学 SaaS 数据台**的克制合成：浅纸面、深蓝侧栏、单一品牌蓝作为行动色，表格与状态标签承担信息结构。不追求仪表盘式装饰图，不为“看起来高级”增加卡片层。

签名：侧栏品牌条 + 清晰页面标题（无英文 eyebrow）+ 状态 pill（色点 + 文字）+ 等宽数字/任务 ID。

## Colors

| Token | Hex | 用途 |
|-------|-----|------|
| paper | `#F4F6FA` | 页面底 |
| surface | `#FFFFFF` | 面板、表单、表格 |
| ink | `#152038` | 主文字 |
| muted | `#5C657A` | 次要说明（≥4.5:1） |
| brand | `#3C4F9C` | 主按钮、链接、焦点 |
| sidebar | `#141B3A` | 主导航底 |
| success / warn / danger / info | 见 frontmatter | 状态；必须配合文字标签 |

禁止大面积紫蓝渐变与玻璃拟态。选中文本使用 brand-soft 底 + ink 字。

## Typography

- **UI / 标题**：Source Sans 3 + Noto Sans SC（中文）。
- **数据 / ID / 路径**：IBM Plex Mono。
- 页面 H1 约 1.75–2rem，H2 约 1.125–1.25rem；正文 15px；表格数字 `font-variant-numeric: tabular-nums`。
- 不使用 Inter / Sora 作为品牌字体。

## Layout

- 壳：固定侧栏（桌面）+ 顶栏通知/账号 + `main.dashboard` 内容宽 `min(1440px, 100% - 边距)`。
- 断点：1440 / 1280 / 1024 / 768 / 390。平板以下侧栏收为抽屉；表格横向滚动，不挤压列至不可读。
- 间距：区块间距 `--section-gap`（28px）；组内更紧、组间更疏。
- 页面首屏：标题 + 一句说明 + 主 CTA；避免指标卡淹没操作入口。

## Elevation & Depth

- 默认用 1px `line` 描边界定表面；阴影 `--shadow` 仅用于浮层（通知、确认框）与需要抬起的主面板，单层、有偏移。
- 禁止双边框+大阴影叠出的“幽灵卡片”，禁止左侧色条伪装饰。

## Shapes

- 控件圆角 6–10px；状态 pill 可用全圆。
- 避免过大圆角（>16px）与圆角胶囊按钮作为默认。

## Components

- **Button**：primary（实心 brand）、ghost（描边）、cancel（danger 描边）、danger（实心危险）。禁用态降低透明度并 `cursor: not-allowed`/`wait`。
- **Input / Select**：明确 label、焦点 3px brand outline；错误用 `role="alert"` 文案关联。
- **Status pill**：色点 + 中文状态名；partial_success / cancelling 不得伪装成 succeeded / cancelled。
- **Data table**：表头 soft 底、行 hover 轻底；空状态一句说明 + 可选 CTA。
- **Wizard tabs**：组装提交流程四步；当前步 `aria-selected`。
- **File uploader**：拖放与键盘可选文件并存；显示文件名截断、大小、进度与校验状态。

## Do's and Don'ts

**Do**

- 指标与进度只展示后端提供的字段。
- 用文字区分 queued / running / cancelling / partial_success。
- 保持中文主导航与页面标题；英文仅用于软件名（fastp、QUAST、SPAdes）与等宽 ID。
- 保证键盘可达与可见焦点。

**Don't**

- 英文 ALL-CAPS eyebrow / kicker 压在中文标题上。
- 用 N50 或红绿自动“推荐最佳组装”。
- 编造 CPU/内存/进度百分比。
- 引入新前端框架或大型 UI 库。
- 卡片套卡片、无意义装饰图标行、大面积渐变。
