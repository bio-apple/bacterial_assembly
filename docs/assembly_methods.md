# 组装方法与参数

可选方法：`spades`、`unicycler`、`shovill`、`megahit`。页面上的「组装器」即组装方法。至少选择一种；同一任务内不可重复。所有方法共用同一份 fastp 过滤后 reads。

CLI 按 `--assembler` 顺序逐个执行。Web 在 fastp 成功后将每种方法作为独立工作项入队；默认部署运行一个组装 Worker，按队列逐个执行。若运行多个组装 Worker，不同方法可以并行，但每项使用相同的任务线程数，不会按并行数自动拆分。

## SPAdes

- 脚本：`scripts/run_spades.py`
- 线程 / 内存：`-t`、`-m`（GiB）
- `--spades-kmers`：逗号分隔奇数，最大 127；省略则用 SPAdes 默认
- `--spades-careful`：仅在选择 SPAdes 时生效
- 成功时输出：`assemblies/spades/contigs.fasta`

## Unicycler

- 脚本：`scripts/run_unicycler.py`
- 运行环境：镜像 `bacterial:latest`，路径 `/opt/conda/envs/unicycler`（含依赖 SPAdes）
- 仅 Illumina 短读：传入 `-1`/`-2`，不传长读参数 `-l`
- 线程 / 内存：`-t`；通过 `--spades_options` 传入 `-m`
- 成功时输出：`assemblies/unicycler/assembly.fasta`

## Shovill

- 脚本：`scripts/run_shovill.py`
- 显式 `--assembler skesa`；SKESA 与 Shovill 同在镜像 `/opt/conda/bin`，版本检查也在容器内执行
- 线程 / 内存：`--cpus`、`--ram`（GiB）
- 成功时输出：`assemblies/shovill/contigs.fa`

## MEGAHIT

- 脚本：`scripts/run_megahit.py`
- 线程 / 内存：`--num-cpu-threads`、`--memory`（字节）
- 成功时输出：`assemblies/megahit/final.contigs.fa`

## 长度筛选与 QUAST

方法成功后生成 `contigs_gt500bp.fasta` 与 `contigs_gt1000bp.fasta`（严格大于阈值，可为空）。QUAST 评估原始组装和非空筛选结果；空筛选跳过 QUAST。

不根据 N50 自动推荐最佳组装。Web 任务详情可在「原始组装 / >500 bp / >1000 bp」之间切换查看指标。

## 软件文档

流程调用的工具，参数约定依据各项目文档：

- [Unicycler Illumina-only 用法](https://github.com/rrwick/Unicycler#quick-usage)：只用 `-1`/`-2`；`-l` 是长读长输入。
- [Shovill 参数](https://github.com/tseemann/shovill#advanced-options)：双端 `--R1`/`--R2`、资源 `--cpus`/`--ram`、`--assembler skesa`。
- [MEGAHIT 用法](https://github.com/voutcn/megahit#usage)：双端 `-1`/`-2`，输出目录 `-o`。
- [QUAST 用法](https://github.com/ablab/quast#usage)：无参考评估；`report.tsv` 为可解析指标表。

镜像中的工具路径见 [docker_tools.md](docker_tools.md)；每次任务的实际版本写入 `versions.txt`。
