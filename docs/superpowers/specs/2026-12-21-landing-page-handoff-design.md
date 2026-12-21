# Landing page from the design handoff: design and plan

Date: 2026-12-21. Status: approved. Replaces the page design in `2026-12-17-landing-page-design.md`; its intent, URL and GitHub Actions deploy still hold.

## Intent

Use the designer's finished page ("Margin notes") as the landing page. The handoff decides the look, motion and copy; our tests and workflow adapt to it.

## Approaches

1. **Replace `site/` with the handoff's `site/` (chosen).** Exact styling, already built.
2. Restyle the current page to match. Rebuilds finished work and drifts from the design.

## What changes

- `site/` becomes the handoff's files: `index.html`, `styles.css`, `tokens.css`, `main.js`, `fonts/`, `assets/`, `.nojekyll`.
- Web fonts are now allowed on the landing page only, self-hosted (about 264 KB). No third-party requests. Lesson pages keep their rules: no JavaScript, no web fonts.
- No link to, or embed of, the full example lesson (owner's decision). The workflow stops publishing it.
- Edits to the handoff's files:
  - "Never leaves your computer" becomes "Saved in your project", because Claude still processes the session.
  - The blocked-clipboard hint says "Press Ctrl+C" outside Apple devices.
  - Without JavaScript, the quiz section and the links to it are hidden, since its buttons can't work.
  - The leftover `claude:search` meta tag is removed.
  - Quiz questions match `examples/entry.example.json` word for word.

## Not changing

- The deploy stays on GitHub Actions. The handoff README suggests serving `/docs`, which would publish our specs.
- Plugin, schema and lesson pages.
- The handoff folder stays local (git-ignored), so its images don't ship with the plugin.

## Plan

1. Update `tests/test_site.py`, the workflow, `.gitignore` and `CLAUDE.md`.
2. Copy the handoff's `site/` over ours and make the edits above.
3. Run all tests and `claude plugin validate --strict .`.
4. Check in a browser: 1440 and 390 wide, light and dark, copy buttons, the quiz by keyboard, reduced motion, no JavaScript.
5. Commit on `feature/landing-page`. The owner merges and pushes.
