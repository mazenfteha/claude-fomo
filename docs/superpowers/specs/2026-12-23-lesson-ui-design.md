# Lesson pages: match the landing page

Status: waiting for approval. Target release: 0.4.0.

## Why

People praise the landing page and say the lesson UI needs improvement. The two share colours and nothing else: lessons use system fonts, every section sits in the same plain box, and the index is a bare list of links. Someone who installs because of the landing page should open their first lesson and recognise the same product.

## Goals

- Lesson pages and `index.html` look like the landing page: same fonts, colours, highlighter, hard-shadow cards and handwriting.
- A lesson is easy to skim and easy to come back to.
- No extra tokens for the user. `store.py` does all the rendering.

## Non-goals

- No change to the schema, the skills, the commands or their output.
- No JavaScript, no network requests, no theme choice.
- No multiple-choice quiz. It would need wrong answers stored in every lesson.

It fails if a lesson looks good but is slower to read, breaks for right-to-left languages, or needs any setup.

## Approaches

| Option | Good | Trade-off |
|---|---|---|
| A. Paper sheet | Cosy, like the landing page's hero | Long lessons become one tall column |
| B. Landing layout | Closest match, easy to skim | Longer scroll |
| C. Study guide | Best navigation | Least like the landing page |

**Picked: a mix.** B is the base, with C's contents list as a row of jump links and A's handwriting in three places. A's paper sheet is left out because it needs a narrow single column.

## Lesson page

1. **Top bar:** the `claude-fomo` wordmark and a link to all lessons.
2. **Header:** lesson id and project, large serif title, then risk, stack, layers, branch, repo, logged date and re-read date. High risk is red.
3. **Jump links:** one per section that exists in this lesson.
4. **Sections:** title on the left (it stays in view while scrolling), content on the right, thin rules between them.

| Section | Treatment |
|---|---|
| How it works, What surprised me | Larger serif text |
| Read it in this order | Numbered path, blue serif numbers |
| What could bite again | Dark band, first sentence highlighted, handwritten "the trap you'd hit again" |
| Decisions | "Chose" beside "Instead of", then why, impact and files |
| What I asked | My request as a chat bubble, the better question highlighted under a handwritten "I should have asked", rating as five bars plus the feedback |
| Code | Before and after, marked red and green |
| Interview | Question, who asked, verdict, my answer, feedback, model answer |
| Derived | Decision, result, better idea |
| Quiz | Hard-shadow cards, handwritten "no peeking", click to reveal |

The quiz comes last, so the page ends with the self-check.

## Home page

The project name as the title, then two columns:

- **Left:** lessons, newest first, with title, risk, decision and quiz counts, logged date and re-read date.
- **Right:** "To practice" (decisions derived, with a progress bar, and interview questions to retry) and "Tech debt". An empty section is left out. With neither, the lessons use the full width.

## Fonts

This changes the current rule of no web fonts in lessons; the user approved it.

- `store.py` copies the four font files and their licence files from the plugin's `site/fonts/` into `.claude-fomo/fonts/`, about 264 KB per project. Git already ignores the folder.
- It copies only what is missing.
- If the source fonts can't be read or copied, the save still succeeds and the pages use system fonts.

## Constraints

- Every value is escaped, and lesson text keeps `dir="auto"`.
- Right-to-left lessons must read correctly: direction-aware spacing and borders, and no letter-spacing on lesson text, because it breaks joined Arabic letters. The fonts cover Latin only, so other scripts use system fonts.
- Light and dark themes follow the system. Pages work at 390 px wide, by keyboard, and with reduced motion.
- Colour is never the only signal: verdicts, risk and ratings also have text.

## My calls

- The styles move from a string inside `store.py` to `scripts/lesson.css`, so they can be edited as CSS. `store.py` still writes them to `.claude-fomo/style.css`.
- The highlighter marks the first sentence, found by its closing punctuation (including Arabic and Chinese marks). If none is found, the whole text is marked.
- Handwritten labels and section titles stay in English, as they are today.
- `examples/entry.example.html` is regenerated and points to `site/fonts/`, so it also shows the new look.

## Release

Bump `plugin.json` and `PLUGIN_VERSION` to 0.4.0. The existing version check then re-renders every old lesson on the next save. Update `CLAUDE.md`: the font rule, the storage list, the repository layout and the current version.

## Checks

- Unit tests: fonts copied, a missing font source doesn't block a save, jump links match the sections shown, first-sentence highlighting, escaping, no `<script>`, no external URLs in the CSS, old lessons re-rendered.
- In a browser: the example lesson, a minimal lesson, an Arabic lesson and the home page, each at 1440 and 390 px, light and dark.
