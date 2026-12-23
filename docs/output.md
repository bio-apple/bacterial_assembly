# 结果文件与指标

CLI 把结果写到 `--outdir`。Web 任务先写到 `ASSEMBLY_DATA_ROOT/jobs/<id>/work/`，终态后再发布到 `jobs/<id>/output/`，并尽量生成 `archive/<id>.tar.gz`。下文路径相对于该次流水线结果根目录。

## 目录结构

结果目录必须不存在或为空。仅所选且已启动的方法会在 `assemblies/` 下出现目录。

```text
results/isolate_01/
├── assemblies/
│   └── <assembler>/
│       ├── <contigs>              # 方法成功时的原始组装 FASTA
│       ├── contigs_gt500bp.fasta
│       └── contigs_gt1000bp.fasta
├── assembly_outcome.json
├── comparison.tsv                 # 仅成功原始组装；无成功方法时不写
├── fastp/
│   ├── <sample>_R1.fastq.gz
│   ├── <sample>_R2.fastq.gz
│   ├── <sample>_fastp.html
│   └── <sample>_fastp.json
├── quast/
│   └── <assembler>/               # 仅成功方法；空筛选目录可能不存在
│       ├── report.tsv
│       ├── gt500bp/report.tsv
│       └── gt1000bp/report.tsv
├── logs/                          # CLI 各方法日志；Web 另有 ValidateFastq 日志
├── stages.json
├── run.log
└── versions.txt
```

带 `--job-id` 时还会写出 `process.json`。Web 任务另有 `logs/validatefastq/` 与配对检查记录。

原始 contig 文件名：

| 方法 | 原始 FASTA |
| --- | --- |
| `spades` | `contigs.fasta` |
| `unicycler` | `assembly.fasta` |
| `shovill` | `contigs.fa` |
| `megahit` | `final.contigs.fa` |

## 文件何时出现

| 文件 | 何时写出 |
| --- | --- |
| `run.log`、`versions.txt`、`stages.json` | 流水线启动后即创建；失败任务通常仍保留已写入内容 |
| `fastp/` | fastp 成功后 |
| `assemblies/<method>/` 原始 FASTA 与筛选 FASTA | 该方法组装成功后；筛选文件可为空 |
| `quast/<method>/report.tsv` | 该方法组装成功且原始组装非空、QUAST 成功后 |
| `quast/<method>/gt500bp/`、`gt1000bp/` | 对应筛选 FASTA 非空且 QUAST 成功后 |
| `comparison.tsv` | 至少一种方法组装成功，且成功方法的原始 QUAST 报告齐全 |
| `assembly_outcome.json` | 流水线正常收尾或捕获到前置失败时 |
| Web `archive/<id>.tar.gz` | 任务进入终态并成功归档后；下载接口在归档就绪前返回未就绪 |

失败任务可能仍留下已完成步骤的产物。取消保留已完成产物。ValidateFastq 或 fastp 失败时通常没有组装 FASTA 和 `comparison.tsv`。

## 组装结果声明

`assembly_outcome.json` 字段：

- `schema_version`（当前为 `1`）
- `status`：`succeeded` / `partial_success` / `failed`
- `selected_assemblers`
- `successful_assemblers`
- `failed_assemblers`
- `exit_code`

Worker 核对声明、进程退出码，以及每个成功方法的非空 contig；不能只凭 `comparison.tsv` 是否存在判定成功。

Web 任务状态中文标签见 [api_contract.md](api_contract.md)。`partial_success` 表示至少一种所选组装方法成功、且至少一种失败；成功方法的结果仍可用。

## 比较表与口径

`comparison.tsv` 只汇总本次成功的原始组装 QUAST 指标。列包括 `# contigs`、`Total length`、`Largest contig`、`N50`、`L50`、`GC (%)`，以及可选的 `# N's per 100 kbp`（缺失时写「暂无数据」）。长度筛选结果的报告在 `quast/<assembler>/gt500bp/` 与 `gt1000bp/`，不与原始口径混在同一张导出表里。

任务结果页会在「原始组装」「>500 bp」「>1000 bp」各自的比较表下，按组装方法提供对应 FASTA 下载链接；仅显示结果目录中实际存在的文件。报告下载走 `/api/jobs/<id>/reports/html` 与 `/api/jobs/<id>/reports/tsv`。

## 指标解读

这些数字描述连续性、总长度和序列数量，本身不构成生物学合格或优劣结论。

- `# contigs`：该口径下的 contig 条数
- `Total length`：该口径下 contig 总长度
- `Largest contig`：最长 contig
- `N50` / `L50`：连续性指标；N50 更大不等于组装更好
- `GC (%)`：GC 含量，需结合物种背景解读
- `# N's per 100 kbp`：无参考报告中可能缺失

不要把同一口径下更大的数值当作更优组装，也不要跨「原始 / >500 bp / >1000 bp」直接比较。不要按单一指标给方法排序。

## 部分完成与失败时可用结果

任务为 `partial_success` 时可下载归档中已有内容：成功方法的 contig、对应 QUAST，以及仅含成功方法的 `comparison.tsv`（若有）。任务为 `failed` 或 `cancelled` 时，以结果目录和日志中实际存在的文件为准。
