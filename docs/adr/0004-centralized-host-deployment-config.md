# 宿主机部署统一配置中心

非敏感部署默认值以 YAML 为单一来源（仓库 defaults + 剖面 + 现场覆盖），由 Python（PyYAML + JSON Schema）解析与校验；Shell 只通过 `deploy/configure_host.py` 取值，不得自行解析 YAML。`assembly.env` 仅承载运行时环境与秘密，并由配置中心生成或补全非秘密项；升级不得覆盖现场 YAML/ENV/秘密。systemd unit 由模板按合并后的配置渲染。防火墙仍由运维手配（ADR-0003）。`workers.qc.concurrency` 与 `workers.assembly.concurrency` **必须为 1**（`>1` 校验失败）；配置中不包含应用未使用的 backup/log/timezone 字段。拒绝「在多个 Shell/unit 中分别维护同一默认值」和「为未使用能力预留配置字段」。
