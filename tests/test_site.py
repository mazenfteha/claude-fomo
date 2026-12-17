import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGES_URL = "https://mazenfteha.github.io/claude-fomo/"

COMMANDS = ("claude plugin marketplace add mazenfteha/claude-fomo",
            "claude plugin install claude-fomo@claude-fomo")


class SiteTests(unittest.TestCase):
    def setUp(self):
        self.page = (ROOT / "site" / "index.html").read_text(encoding="utf-8")
        self.readme = (ROOT / "README.md").read_text(encoding="utf-8")

    def test_install_commands_match_readme(self):
        for cmd in COMMANDS:
            self.assertIn(cmd, self.readme)
            self.assertIn(cmd, self.page)

    def test_commands_are_plain_text(self):
        for cmd in COMMANDS:
            self.assertRegex(self.page, r"<code[^>]*>\s*" + re.escape(cmd) + r"\s*</code>")
        self.assertIn("user-select: all", self.page)

    def test_links_are_relative(self):
        self.assertNotRegex(self.page, r'(?:href|src)="/')
        self.assertIn('src="example.html"', self.page)
        self.assertIn('href="example.html"', self.page)

    def test_no_external_resources(self):
        self.assertNotRegex(self.page, r"<script[^>]+src=")
        self.assertNotRegex(self.page, r"<link[^>]+href=\"https?:")
        self.assertNotIn("@import", self.page)
        self.assertNotRegex(self.page, r"url\(\s*['\"]?https?:")

    def test_code_blocks_scroll(self):
        self.assertIn("overflow-x: auto", self.page)

    def test_uses_lesson_colors(self):
        for value in ("#fbfaf7", "#2f5bd3", "#141416", "#8aa8ff"):
            self.assertIn(value, self.page)
        self.assertIn("prefers-color-scheme: dark", self.page)

    def test_plugin_homepage_is_the_site(self):
        manifest = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["homepage"], PAGES_URL)
        self.assertEqual(manifest["repository"], "https://github.com/mazenfteha/claude-fomo")

    def test_readme_links_the_site(self):
        self.assertIn(PAGES_URL, self.readme)

    def test_workflow_ships_page_and_example(self):
        wf = (ROOT / ".github" / "workflows" / "pages.yml").read_text(encoding="utf-8")
        for needle in ("site/**", "examples/**", "workflow_dispatch",
                       "examples/entry.example.html", "example.html",
                       "actions/upload-pages-artifact", "actions/deploy-pages",
                       "pages: write", "id-token: write"):
            self.assertIn(needle, wf)

    def test_names_all_commands(self):
        for name in ("/claude-fomo:log", "/claude-fomo:interview", "/claude-fomo:derive",
                     ".claude-fomo/index.html"):
            self.assertIn(name, self.page)


if __name__ == "__main__":
    unittest.main()
