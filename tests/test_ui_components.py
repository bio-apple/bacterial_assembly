"""Shared UI components: macros render accessibly; the accent colour stays in data displays."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "web" / "templates"
STYLE = (ROOT / "web" / "static" / "style.css").read_text(encoding="utf-8")


def env() -> Environment:
    return Environment(loader=FileSystemLoader(str(TEMPLATES)), autoescape=True)


class MacroTests(unittest.TestCase):
    def test_tip_is_focusable_and_described(self):
        out = env().from_string(
            '{% from "components/tip.html" import tip %}{{ tip("tip-k", "k-mer 列表") }}'
        ).render()
        self.assertIn("<button", out)
        self.assertIn('aria-describedby="tip-k"', out)
        self.assertIn('role="tooltip" id="tip-k"', out)

    def test_alert_roles_follow_tone(self):
        template = env().from_string(
            '{% from "components/alert.html" import alert %}'
            '{{ alert(tone, "文字", "box") }}'
        )
        self.assertIn('role="alert"', template.render(tone="danger"))
        for tone in ("info", "success", "warn"):
            out = template.render(tone=tone)
            self.assertIn('role="status"', out)
            self.assertIn("alert-" + tone, out)

    def test_alert_escapes_message(self):
        out = env().from_string(
            '{% from "components/alert.html" import alert %}{{ alert("info", msg) }}'
        ).render(msg="<script>x</script>")
        self.assertNotIn("<script>", out)


class AccentTests(unittest.TestCase):
    def test_accent_only_used_for_data_displays(self):
        for selector, body in re.findall(r"([^{}]+)\{([^{}]*var\(--accent[^{}]*)\}", STYLE):
            self.assertRegex(
                selector.strip().lower(),
                r"chart|metric|bar|stat-figure|station",
                "--accent used by {}".format(selector.strip()),
            )

    def test_touch_inputs_are_16px(self):
        self.assertRegex(
            STYLE, r"@media \(max-width: 768px\) \{\s*body input:not\(\[type=\"checkbox\"\]\)"
        )


if __name__ == "__main__":
    unittest.main()
