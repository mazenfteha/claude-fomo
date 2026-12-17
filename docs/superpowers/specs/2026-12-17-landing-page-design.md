# Landing page on GitHub Pages: design

Date: 2026-12-17. Status: approved.

## Intent

A public page at `https://mazenfteha.github.io/claude-fomo/` that I share with developers so they install the plugin. The visitor already trusts me (I sent the link), so the page only has to show what they get and hand them the install commands. Inspired by the spirit of [comprende's page](https://abdulrahmanmasoud.github.io/comprende/), not its content.

## Goals

- Visitor understands the product in seconds and copies the two install commands.
- Visitor sees a real lesson, not a mockup.
- Zero upkeep: the demo is always the current example lesson.

## Non-goals

- No game, statistics, team setup checklist, Arabic version or analytics.
- No change to the plugin itself (skills, `store.py`, schema).

## Anti-goals

- A long marketing page that buries the install commands.
- A demo copy that drifts from the real rendered lesson.
- Publishing the design specs in `docs/` as web pages.

## Approaches

1. **`site/` folder plus a GitHub Actions deploy workflow (chosen).** The workflow publishes `site/` and copies `examples/entry.example.html` in at deploy time, so the demo is always current. Cost: one workflow file and a one-time Pages setting.
2. `gh-pages` branch holding only the page. No workflow, but a second branch to sync by hand, and the demo copy drifts.
3. Move the specs out of `docs/` and serve `docs/` from `main`. Simplest Pages setting, but moves the plans, touches CLAUDE.md, and fights the superpowers default spec location.

## Design

**Page:** `site/index.html`, one file, inline CSS, no web fonts or CDN, light and dark via `prefers-color-scheme`. Colors follow the lesson style so the page and the embedded demo match. Sections, in order:

1. Header: name and a GitHub link.
2. Hero: "Keep learning from the code your AI agent writes.", one line on what it does, the two install commands in copyable blocks, "Then start a new session."
3. See a real lesson: `example.html` embedded in an iframe, plus an "Open full page" link.
4. How it works: 1 work as usual, 2 `/claude-fomo:log`, 3 double-click `.claude-fomo/index.html`; then `/claude-fomo:log`, `/claude-fomo:interview`, `/claude-fomo:derive`, one line each.
5. Trust line: stays in your project, git-ignored, secrets checked, nothing to set up.
6. Footer: MIT, GitHub, credits (claude-log-skill, rederive, comprende).

**JavaScript:** only for the copy buttons; commands stay selectable without it.

**Deploy:** `.github/workflows/pages.yml`, on push to `main` touching `site/**`, `examples/**` or the workflow itself, plus manual dispatch. It assembles `site/` plus `examples/entry.example.html` as `example.html`, then uses the official `configure-pages`, `upload-pages-artifact` and `deploy-pages` actions.

**Links:** `homepage` in `.claude-plugin/plugin.json` points to the Pages URL (`repository` stays the GitHub URL). The README links to the page near the top.

**One-time manual step (owner):** Settings, Pages, Source: "GitHub Actions".

## Constraints and side effects

- Installed plugin copies include `site/` and `.github/` (a few KB, never loaded).
- `claude plugin validate --strict .` must still pass.

## Left to the builder

Exact copy wording, spacing and layout details, and the copy-button feedback, within the sections above.
