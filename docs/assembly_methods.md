# 质控、组装方法与参数

可选组装方法：`spades`、`unicycler`、`shovill`、`megahit`。页面上的「组装器」即组装方法。至少选择一种；同一任务内不可重复。所有方法共用同一份 fastp 过滤后 reads。

当前流程运行 ValidateFastq（仅 Web）、fastp、上述四种组装方法、长度筛选和 QUAST。不运行 FastQC 或 MultiQC。

执行顺序见 [usage.md](usage.md)。Web 调度见 [architecture.md](architecture.md)。

每次任务的实际工具版本来自容器内版本探测，写入该次运行的 `versions.txt`。Dockerfile 不钉工具版本。

## ValidateFastq

仅 Web 任务在 fastp 之前运行。对任务输入 R1 与 R2 分别调用 `biopet-validatefastq`。进程退出码为 0 且日志含 `no errors found`、同时不含 `Error found at readnumber` 才接受。任一端失败则整步失败，任务记为 `failed`，不进入组装。

CLI `run_pipeline.py` 不运行 ValidateFastq。

## fastp

- 脚本：`scripts/run_fastp.py`
- 线程：`--thread`
- 输出：`<sample>_R1.fastq.gz`、`<sample>_R2.fastq.gz`、`<sample>_fastp.json`、`<sample>_fastp.html`
- 使用 fastp 默认过滤参数；本仓库不额外传入接头或质量阈值

fastp 失败则后续组装不启动。

## SPAdes

- 脚本：`scripts/run_spades.py`
- 线程 / 内存：`-t`、`-m`（GiB）
- `--spades-kmers`：逗号分隔奇数，最大 127；省略则用 SPAdes 默认
- `--spades-careful`：传入 `--careful`
- 成功时输出：`assemblies/spades/contigs.fasta`

适用：需要 SPAdes 隔离株组装，或需要指定 k-mer / careful 的任务。

## Unicycler

- 脚本：`scripts/run_unicycler.py`
- 运行环境：镜像内 `/opt/conda/envs/unicycler`（含依赖 SPAdes）
- 仅 Illumina 短读：传入 `-1`/`-2`，不传长读参数 `-l`
- 线程 / 内存：`-t`；通过 `--spades_options` 传入 `-m`
- 成功时输出：`assemblies/unicycler/assembly.fasta`

适用：仅有 Illumina 双端短读、需要 Unicycler 短读组装路径的任务。

## Shovill

- 脚本：`scripts/run_shovill.py`
- 显式 `--assembler skesa`；SKESA 与 Shovill 同在镜像 `/opt/conda/bin`，版本检查也在容器内执行
- 线程 / 内存：`--cpus`、`--ram`（GiB）
- 成功时输出：`assemblies/shovill/contigs.fa`

适用：需要 Shovill 包装下的 SKESA 组装。本仓库不提供其他 Shovill 组装器选项。

## MEGAHIT

- 脚本：`scripts/run_megahit.py`
- 线程 / 内存：`--num-cpu-threads`、`--memory`（字节）
- 成功时输出：`assemblies/megahit/final.contigs.fa`

适用：需要 MEGAHIT 组装的任务。MEGAHIT 要求输出目录尚不存在，脚本会先去掉空目录再启动。

## 长度筛选与 QUAST

方法成功后生成 `contigs_gt500bp.fasta` 与 `contigs_gt1000bp.fasta`（严格大于阈值，可为空）。QUAST 以无参考方式评估原始组装和非空筛选结果；空筛选跳过 QUAST。QUAST 使用 `--threads`，写出 `report.tsv`。

组装成功后 QUAST 失败只记评估失败，不把该方法改记为组装失败。

不要把 N50 当作唯一质量标准，也不要按单一指标给方法排序或推荐最佳组装。比较时应同时看连续性、总长度、contig 数量和 GC 等指标，并区分三个长度口径。Web 任务详情可在「原始组装 / >500 bp / >1000 bp」之间切换查看指标。

## 流水线限制

- 只处理 Illumina 双端短读
- 不根据生物学准则判定样本失败
- 不运行 FastQC / MultiQC
- 线程与内存由系统按主机预算分配，调用方不能指定
- 一种方法失败不取消其他已选方法

## 软件文档

流程调用的工具，参数约定依据各项目文档：

- [Unicycler Illumina-only 用法](https://github.com/rrwick/Unicycler#quick-usage)：只用 `-1`/`-2`；`-l` 是长读长输入。
- [Shovill 参数](https://github.com/tseemann/shovill#advanced-options)：双端 `--R1`/`--R2`、资源 `--cpus`/`--ram`、`--assembler skesa`。
- [MEGAHIT 用法](https://github.com/voutcn/megahit#usage)：双端 `-1`/`-2`，输出目录 `-o`。
- [QUAST 用法](https://github.com/ablab/quast#usage)：无参考评估；`report.tsv` 为可解析指标表。

镜像中的工具路径见 [docker_tools.md](docker_tools.md)。
