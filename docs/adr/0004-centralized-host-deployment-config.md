# 宿主机部署统一配置中心

非敏感部署默认值以 YAML 为单一来源（仓库 defaults + 剖面 + 现场覆盖），由 Python（PyYAML + JSON Schema）解析与校验；Shell 只通过 `deploy/configure_host.py` 取值，不得自行解析 YAML。每次 `write-env`：**非秘密键始终以 YAML 为准同步进 `assembly.env`**；`ASSEMBLY_WEB_SECRET` 保留现有值；`DATABASE_URL` / `REDIS_URL` 保留凭据，但其连接参数必须与 YAML 一致（不一致则报错，或显式 `--sync-connection-urls` 在保留密码前提下按 YAML 重建 URL）。升级不覆盖现场 YAML 与秘密。systemd unit 由模板按合并后的配置渲染。防火墙仍由运维手配（ADR-0003）。`workers.qc.concurrency` 与 `workers.assembly.concurrency` **必须为 1**（`>1` 校验失败）；配置中不包含应用未使用的 backup/log/timezone 字段。拒绝「在多个 Shell/unit 中分别维护同一默认值」和「为未使用能力预留配置字段」。
