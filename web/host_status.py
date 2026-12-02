"""硬件信息投影：本机占用与部署目录。"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from web.host_monitor import format_bytes, snapshot


def host_view(data_root: Path) -> dict:
    view = {}
    for name, metric in snapshot(data_root).items():
        if not metric.get("ok"):
            view[name] = {"ok": False}
            continue
        item = {"ok": True, "percent": metric["percent"]}
        if "cores" in metric:
            item["cores"] = metric["cores"]
        if "used_bytes" in metric:
            item["used"] = format_bytes(metric["used_bytes"])
            item["total"] = format_bytes(metric["total_bytes"])
        if "path" in metric:
            item["path"] = metric["path"]
        view[name] = item
    return view


def deploy_directories(config: Mapping) -> list[dict]:
    """Labeled runtime directories under the assembly data root."""
    entries = (
        ("data-root", "数据根", "上传与任务文件的根目录", "DATA_ROOT"),
        ("jobs", "任务目录", "每次分析任务的工作区与结果", "JOBS_ROOT"),
        ("uploads-incoming", "上传·接收中", "分片尚未拼完的上传", "UPLOAD_INCOMING"),
        ("uploads-chunks", "上传·分片", "分片暂存", "UPLOAD_CHUNKS"),
        ("uploads-validated", "上传·可分析", "记录校验通过后的测序文件", "UPLOAD_VALIDATED"),
        ("temp", "临时目录", "校验与工具运行的临时文件", "TEMP_ROOT"),
        ("reports", "报告目录", "写出的分析报告", "REPORTS_ROOT"),
        ("archive", "归档目录", "打包后的任务归档", "ARCHIVE_ROOT"),
        ("database", "库文件目录", "本地库文件（若使用）", "DATABASE_DIR"),
    )
    rows = []
    for item_id, label, note, key in entries:
        path = config.get(key)
        if path is None:
            continue
        rows.append(
            {
                "id": item_id,
                "label": label,
                "note": note,
                "path": str(path),
            }
        )
    return rows
