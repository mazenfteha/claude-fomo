# Claude FOMO

**Keep learning from the code your AI agent writes.**

**Website:** [mazenfteha.github.io/claude-fomo](https://mazenfteha.github.io/claude-fomo/)

Claude FOMO is a Claude Code plugin. After a coding session, you type one command and Claude writes a short lesson about *that* session, using your real files, functions and business rules. You open it in your browser and read it.

Coding agents let you ship fast, but the understanding stays in the chat. A few weeks later it's hard to explain your own project. Claude FOMO keeps that knowledge in your project, one lesson per task.

## Install

You need [Claude Code](https://code.claude.com), git, and Python 3.9 or later (nothing to `pip install`).

```bash
claude plugin marketplace add mazenfteha/claude-fomo
claude plugin install claude-fomo@claude-fomo
```

Then start a new Claude Code session.

## Update

When a new version is out, run:

```bash
claude plugin marketplace update claude-fomo
claude plugin update claude-fomo@claude-fomo
```

Then start a new Claude Code session. Your lessons are kept. If the new version changes how lessons look, a project's old lessons switch over the next time you save one there.

## Use it

1. Work with Claude Code as usual.
2. When you're done, type one of these in the same chat:

   | Command | What it does |
   |---|---|
   | `/claude-fomo:log` | Writes a lesson about this session. You type nothing else. |
   | `/claude-fomo:interview` | Asks you 2 to 5 questions a senior, PM or customer would ask about this work, and reviews your answers. |
   | `/claude-fomo:derive` | Picks decisions you logged before and lets you design them yourself, one hint at a time. Works in any chat. |

3. Double-click **`.claude-fomo/index.html`** in your project. It opens in your browser.

That's it. There is nothing to set up.

## What a lesson looks like

- **How it works:** the mechanism in 2 to 4 sentences, not a diff summary
- **Read it in this order:** the files and functions to open, in order
- **What surprised me** and **what could bite again**
- **Decisions:** what was chosen, what was rejected, and why
- **Questions:** what you asked, the better question you *should* have asked, and honest feedback
- **Quiz:** 3 to 5 questions about your project. Click "Show answer" to check yourself.

Open [examples/entry.example.html](examples/entry.example.html) to see a full one.

Small sessions (renames, typos, formatting, dependency bumps) produce nothing. An empty log is better than a padded one.

## Where lessons are saved

In your project, in a `.claude-fomo` folder that git ignores by itself:

```text
.claude-fomo/
├── index.html          # open this
├── lessons/<id>.html   # one page per lesson
└── lessons/<id>.json   # the data behind it
```

It never shows up in `git status` and never gets committed. Deleting the folder deletes the lessons.

This plugin used to be called Learning Log. If you installed it under that name, run `claude plugin uninstall learning-log@learning-log`, then install it again with the commands above. Lessons in a project's old `.learning-log/` folder show up again if you rename the folder to `.claude-fomo/`. Lessons from 0.2 or earlier stay in `~/.learning-log/`; this version doesn't read them.

## Privacy

- Lessons are written from the current chat and the git diff. Nothing leaves your machine except what Claude already sees.
- Every lesson is checked for secrets before it's saved. Anything that looks like an API key, token, private key or password is rejected.

## Troubleshooting

| Problem | Fix |
| --- | --- |
| The command doesn't appear | Start a new session after installing. Type the full name, `/claude-fomo:log`. |
| "Nothing worth logging" | The session was small, or you ran it in a new, empty chat. Run it in the chat where the work happened. |
| "Python was not found" on Windows | Install Python 3.9+ from python.org. The plugin tries `python3`, `python` and `py -3`. |
| An update doesn't show up | Run both commands in [Update](#update), in that order, then start a new session. |

## How it works

```text
your chat + git diff ──► skill writes JSON ──► scripts/store.py ──► .claude-fomo/ (JSON + HTML)
```

The skills do the judgment (what mattered, what to ask). `scripts/store.py` does everything that must be exact: validation, secret checks, de-duplication and rendering. It's plain Python with only the standard library.

## Develop locally

```bash
git clone https://github.com/mazenfteha/claude-fomo
cd claude-fomo
claude --plugin-dir .                     # load the plugin for one session
python3 -m unittest discover -s tests     # run the tests (py -3 on Windows)
```

Before a release, bump `version` in `.claude-plugin/plugin.json` (and `PLUGIN_VERSION` in `scripts/store.py`), then run `claude plugin validate --strict .`.

## Credits

- The Tasks / Decisions / Questions structure, decision kinds, risk levels and the re-read date come from [swastij/claude-log-skill](https://github.com/swastij/claude-log-skill) (MIT).
- `/claude-fomo:derive` is inspired by [EricJujianZou/rederive](https://github.com/EricJujianZou/rederive) (MIT).
- The reading order, language matching and interview hints are inspired by [AbdulrahmanMasoud/comprende](https://github.com/AbdulrahmanMasoud/comprende) (MIT).

## License

MIT. See [LICENSE](LICENSE).
