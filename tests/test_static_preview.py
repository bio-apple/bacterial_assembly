import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def read_page(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


class StaticPreviewParityTests(unittest.TestCase):
    def test_assembly_preview_matches_live_submission_flow(self):
        preview = read_page("dashboard.html")
        live = (ROOT / "web" / "templates" / "dashboard.html").read_text(
            encoding="utf-8"
        )

        for text in ("上传 FASTQ", "样本信息", "组装配置", "审查提交"):
            self.assertIn(text, preview)
            self.assertIn(text, live)
        for text in ("样本编号", "测序平台", "fastp", "QUAST", "本批默认", "行覆盖"):
            self.assertIn(text, preview)
            self.assertIn(text, live)
        self.assertIn("默认与覆盖", preview)
        self.assertIn("默认与覆盖", live)
        self.assertIn("全局队列", preview)
        self.assertIn("全局队列", live)
        self.assertIn("按选择顺序逐个运行", preview)
        self.assertIn("按选择顺序逐个运行", live)
        self.assertIn("静态预览不会实际上传、校验或入队", preview)
        self.assertIn("留空则继承本批默认", preview)

    def test_job_preview_contains_live_monitor_sections(self):
        preview = read_page("job.html")
        live = (ROOT / "web" / "templates" / "job.html").read_text(
            encoding="utf-8"
        )

        for text in ("分析结果", "任务详情", "任务状态", "当前阶段", "步骤进度", "阶段进度",
                     "队列位次", "组装流水线", "分析步骤", "分析参数", "运行日志"):
            self.assertIn(text, preview)
            self.assertIn(text, live)
        self.assertIn("report.html", preview)
        self.assertIn("静态预览不连接任务", preview)

    def test_report_and_device_previews_cover_current_page_sections(self):
        report = read_page("report.html")
        live_report = (ROOT / "web" / "templates" / "report_body.html").read_text(
            encoding="utf-8"
        )
        for title in ("组装摘要", "组装方法比较", "下载结果", "样本与测序数据",
                      "分析参数", "软件版本", "质量控制", "异常提示"):
            self.assertIn(title, report)
            self.assertIn(title, live_report)

        device = read_page("device.html")
        live_device = (ROOT / "web" / "templates" / "device.html").read_text(
            encoding="utf-8"
        )
        self.assertIn("目录结构", device)
        self.assertIn("目录结构", live_device)
        for label in ("任务目录", "上传·接收中", "上传·分片",
                      "上传·可分析", "临时目录", "报告目录", "归档目录"):
            self.assertIn(label, device)
        for label in ("重启应用服务", "重启服务", "恢复出厂设置"):
            self.assertIn(label, device)
            self.assertIn(label, live_device)
        self.assertIn('class="button button-primary" disabled>重启服务', device)
        self.assertIn('class="button button-danger" disabled>恢复出厂设置', device)
        self.assertNotIn("/admin/services/restart", device)
        self.assertNotIn("factory_reset", device)

    def test_static_pages_match_admin_only_overview_and_history_sections(self):
        overview = read_page("overview.html")
        live_overview = (ROOT / "web" / "templates" / "overview.html").read_text(
            encoding="utf-8"
        )
        self.assertIn("本机运行任务", overview)
        self.assertIn("本机运行任务", live_overview)
        self.assertIn("全局任务排队", overview)
        self.assertIn("全局任务排队", live_overview)
        for title in ("调度运维", "取消中任务", "最近恢复事件"):
            self.assertIn(title, overview)
            self.assertIn(title, live_overview)
        for title in ("流水线现状", "天提交", "任务状态分布", "本机资源"):
            self.assertIn(title, overview)
            self.assertIn(title, live_overview)
        self.assertIn("虚构示例行", overview)
        self.assertIn("user-tag\">admin", overview)

        history = read_page("history.html")
        live_history = (ROOT / "web" / "templates" / "history.html").read_text(
            encoding="utf-8"
        )
        self.assertIn("所属用户<select name=\"owner\" disabled>", history)
        self.assertIn("{% if show_owner_filter %}", live_history)
        self.assertIn("管理员", history)
        self.assertIn("导出 CSV", history)
        self.assertIn("job_history_export", live_history)
        self.assertIn('name="q"', live_history)

        accounts = read_page("accounts.html")
        self.assertIn("user-tag\">admin", accounts)
        self.assertIn('type="button" disabled>开通账号', accounts)
        self.assertIn('data-label="账号"><strong>admin</strong>', accounts)
        live_accounts = (ROOT / "web" / "templates" / "admin_accounts.html").read_text(
            encoding="utf-8"
        )
        for html in (accounts, live_accounts):
            self.assertIn('name="role"', html)
            self.assertIn("普通用户", html)
            self.assertIn("<span>角色</span>", html)
        self.assertIn("管理员", accounts)
        for page in (
            "overview.html", "modules.html", "history.html", "accounts.html",
            "device.html", "dashboard.html", "job.html", "report.html", "password.html",
        ):
            self.assertIn('class="user-tag">admin</span>', read_page(page))

    def test_history_and_login_preview_keep_current_labels(self):
        history = read_page("history.html")
        for label in ("搜索", "组装方法", "分析模块", "所属用户", "任务状态", "起始时间",
                      "结束时间", "运行时间", "操作", "导出 CSV"):
            self.assertIn(label, history)

        login = read_page("login.html")
        self.assertIn('class="password-toggle"', login)
        self.assertIn("静态预览不会发起认证请求", login)


if __name__ == "__main__":
    unittest.main()


class StaticPreviewDriftTests(unittest.TestCase):
    """Cheap guards so the static preview cannot silently drift from the live app."""

    # Preview-only ids that intentionally have no live counterpart.
    PREVIEW_ONLY_IDS = {
        "job": {"comparison-title", "detail-preview", "pipeline-title", "qc-title", "result-preview"},
    }

    def test_shared_stylesheet_copies_are_identical(self):
        self.assertEqual(
            (ROOT / "assets" / "style.css").read_text(encoding="utf-8"),
            (ROOT / "web" / "static" / "style.css").read_text(encoding="utf-8"),
        )

    def test_preview_element_ids_exist_in_live_templates(self):
        import re

        templates = ROOT / "web" / "templates"

        def ids(path: Path) -> set[str]:
            return set(re.findall(r'\bid="([^"{}]+)"', path.read_text(encoding="utf-8")))

        shell_ids = ids(templates / "_topbar.html")
        for page in ("dashboard", "job", "history", "overview", "modules", "device", "login", "report"):
            preview_ids = ids(ROOT / "{}.html".format(page))
            live_ids = ids(templates / "{}.html".format(page)) | shell_ids
            missing = preview_ids - live_ids - self.PREVIEW_ONLY_IDS.get(page, set())
            self.assertEqual(missing, set(), "{}.html has ids missing from the live page".format(page))
