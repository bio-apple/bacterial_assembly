# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

- 微生物学研究人员：提交 Illumina 双端 FASTQ，比较多种组装方法的 QUAST 指标，下载结果。
- 生物信息学研究人员：关注流水线步骤、工作项状态、日志与可复现参数。
- 实验室技术人员：按样本编号批量上传、核对配对、跟踪排队与取消。
- 管理员（含内置 admin）：账号管理、硬件与目录信息、服务维护、恢复出厂设置；普通用户只处理自己的任务并可修改自己的密码。

## Product Purpose

微生物 NGS 数据分析系统；当前核心开放模块为细菌基因组 de novo 组装。用户上传一对 Illumina 双端 FASTQ，经 ValidateFastq → fastp → 所选组装方法 → Contig 长度筛选 → QUAST，得到 comparison.tsv / assembly_outcome.json 等结果，并可下载。

成功意味着：任务状态与工作项状态与 PostgreSQL 真源一致；指标来自后端真实结果；不虚构 GC、深度或“最佳组装”推荐。

## Positioning

成熟的科研分析工作台（Operate），不是通用 CRUD 管理后台，也不是营销落地页。信息与数据优先于装饰。

## Brand Commitments

- 产品名：微生物 NGS 数据分析系统（MICROBIAL NGS）。
- 品牌色沿用仓库约定的 NCBI 启发蓝紫主色：主色约 `#3C4F9C`，侧栏深蓝，浅纸面背景。
- 术语以 `CONTEXT.md` 为准（样本编号 vs 样本名称、排队中 vs 工作项投递、部分完成等）。
- 视觉关键词：Scientific, Professional, Clean, Precise, Trustworthy, Data-driven, Modern, Minimal。
- 禁止：大面积紫蓝渐变、卡片套卡片、无意义图标堆砌、用红绿暗示生物学优劣、编造进度百分比或未提供的指标。进度只用真实步骤计数（步骤进度）。

## Constraints

- 前端：Flask + Jinja2 模板 + 静态 CSS/JS；不迁移 React/Vue/Next。
- 后端契约：API 格式见 `docs/api_contract.md`；任务状态机、全局 FIFO 队列、PG 为真源、Redis 只做投递、工具只通过 Docker 运行。
- 任务状态必须区分：queued / running / cancelling / cancelled / succeeded / partial_success / failed。
- 无障碍目标：WCAG 2.1 AA。
- 界面文案为简体中文；状态标签与导航不加无必要的英文 eyebrow。

## Accessibility

目标 WCAG 2.1 AA：语义化结构、可见 focus、表单 label、状态不只靠颜色、`prefers-reduced-motion`、图表/表格有文字替代。

## Voice

精确、克制、科研口吻。错误说明问题与可采取的下一步。不夸大、不替用户做生物学结论。
