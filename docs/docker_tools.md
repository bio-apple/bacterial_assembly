# 生信工具镜像

ValidateFastq、fastp、四种组装软件和 QUAST 在统一工具镜像中运行。应用进程（Web / Worker）通过 Docker Engine 启动容器；镜像名、可执行文件与挂载由注册表白名单约束，用户不能覆盖。

当前流程不运行 FastQC 或 MultiQC。

## 镜像与路径

默认镜像：`bacterial:latest`（`docker/Dockerfile`）。运行时镜像名以 YAML `docker.tool_image` 为准，并由 `ASSEMBLY_TOOL_IMAGE` 覆盖注册表中的镜像标签。工具路径与可执行文件以 `config/software_registry.yaml` 为准：

| 工具 | 容器内 `bin` | 可执行文件 |
| --- | --- | --- |
| ValidateFastq | `/opt/conda/envs/validatefastq/bin` | `biopet-validatefastq`、`ValidateFastq` |
| fastp | `/opt/conda/bin` | `fastp` |
| Shovill / SKESA | `/opt/conda/bin` | `shovill`、`skesa` |
| MEGAHIT | `/opt/conda/bin` | `megahit` |
| SPAdes | `/opt/conda/envs/spades/bin` | `spades.py` |
| QUAST | `/opt/conda/bin` | `quast.py` |
| Unicycler | `/opt/conda/envs/unicycler/bin` | `unicycler` |

基础层为 Alpine + Miniforge。Dockerfile 当前下载 `Miniforge3-Linux-x86_64.sh`。conda / mamba / pip 包在 Dockerfile 中不钉版本；构建时取频道当前解。每次任务的实际版本写入该次运行的 `versions.txt`，不以 Dockerfile 或文档中的版本号为准。

## 构建

平台由 `./docker/build.sh` 解析：`--platform` > `PLATFORM` > 宿主机判定。脚本接受：`linux/amd64`、`linux/arm64`。Dockerfile 不写死平台。

```bash
./docker/build.sh
# 覆盖示例：./docker/build.sh --platform linux/amd64
```

构建需要外网访问 Alpine、GitHub 与 conda 频道。aarch64 宿主机上的实际构建结果未在本次文档核对中验证。

## 运行时环境变量

| 变量 | 含义 |
| --- | --- |
| `TOOL_RUNTIME` | 只能是 `docker`。未设置时也是 `docker`。其他值会拒绝启动 |
| `ASSEMBLY_TOOL_IMAGE` | 覆盖工具镜像名，须与 YAML `docker.tool_image` 一致 |
| `_ASSEMBLY_JOB_ID` | 容器标签 `bacterial.assembly.job_id` |
| `_ASSEMBLY_STEP_NAME` | 容器标签 `bacterial.assembly.step` |
| `_ASSEMBLY_STEP_ID` | 写入 PostgreSQL `job_steps.container_id` 的步骤主键 |
| `_ASSEMBLY_ASSIGNED_THREADS` | 工具线程参数，同时作为容器 CPU 配额 |
| `_ASSEMBLY_METHOD_MEMORY_GIB` | 工具内存参数；容器内存上限为该值 + 1 GiB。预算算法见 [usage.md](usage.md) |

工具容器：`network_mode=none`、非 privileged、不挂 Docker socket；按任务相关路径同路径 bind；UID/GID 与启动容器的应用进程一致。

## 调用

`scripts/common.run_command` / `record_version`：注册表内的命令走 `scripts/docker_executor.py`。容器内等价于：

```bash
docker run bacterial:latest sh -c 'export PATH=/opt/conda/bin:/opt/conda/envs/...:$PATH && megahit …'
```

`shell_tool_command` 按注册表 `bin` 拼 PATH 与 `LD_LIBRARY_PATH`，再 `exec` 裸命令名。contig 文件名与 QUAST 目录约定见 `scripts/pipeline_core.py` 与 `scripts/length_scopes.py`。contig 过滤与 `summarize_quast.py` 在应用进程内执行。

## 取消

按 job 标签停止相关工具容器，并在确认没有仍在运行的容器后更新任务 / 步骤状态。组装已成功时，QUAST 失败只记评估失败，不改组装成败。
