# Landing Page Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A one-page site at `https://mazenfteha.github.io/claude-fomo/` that shows the plugin and hands developers the install commands, deployed by GitHub Actions.

**Architecture:** `site/index.html` is a single self-contained page. `.github/workflows/pages.yml` copies `site/` plus `examples/entry.example.html` (as `example.html`) into one artifact and deploys it with GitHub's official Pages actions. A stdlib `unittest` file guards the page against drift and external loads.

**Tech Stack:** HTML, inline CSS, a few lines of vanilla JS; GitHub Actions; Python 3.9+ `unittest` (standard library only).

**Spec:** `docs/superpowers/specs/2026-12-17-landing-page-design.md`

## Global Constraints

- Work on branch `feature/landing-page`, created from `main`.
- No web fonts, no CDN, no external scripts or stylesheets. The only external URLs are plain `<a href>` links (GitHub repo, credit repos).
- JavaScript only for copy buttons; every command is readable and selectable as plain text without JS.
- Colors and font copied from `STYLE_CSS` in `scripts/store.py:826-843` (same `--bg`, `--card`, `--text`, `--muted`, `--line`, `--accent`, `--code-bg` values, light and dark), so the page matches the embedded lesson.
- All in-site links relative (`example.html`, never `/example.html`): the site is served under `/claude-fomo/`.
- Install commands exactly as in `README.md`: `claude plugin marketplace add mazenfteha/claude-fomo` and `claude plugin install claude-fomo@claude-fomo`.
- Command names: `/claude-fomo:log`, `/claude-fomo:interview`, `/claude-fomo:derive`. Store folder: `.claude-fomo/`.
- English only. No analytics, game, stats or team checklist.
- Tests: `py -3 -m unittest discover -s tests` (Windows); `claude plugin validate --strict .` must pass.
- Never run a shell command without the user's OK (project memory). The user approved this plan's build commands when approving execution.

## Review Focus

