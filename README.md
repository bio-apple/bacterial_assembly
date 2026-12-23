# 微生物 NGS 数据分析系统

本系统面向实验室内网，对 Illumina 双端 FASTQ 做基因组 de novo 组装。当前开放的分析模块是基因组 de novo 组装：过滤 reads、按所选方法组装、用 QUAST 评估，并给出比较表。系统不依据生物学准则判定样本失败，也不根据 N50 或其他单一指标推荐最佳组装。

项目页 [https://bio-apple.github.io/bacterial_assembly/](https://bio-apple.github.io/bacterial_assembly/) 是管理员视图的静态预览，使用占位内容，不能登录、上传或访问后端。活页模板在 `web/templates`。

## 当前能力

- 输入：一对 Illumina 双端 FASTQ（`.fastq`、`.fq` 或其 gzip）
- 质控：Web 任务先做 ValidateFastq 记录检查；随后 fastp 过滤并生成报告
- 组装方法（至少一种，同一任务内不可重复）：`spades`、`unicycler`、`shovill`（SKESA）、`megahit`
- 评估：方法成功后按原始组装、长度大于 500 bp、长度大于 1000 bp 三个口径跑无参考 QUAST
- 运行时：Flask / Gunicorn 与 RQ Worker 在宿主机；生信工具只在 Docker 镜像 `bacterial:latest` 中运行
- 数据：PostgreSQL 保存账号、样本、上传与任务；Redis / RQ 只承担队列与短期协调

流水线概要：ValidateFastq（仅 Web）→ fastp → 各组装方法 → 长度筛选 → QUAST → 汇总。CLI 从 fastp 开始，不做 ValidateFastq。

## 安装与启动

默认剖面是实验室固定机部署。完整步骤见 [docs/host_deployment.md](docs/host_deployment.md)；CentOS 8 见 [docs/centos8_install.md](docs/centos8_install.md)。`install_host.sh` 不安装系统包，也不改防火墙。

```bash
# 先按 docs/host_deployment.md 装好 Python / PostgreSQL / Redis / Docker
./docker/build.sh
sudo ./deploy/install_host.sh --repo /opt/bacterial-assembly --data-root /srv/bacterial-assembly/data
# 编辑 /etc/bacterial-assembly/host-deployment.yaml 与 assembly.env 后：
PYTHONPATH=. python3 deploy/check_host.py
sudo ./deploy/install_host.sh --start
```

浏览器访问配置中的 Web 端口（默认 `8000`）。首次若还没有 `admin`，初始口令为 `123456`，登录后必须改密。账号与页面见 [docs/web_deployment.md](docs/web_deployment.md)。

## 使用入口

Web：登录后在基因组 de novo 组装页上传 R1/R2，选择组装方法并提交。任务进入全局 FIFO 队列。

CLI：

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

参数见 [docs/usage.md](docs/usage.md)。组装方法见 [docs/assembly_methods.md](docs/assembly_methods.md)。结果文件见 [docs/output.md](docs/output.md)。

## 当前限制

- 只接受双端 FASTQ，不接受单端或长读长
- 命令行、Web 表单和 API 不接受手动线程数或内存上限
- 同一时刻至多有一个 Web 分析任务处于运行中
- 流程不运行 FastQC 或 MultiQC
- 不根据单一指标给组装方法排序或推荐

## 文档

| 文档 | 内容 |
| --- | --- |
| [docs/host_deployment.md](docs/host_deployment.md) | 宿主机安装、升级、备份与恢复 |
| [docs/centos8_install.md](docs/centos8_install.md) | CentOS 8 安装（`/staging/fanyucai/bacterial_assembly`） |
| [docs/web_deployment.md](docs/web_deployment.md) | Web 登录、账号、上传与任务操作 |
| [docs/usage.md](docs/usage.md) | 命令行用法与资源 |
| [docs/assembly_methods.md](docs/assembly_methods.md) | 质控、组装方法与参数 |
| [docs/output.md](docs/output.md) | 结果文件与指标 |
| [docs/docker_tools.md](docs/docker_tools.md) | 生信工具镜像 |
| [docs/security.md](docs/security.md) | 安全与数据清理 |
| [docs/architecture.md](docs/architecture.md) | 运行时架构、调度与数据存储 |
| [docs/api_contract.md](docs/api_contract.md) | HTTP JSON 契约与任务状态 |
| [docs/developer_guide.md](docs/developer_guide.md) | 开发与测试 |
| [CONTEXT.md](CONTEXT.md) | 领域术语 |
| [DESIGN.md](DESIGN.md) | 界面设计 |

仓库未附带 `LICENSE` 文件，许可条款以维护者声明为准。
