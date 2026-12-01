# 生信工具镜像

fastp、四种组装软件和 QUAST 在统一工具镜像 `bacterial:latest` 中运行。应用进程（Web / Worker）通过 Docker Engine 启动容器；账号与挂载由注册表白名单约束。

## 镜像与路径

镜像：`bacterial:latest`（`docker/Dockerfile`）。配置：`config/software_registry.yaml`。

| 工具 | 容器内 `bin` |
| --- | --- |
| ValidateFastq | `/opt/conda/envs/validatefastq/bin` |
| fastp | `/opt/conda/bin` |
| Shovill | `/opt/conda/bin` |
| MEGAHIT | `/opt/conda/bin` |
| QUAST（原始、>500 bp、>1000 bp，均为 `quast.py`） | `/opt/conda/bin` |
| SPAdes | `/opt/conda/envs/spades/bin` |
| Unicycler（含其依赖 SPAdes） | `/opt/conda/envs/unicycler/bin` |
| SKESA（Shovill 的组装器） | `/opt/conda/bin` |

基础层为 Alpine + Miniforge；conda / mamba 包在 Dockerfile 中不钉版本；构建时取频道当前解。运行后的具体版本见任务 `versions.txt`。

## 构建

平台由 `./docker/build.sh` 解析：`--platform` > `PLATFORM` > 宿主机判定。支持：`linux/amd64`、`linux/arm64`。Dockerfile 不写死平台。

```bash
./docker/build.sh
# 覆盖示例：./docker/build.sh --platform linux/amd64
```

## 环境变量

| 变量 | 含义 |
| --- | --- |
| `TOOL_RUNTIME` | `docker` 或 `local`（未设置时为 `local`；生产 EnvironmentFile 为 `docker`） |
| `_ASSEMBLY_JOB_ID` | 容器标签 `bacterial.assembly.job_id` |
| `_ASSEMBLY_STEP_NAME` | 容器标签 `bacterial.assembly.step` |
| `_ASSEMBLY_STEP_ID` | 写入 Postgres `job_steps.container_id` 的步骤主键 |
| `_ASSEMBLY_ASSIGNED_THREADS` | 工具线程参数 |
| `_ASSEMBLY_METHOD_MEMORY_GIB` | 工具内存参数；容器 limit = 该值 + 1 GiB。Docker 运行时按 Engine 可见内存与宿主机取更小的一份再算 90%，避免 `--ram` 大于容器里实际能看到的内存 |

工具容器：`network_mode=none`、非 privileged、不挂 Docker socket；按任务目录同路径 bind；UID/GID 与数据卷对齐。

## 调用

`scripts/common.run_command` / `record_version`：注册表内命令且 `TOOL_RUNTIME=docker` 时走 `scripts/docker_executor.py`。容器内等价于：

```bash
docker run bacterial:latest sh -c 'export PATH=/opt/conda/bin:/opt/conda/envs/...:$PATH && megahit …'
```

`shell_tool_command` 按注册表 `bin` 拼 PATH，再 `exec` 裸命令名。contig 文件名与 QUAST 目录约定见 `scripts/pipeline_core.py`。contig 过滤与 `summarize_quast.py` 在应用进程内执行。

## 取消

停止相关工具容器（按 job 标签），并更新任务 / 步骤状态。组装已成功时，QUAST 失败只记评估失败，不改组装成败。
