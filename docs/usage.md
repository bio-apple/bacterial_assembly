# 命令行用法

在已安装宿主机依赖、设置 `TOOL_RUNTIME=docker` 且已构建工具镜像的环境中运行。Web 上传、提交与结果页见 [web_deployment.md](web_deployment.md)。

## FASTQ 要求

- 必须同时提供 `--r1` 与 `--r2`，且二者是不同文件
- 文件须存在、可读、非空
- CLI 不检查扩展名，也不做配对检查或 ValidateFastq；Web 要求 `.fastq`、`.fq`、`.fastq.gz` 或 `.fq.gz`，并在入队前做记录校验与配对检查，入队后做 ValidateFastq
- `--sample` 须以字母或数字开头，其后只能是字母、数字、点、下划线或连字符；默认 `sample`

## 总控流水线

```bash
export PYTHONPATH=/path/to/bacterial_assembly
export TOOL_RUNTIME=docker
python3 /path/to/bacterial_assembly/run_pipeline.py \
  --r1 reads_R1.fastq.gz \
  --r2 reads_R2.fastq.gz \
  --outdir results/isolate_01 \
  --sample isolate_01 \
  --assembler spades \
  --assembler megahit \
  --spades-kmers 21,33,55,77 \
  --spades-careful
```

```bash
python3 /path/to/bacterial_assembly/run_pipeline.py --help
```

- `--r1` / `--r2`：双端 FASTQ
- `--outdir`：不存在或为空的结果目录
- `--sample`：样本编号（默认 `sample`）
- `--assembler`：可重复；`spades`、`unicycler`、`shovill`、`megahit`；同方法不可重复
- `--spades-kmers` / `--spades-careful`：仅在选择 SPAdes 时生效
- `--job-id`：可选 UUID；Web worker 总会传入，命令行可省略。传入后写出 `process.json`

命令行、Web 表单和 API 不接受手动线程数或内存上限。

## 执行顺序与退出码

1. fastp 过滤并生成报告
2. 按 `--assembler` 顺序逐个组装；失败不取消其他方法
3. 某方法成功后，对其原始组装和非空长度筛选结果跑 QUAST
4. 只汇总本次成功的原始组装

| 情况 | 退出码 | `assembly_outcome.json` |
| --- | --- | --- |
| 全部组装方法成功 | 0 | `succeeded` |
| 至少一种成功且至少一种失败 | 3 | `partial_success` |
| 全部失败，或 fastp 等前置失败 | 1 | `failed` |

Web 将部分成功记为 `partial_success`。调度方式见 [architecture.md](architecture.md)。

## 资源

总控读取主机逻辑 CPU 与物理内存，并检查 cgroup v1/v2 限制。CPU 预算采用主机、CPU quota 与 cpuset 中最严格的有效上限；内存预算采用主机、cgroup 与 Docker Engine 可见内存中的最小值。工具参数按预算的 90% 配置（向下取整，至少 1 线程、1 GiB），分配信息写入 `run.log`。

独立运行 fastp 或组装脚本时，若未设置 `_ASSEMBLY_ASSIGNED_THREADS`，线程按当前主机/cgroup 预算取 90%。独立运行 QUAST 时，若未设置该变量，工具线程参数默认采用 `os.cpu_count()`。

## 独立脚本

```bash
python3 scripts/run_fastp.py --help
python3 scripts/run_spades.py --help
python3 scripts/run_unicycler.py --help
python3 scripts/run_shovill.py --help
python3 scripts/run_megahit.py --help
python3 scripts/run_quast.py --help
python3 scripts/filter_contigs.py --help
python3 scripts/summarize_quast.py --help
```

可用 `--log` 和 `--versions-file`；省略时写在该步骤结果目录的上级目录。

## 常见用法错误

| 现象 | 原因 |
| --- | --- |
| `each assembler may be selected only once` | 同一 `--assembler` 重复 |
| `--spades-kmers and --spades-careful require --assembler spades` | 未选 SPAdes 却传了 SPAdes 参数 |
| `k-mer sizes must be odd and at most 127` | k-mer 不是奇数或大于 127 |
| `R1 and R2 must be different files` | 两个参数指向同一文件 |
| `output directory must be empty` | `--outdir` 已存在且非空 |
| `TOOL_RUNTIME must be 'docker'` | 设置了 `docker` 以外的运行时 |
| `required Docker image is missing` | 未构建或镜像名与配置不一致 |

组装方法参数见 [assembly_methods.md](assembly_methods.md)。结果说明见 [output.md](output.md)。
