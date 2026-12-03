# 命令行用法

## 总控流水线

在已安装宿主机依赖、设置 `TOOL_RUNTIME=docker` 且已构建工具镜像的环境中：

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

查看参数：

```bash
python3 /path/to/bacterial_assembly/run_pipeline.py --help
```

### 主要参数


- `--r1` / `--r2`：双端 FASTQ（`.fastq`、`.fq` 或其 gzip）
- `--outdir`：空结果目录
- `--sample`：样本名（默认 `sample`）
- `--assembler`：可重复；`spades`、`unicycler`、`shovill`、`megahit`；同方法不可重复
- `--spades-kmers` / `--spades-careful`：仅在选择 SPAdes 时生效
- `--job-id`：可选 UUID；Web worker 总会传入，命令行可省略

命令行、Web 表单和 API 均不接受手动线程数或内存上限。

## 执行顺序与退出码

1. fastp 过滤并生成报告  
2. CLI 按 `--assembler` 顺序逐个组装；Web 将所选方法分别入队，默认单个组装 Worker 逐个执行；失败不取消其他方法
3. 某方法成功后，对其原始组装和非空长度筛选结果跑 QUAST  
4. 只汇总本次成功的原始组装  

写出 `assembly_outcome.json`（临时文件后原子替换）：

| 情况 | 退出码 | 声明状态 |
| --- | --- | --- |
| 全部组装方法成功 | 0 | `succeeded` |
| 至少一种成功且至少一种失败 | 3 | `partial_success` |
| 全部失败，或 fastp 等前置失败 | 1 | `failed` |

CLI 非零表示未全部成功。Web 将部分成功记为 `partial_success`（部分完成），不会仅因退出码非零记为 `failed`。

## 资源

总控读取主机逻辑 CPU 与物理内存，并检查 cgroup v1/v2 限制。CPU 预算采用主机、CPU quota 与 cpuset 中最严格的有效上限；内存预算采用主机、cgroup 与 Docker Engine 可见内存中的最小值。工具参数按预算的 90% 配置（向下取整，至少 1 线程、1 GiB），分配信息写入 `run.log`。

CLI 顺序运行各方法；Web 默认使用一个组装 Worker。若运行多个组装 Worker，不同方法工作项可以并行，但每项使用相同的任务线程数，不按并行数拆分。独立运行 fastp 或组装脚本时按当前主机/cgroup 预算取 90%；独立运行 QUAST 时，其工具线程参数默认采用 `os.cpu_count()`。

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

组装方法参数见 [assembly_methods.md](assembly_methods.md)。结果说明见 [output.md](output.md)。
