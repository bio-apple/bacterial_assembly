# 安装与环境

部署步骤见 [host_deployment.md](host_deployment.md)。

## Python 依赖

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-host.txt
```

`requirements-host.txt` 与 `requirements-web.txt` 钉同一组 Web/Worker 依赖。ValidateFastq（流水线 FASTQ 记录检查）、组装与 QUAST 都由 `bacterial:latest` 执行。上传记录校验不含 ValidateFastq。宿主机不安装这些生信二进制。

## 生信工具镜像

```bash
./docker/build.sh
```

构建平台：`--platform` > `PLATFORM` > 宿主机判定。支持 `linux/amd64`、`linux/arm64`。

## 测试

```bash
python3 -m pip install -r requirements-web.txt
PYTHONPATH=. python -m unittest discover -s tests -p 'test_*.py'
bash tests/smoke.sh
```

账号与任务状态见 [web_deployment.md](web_deployment.md)。
