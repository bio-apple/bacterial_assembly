"""Guards that keep the stylesheet, fonts and pages in line with DESIGN.md."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STYLE = ROOT / "web" / "static" / "style.css"
DESIGN = ROOT / "DESIGN.md"

# Hex literals allowed outside :root. A ratchet: it may only go down.
HEX_LITERAL_BASELINE = 197


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def root_block(css: str) -> str:
    start = css.index(":root {")
    return css[start : css.index("}", start)]


def design_frontmatter(section: str) -> dict[str, str]:
    """Flat ``key: "value"`` pairs of one top-level block of DESIGN.md's frontmatter."""
    text = read(DESIGN).split("---")[1]
    block = re.search(r"^{}:\n((?:  .*\n)+)".format(re.escape(section)), text, re.M)
    assert block, "DESIGN.md frontmatter has no {} block".format(section)
    pairs = re.findall(r'^  ([\w-]+): "([^"]*)"', block.group(1), re.M)
    return dict(pairs)


def page_sources() -> list[Path]:
    return sorted(ROOT.glob("*.html")) + sorted((ROOT / "web" / "templates").rglob("*.html"))


class ColorTokenTests(unittest.TestCase):
    def test_root_colors_match_design_md(self):
        root = root_block(read(STYLE))
        for name, value in design_frontmatter("colors").items():
            match = re.search(r"--{}:\s*(#[0-9A-Fa-f]{{6}})\s*;".format(re.escape(name)), root)
            self.assertIsNotNone(match, "--{} missing from :root".format(name))
            self.assertEqual(match.group(1).upper(), value.upper(), "--{} drifted".format(name))

    def test_hex_literals_outside_root_only_go_down(self):
        css = read(STYLE)
        root = root_block(css)
        rest = re.sub(r"/\*.*?\*/", "", css.replace(root, ""), flags=re.S)
        count = len(re.findall(r"#[0-9A-Fa-f]{3,8}\b", rest))
        self.assertLessEqual(
            count,
            HEX_LITERAL_BASELINE,
            "{} hex literals outside :root; use tokens or lower the baseline".format(count),
        )


class FontTests(unittest.TestCase):
    def test_no_foreign_fonts_or_external_font_hosts(self):
        for path in page_sources() + [STYLE, ROOT / "assets" / "style.css"]:
            text = read(path)
            for banned in ("fonts.googleapis.com", "fonts.gstatic.com", "Sora", "Inter,", '"Inter"'):
                self.assertNotIn(banned, text, "{} mentions {}".format(path.name, banned))

    def test_font_stacks_start_with_design_families(self):
        css = read(STYLE)
        typography = read(DESIGN)
        sans = re.search(r"--sans:\s*([^;]+);", css).group(1)
        mono = re.search(r"--mono:\s*([^;]+);", css).group(1)
        self.assertTrue(sans.startswith('"Source Sans 3", "Noto Sans SC"'))
        self.assertTrue(mono.startswith('"IBM Plex Mono"'))
        self.assertIn("Source Sans 3, Noto Sans SC", typography)
        self.assertIn("IBM Plex Mono", typography)

    def test_font_face_files_exist_and_are_mirrored_for_pages(self):
        css = read(STYLE)
        files = re.findall(r'url\("(fonts/[^"]+)"\)', css)
        self.assertGreaterEqual(len(files), 4)
        for relative in files:
            source = ROOT / "web" / "static" / relative
            mirror = ROOT / "assets" / relative
            self.assertTrue(source.is_file(), "{} missing".format(source))
            self.assertTrue(mirror.is_file(), "{} missing; run scripts/sync_pages_style.sh".format(mirror))
            self.assertEqual(source.read_bytes(), mirror.read_bytes(), relative)
        for name in ("OFL.txt", "SOURCE.txt"):
            self.assertTrue((ROOT / "web" / "static" / "fonts" / name).is_file())

    def test_font_mirror_has_no_extra_files(self):
        source = {p.name for p in (ROOT / "web" / "static" / "fonts").iterdir()}
        mirror = {p.name for p in (ROOT / "assets" / "fonts").iterdir()}
        self.assertEqual(source, mirror)


if __name__ == "__main__":
    unittest.main()
