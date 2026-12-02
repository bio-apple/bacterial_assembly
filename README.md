# 微生物 NGS 数据分析系统

当前分析模块是基因组 de novo 组装。面向一对 Illumina 双端 FASTQ：fastp 过滤与报告、一种或多种组装方法、成功组装上的 QUAST 无参考评估与指标汇总。至少选择一种组装方法。不依据生物学准则判定样本失败，也不根据 N50 自动推荐最佳组装。

项目页：[https://bio-apple.github.io/bacterial_assembly/](https://bio-apple.github.io/bacterial_assembly/) 是静态预览，侧栏与运行中的 Web 一致：首页、分析模块、任务列表、用户管理、硬件信息。预览不能登录、上传或提交。封面仍是项目页入口；任务监控和分析报告可以打开，但不在侧栏里。

## 核心能力

- Web：宿主机 Flask + Gunicorn + Postgres 步骤调度 + Redis/RQ（组装 Worker / QC Worker）；生信软件仅在统一工具镜像 `bacterial:latest` 中运行（[docs/architecture.md](docs/architecture.md)、[docs/host_deployment.md](docs/host_deployment.md)）
- 可选 SPAdes、Unicycler（Illumina-only）、Shovill/SKESA、MEGAHIT；默认组装串行，失败互不影响
- 资源：工具参数约 90% 配额；容器另有 CPU/内存上限（内存为配额 + 1 GiB）
- CLI（`run_pipeline.py`）与 Web；分片上传、校验、取消、部分完成与重新分析

## 分析流程

```text
双端 FASTQ
  → fastp（过滤 + HTML/JSON）
  → 按选择顺序串行组装（失败不取消其余方法）
  → 成功方法：长度筛选（>500 / >1000 bp）+ QUAST
  → comparison.tsv（仅成功原始组装）+ assembly_outcome.json
```

CLI 退出码：全部成功 `0`，部分成功 `3`，全部失败或前置失败 `1`。Web 将部分成功记为 `partial_success`（部分完成），不会仅因非零退出码记为失败。

## 支持的软件与版本

生信工具在统一镜像 `bacterial:latest` 中运行（见 [docs/docker_tools.md](docs/docker_tools.md)）。conda 包不钉版本；具体版本以任务 `versions.txt` 为准。工具包括：fastp、SPAdes、Unicycler（环境内含 SPAdes）、Shovill/SKESA、MEGAHIT、QUAST。

宿主机：Flask、Gunicorn。ValidateFastq 在流水线 fastp 之前、由 QC Worker 在 `bacterial:latest`（`/opt/conda/envs/validatefastq`）运行；上传记录校验只做 gzip。工具运行时只有 `docker`。部署环境见 [docs/host_deployment.md](docs/host_deployment.md)。

## 安装与快速开始

```bash
./docker/build.sh
# 配置 /etc/bacterial-assembly/assembly.env 后：
sudo ./deploy/install_host.sh --repo /opt/bacterial-assembly --data-root /srv/bacterial-assembly/data
```

CLI 示例：

```bash
export PYTHONPATH=/path/to/bacterial_assembly TOOL_RUNTIME=docker
python3 run_pipeline.py \
  --r1 reads_R1.fastq.gz \
  --r2 reads_R2.fastq.gz \
  --outdir results/isolate_01 \
  --sample isolate_01 \
  --assembler spades \
  --assembler megahit
```

参数、资源与独立脚本见 [docs/usage.md](docs/usage.md)。部署见 [docs/host_deployment.md](docs/host_deployment.md)，账号与任务状态见 [docs/web_deployment.md](docs/web_deployment.md)。开发测试见 [docs/developer_guide.md](docs/developer_guide.md)。

## 输入文件要求

- 成对的 R1/R2：`.fastq`、`.fq` 或其 gzip
- 至少一种组装方法；`--spades-kmers`（奇数、≤127）与 `--spades-careful` 仅在选择 SPAdes 时有效
- Web：分片上传后需通过字节校验与记录校验（gzip）；创建任务前再做 R1/R2 配对检查；ValidateFastq 在流水线 fastp 之前运行

## 结果文件说明

结果目录须为空。成功方法写出原始 contig 与 `contigs_gt500bp.fasta` / `contigs_gt1000bp.fasta`；另有 `fastp/`、`quast/`、`comparison.tsv`（若有成功方法）、`assembly_outcome.json`、`stages.json`、`run.log`、`versions.txt`。

字段与口径说明见 [docs/output.md](docs/output.md)。

## 注意事项

- 工具镜像构建平台：`--platform` > `PLATFORM` > 宿主机判定；支持 `linux/amd64` 与 `linux/arm64`
- 不要把宿主机物理内存直接当成容器可用内存；以 cgroup 有效上限为准
- 命令行与 Web 均不提供手动线程数/内存参数
- 部分组装方法失败时其余方法继续；Web 为部分完成，CLI 退出码为 3
- 不根据 N50 推荐「最佳」组装

## 引用与许可

软件文档链接见 [docs/references.md](docs/references.md)。仓库根目录当前未附带 `LICENSE` 文件；许可条款以维护者声明为准（无法从代码自动确认）。

## 详细文档

| 文档 | 内容 |
| --- | --- |
| [docs/architecture.md](docs/architecture.md) | 系统架构与调度 |
| [docs/data_model.md](docs/data_model.md) | 数据存储模型 |
| [docs/host_deployment.md](docs/host_deployment.md) | 宿主机部署 |
| [docs/docker_tools.md](docs/docker_tools.md) | 生信工具镜像 |
| [docs/web_deployment.md](docs/web_deployment.md) | Web 账号与任务状态 |
| [docs/developer_guide.md](docs/developer_guide.md) | 开发扩展 |
| [docs/usage.md](docs/usage.md) | 命令行用法与资源 |
| [docs/assembly_methods.md](docs/assembly_methods.md) | 组装方法与参数 |
| [docs/output.md](docs/output.md) | 结果与指标 |
| [docs/security.md](docs/security.md) | 安全与数据清理 |
| [docs/references.md](docs/references.md) | 软件文档链接 |
| [CONTEXT.md](CONTEXT.md) | 领域术语 |
