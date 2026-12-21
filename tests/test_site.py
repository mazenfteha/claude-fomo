import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
PAGES_URL = "https://mazenfteha.github.io/claude-fomo/"

COMMANDS = ("claude plugin marketplace add mazenfteha/claude-fomo",
            "claude plugin install claude-fomo@claude-fomo")


def read(path):
    return path.read_text(encoding="utf-8")


class SiteTests(unittest.TestCase):
    def setUp(self):
        self.page = read(SITE / "index.html")
        self.script = read(SITE / "main.js")
        self.styles = {name: read(SITE / name)
                       for name in ("styles.css", "tokens.css", "fonts/fonts.css")}
        self.readme = read(ROOT / "README.md")

    def test_install_commands_match_readme(self):
        for cmd in COMMANDS:
            self.assertIn(cmd, self.readme)
            self.assertIn("<code>%s</code>" % cmd, self.page)

    def test_copy_buttons_copy_the_visible_command(self):
        rows = re.findall(r'<code>([^<]+)</code><button class="copy"[^>]*data-copy="([^"]+)"', self.page)
        self.assertEqual([shown for shown, _ in rows], list(COMMANDS) * 2)
        for shown, copied in rows:
            self.assertEqual(shown, copied)

    def test_local_files_exist_and_are_relative(self):
        refs = [(SITE, ref) for ref in re.findall(r'(?:href|src)="([^"]+)"', self.page)]
        for name, css in self.styles.items():
            refs += [((SITE / name).parent, ref) for ref in re.findall(r'url\(["\']?([^"\')]+)', css)]
        for base, ref in refs:
            if ref.startswith(("https://", "#")):
                continue
            self.assertFalse(ref.startswith("/"), ref)
            self.assertTrue((base / ref).is_file(), ref)

    def test_anchor_links_have_targets(self):
        for anchor in re.findall(r'href="#([^"]+)"', self.page):
            self.assertIn('id="%s"' % anchor, self.page)

    def test_no_external_resources(self):
        self.assertNotRegex(self.page, r'src="(?:https?:)?//')
        self.assertNotRegex(self.page, r'<link[^>]+href="(?:https?:)?//')
        for css in self.styles.values():
            self.assertNotIn("@import", css)
            self.assertNotRegex(css, r"url\(\s*['\"]?(?:https?:)?//")
        self.assertNotRegex(self.script, r"https?://|\bfetch\(|XMLHttpRequest|sendBeacon")

    def test_social_preview_uses_the_site_url(self):
        self.assertIn('property="og:url" content="%s"' % PAGES_URL, self.page)
        self.assertIn('property="og:image" content="%sassets/og.png"' % PAGES_URL, self.page)
        self.assertTrue((SITE / "assets" / "og.png").is_file())

    def test_uses_lesson_colors(self):
        tokens = self.styles["tokens.css"]
        for value in ("#fbfaf7", "#2f5bd3", "#141416", "#8aa8ff"):
            self.assertIn(value, tokens)
        self.assertIn("prefers-color-scheme: dark", tokens)

    def test_quiz_matches_example_lesson(self):
        entry = json.loads(read(ROOT / "examples" / "entry.example.json"))
        shown = re.findall(r"type: '([^']+)', q: '([^']+)'", self.script)
        self.assertEqual([(kind.lower(), q) for kind, q in shown],
                         [(item["type"], item["question"]) for item in entry["quiz"]])
        self.assertIn(entry["quiz"][0]["question"], self.page)

    def test_plugin_homepage_is_the_site(self):
        manifest = json.loads(read(ROOT / ".claude-plugin" / "plugin.json"))
        self.assertEqual(manifest["homepage"], PAGES_URL)
        self.assertEqual(manifest["repository"], "https://github.com/mazenfteha/claude-fomo")

    def test_readme_links_the_site(self):
        self.assertIn(PAGES_URL, self.readme)

    def test_workflow_ships_the_site(self):
        wf = read(ROOT / ".github" / "workflows" / "pages.yml")
        for needle in ("site/**", "workflow_dispatch", "path: site",
                       "actions/upload-pages-artifact", "actions/deploy-pages",
                       "pages: write", "id-token: write"):
            self.assertIn(needle, wf)

    def test_names_all_commands(self):
        for name in ("/claude-fomo:log", "/claude-fomo:interview", "/claude-fomo:derive",
                     ".claude-fomo/index.html"):
            self.assertIn(name, self.page)


if __name__ == "__main__":
    unittest.main()
