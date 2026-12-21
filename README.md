# 微生物 NGS 数据分析系统

当前分析模块是基因组 de novo 组装。输入一对 Illumina 双端 FASTQ，输出过滤报告、组装序列和 QUAST 指标。至少选择一种组装方法。系统不依据生物学准则判定样本失败，也不根据 N50 推荐最佳组装。

项目页 [https://bio-apple.github.io/bacterial_assembly/](https://bio-apple.github.io/bacterial_assembly/) 是管理员视图的静态预览，使用占位内容，不能登录、上传或访问后端。活页模板在 `web/templates`；仓库根目录 `*.html` 是演示分身，由 `tests/test_static_preview.py` 检查关键文案和结构；样式经 `scripts/sync_pages_style.sh` 同步到 `assets/`。

## 安装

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

## 运行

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

参数见 [docs/usage.md](docs/usage.md)。组装方法见 [docs/assembly_methods.md](docs/assembly_methods.md)。

## 输入

- 成对 R1/R2：`.fastq`、`.fq` 或其 gzip
- 至少一种组装方法：`spades`、`unicycler`、`shovill`、`megahit`
- `--spades-kmers`（奇数、≤127）与 `--spades-careful` 仅在选择 SPAdes 时有效

## 输出

结果目录须为空。成功方法写出原始 contig 与长度筛选 FASTA；另有 `fastp/`、`quast/`、`comparison.tsv`（若有成功方法）、`assembly_outcome.json`、`stages.json`、`run.log`、`versions.txt`。字段与口径见 [docs/output.md](docs/output.md)。

## 故障处理

| 现象 | 先看 |
| --- | --- |
| 安装或服务起不来 | [docs/host_deployment.md](docs/host_deployment.md) 常见问题 |
| 局域网打不开、无法登录 | [docs/security.md](docs/security.md)、部署文档中的 cookie / 防火墙 |
| 上传或任务失败 | [docs/web_deployment.md](docs/web_deployment.md) |
| CentOS 8 软件源或版本 | [docs/centos8_install.md](docs/centos8_install.md) |

## 文档

| 文档 | 内容 |
| --- | --- |
| [docs/host_deployment.md](docs/host_deployment.md) | 宿主机安装、升级、备份、故障处理 |
| [docs/centos8_install.md](docs/centos8_install.md) | CentOS 8 安装（`/staging/fanyucai/bacterial_assembly`） |
| [docs/web_deployment.md](docs/web_deployment.md) | Web 登录、账号、上传与任务操作 |
| [docs/usage.md](docs/usage.md) | 命令行用法与资源 |
| [docs/assembly_methods.md](docs/assembly_methods.md) | 组装方法与参数 |
| [docs/output.md](docs/output.md) | 结果文件与指标 |
| [docs/docker_tools.md](docs/docker_tools.md) | 生信工具镜像 |
| [docs/security.md](docs/security.md) | 安全与数据清理 |
| [docs/architecture.md](docs/architecture.md) | 运行时架构、调度与数据存储 |
| [docs/api_contract.md](docs/api_contract.md) | HTTP JSON 契约与任务状态 |
| [docs/developer_guide.md](docs/developer_guide.md) | 开发与测试 |
| [CONTEXT.md](CONTEXT.md) | 领域术语 |
| [DESIGN.md](DESIGN.md) | 界面设计 |

软件文档链接见 [docs/assembly_methods.md](docs/assembly_methods.md)。仓库未附带 `LICENSE` 文件，许可条款以维护者声明为准。