1. Install commands on the page drift from the README: tested in Task 1 (`test_install_commands_match_readme`).
2. Absolute paths break under the `/claude-fomo/` subpath: tested in Task 1 (`test_links_are_relative`).
3. An external font, script or stylesheet sneaks in: tested in Task 1 (`test_no_external_resources`).
4. Copy button fails (no clipboard API, file://, JS off): commands are plain `<code>` text with `user-select: all`; tested in Task 1 (`test_commands_are_plain_text`).
5. Long commands overflow on a phone: `pre` blocks scroll sideways; tested in Task 1 (`test_code_blocks_scroll`).

---

### Task 1: The page

**Files:**
- Create: `site/index.html`
- Create: `tests/test_site.py`

**Interfaces:**
- Produces: `site/index.html` with an `<iframe src="example.html">` and a link `<a href="example.html">`; Task 2's workflow supplies `example.html`.

- [ ] **Step 1: Create the branch**

Run: `git checkout -b feature/landing-page`
Expected: `Switched to a new branch 'feature/landing-page'`

- [ ] **Step 2: Write the failing tests** in `tests/test_site.py` (`unittest`, `ROOT = Path(__file__).resolve().parent.parent`, read `site/index.html` and `README.md` as UTF-8 in `setUp`):

```python
COMMANDS = ("claude plugin marketplace add mazenfteha/claude-fomo",
            "claude plugin install claude-fomo@claude-fomo")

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

def test_names_all_commands(self):
    for name in ("/claude-fomo:log", "/claude-fomo:interview", "/claude-fomo:derive", ".claude-fomo/index.html"):
        self.assertIn(name, self.page)
```

- [ ] **Step 3: Run the tests to see them fail**

Run: `py -3 -m unittest tests.test_site -v`
Expected: errors, `site/index.html` not found.

- [ ] **Step 4: Write `site/index.html`**

`<!DOCTYPE html>`, `lang="en"`, `<meta name="viewport" content="width=device-width, initial-scale=1">`, title `Claude FOMO: keep learning from the code your AI agent writes`, a `<meta name="description">` with the same line. One inline `<style>` (lesson colors and font; `main` a bit wider than the lesson, about `56rem`; `pre { overflow-x: auto; }`; `code.cmd { user-select: all; }`). Sections in the spec's order:

1. Header: "Claude FOMO" and a `GitHub` link to `https://github.com/mazenfteha/claude-fomo`.
2. Hero: `<h1>Keep learning from the code your AI agent writes.</h1>`; one line: after a session, one command writes a short lesson about *your* project, using your real files and business rules, and you read it in your browser. Two `<pre><code class="cmd">` blocks with the commands, each with a `<button type="button" class="copy">Copy</button>`; then "Then start a new session." and a one-line need-to-have: Claude Code, git, Python 3.9+.
3. "See a real lesson": `<iframe src="example.html" title="Example lesson" loading="lazy">` (full width, about `36rem` tall, border `1px solid var(--line)`, rounded), then `<a href="example.html">Open the full lesson</a>`.
4. "How it works": an ordered list (work with Claude Code as usual; type `/claude-fomo:log` in the same chat; double-click `.claude-fomo/index.html`), then the three commands with one line each, taken from the README table.
5. A short trust list: lessons stay in your project in a folder git ignores; checked for secrets before saving; small sessions produce nothing; nothing to set up.
6. Footer: MIT, GitHub link, credits to `swastij/claude-log-skill`, `EricJujianZou/rederive`, `AbdulrahmanMasoud/comprende` (links as in the README).

Script at the end, inline: on a `.copy` click, `navigator.clipboard.writeText` the sibling `code` text, set the label to `Copied` for 1.5 s; if `navigator.clipboard` is missing or the promise rejects, select the code text instead (`getSelection().selectAllChildren`). No other JS.

- [ ] **Step 5: Run the tests to see them pass**

Run: `py -3 -m unittest tests.test_site -v`
Expected: 7 tests, OK.

- [ ] **Step 6: Look at it**

Copy `site/index.html` and `examples/entry.example.html` (as `example.html`) into one scratch folder outside the repo, open `index.html` in the browser, and check: light and dark, a narrow (phone-width) window, the iframe shows the lesson, Copy works. Show the user a screenshot.

- [ ] **Step 7: Commit**

```bash
git add site/index.html tests/test_site.py
git commit -m "Landing page: one static page with install commands and a live example lesson"
```

### Task 2: Deploy workflow and links

**Files:**
- Create: `.github/workflows/pages.yml`
- Modify: `.claude-plugin/plugin.json` (`homepage`)
- Modify: `README.md` (link near the top)
- Modify: `tests/test_site.py` (add tests)
- Modify: `.claude/CLAUDE.md` (repository layout: `site/`, `.github/workflows/pages.yml`)

**Interfaces:**
- Consumes: `site/index.html` from Task 1, which expects `example.html` next to it.

- [ ] **Step 1: Write the failing tests** (add to `tests/test_site.py`):

```python
PAGES_URL = "https://mazenfteha.github.io/claude-fomo/"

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
```

- [ ] **Step 2: Run them to see them fail**

Run: `py -3 -m unittest tests.test_site -v`
Expected: 3 failures (homepage, README link, missing workflow).

- [ ] **Step 3: Write `.github/workflows/pages.yml`**

Name `Deploy site`. Triggers: `push` to `main` with `paths: ["site/**", "examples/**", ".github/workflows/pages.yml"]`, and `workflow_dispatch`. `permissions: contents: read, pages: write, id-token: write`. `concurrency: group: pages, cancel-in-progress: false`. One job `deploy` on `ubuntu-latest`, `environment: name: github-pages, url: ${{ steps.deployment.outputs.page_url }}`. Steps: `actions/checkout`; a run step `mkdir -p _site && cp -r site/. _site/ && cp examples/entry.example.html _site/example.html`; `actions/configure-pages`; `actions/upload-pages-artifact` with `path: _site`; `actions/deploy-pages` with `id: deployment`. Use each action's current major version from its README (at the time of writing: checkout v4, configure-pages v5, upload-pages-artifact v3, deploy-pages v4).

- [ ] **Step 4: Update the links**

`plugin.json`: `"homepage": "https://mazenfteha.github.io/claude-fomo/"`, `repository` unchanged. `README.md`: after the bold tagline on line 3, add a line `**Website:** https://mazenfteha.github.io/claude-fomo/`. `.claude/CLAUDE.md` repository layout: add `site/index.html  # landing page, deployed by .github/workflows/pages.yml` and the workflow file.

- [ ] **Step 5: Run everything**

Run: `py -3 -m unittest discover -s tests` then `claude plugin validate --strict .`
Expected: all tests OK (87 + 10), `Validation passed`.

- [ ] **Step 6: Commit**

```bash
git add .github/workflows/pages.yml .claude-plugin/plugin.json README.md .claude/CLAUDE.md tests/test_site.py
git commit -m "Deploy the landing page to GitHub Pages; link it from the manifest and README"
```

### Task 3: Ship (with the user)

- [ ] **Step 1:** User sets Settings, Pages, Source: "GitHub Actions" in the `mazenfteha/claude-fomo` repo.
- [ ] **Step 2:** With the user's OK, merge `feature/landing-page` into `main` (`git checkout main && git merge --ff-only feature/landing-page`) and `git push origin main`.
- [ ] **Step 3:** Check the run: `gh run list --workflow pages.yml --limit 1` shows `completed success` (or the user checks the Actions tab).
- [ ] **Step 4:** Open `https://mazenfteha.github.io/claude-fomo/` and `.../example.html` in the browser; both load and the iframe shows the lesson.
