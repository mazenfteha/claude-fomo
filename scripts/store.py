#!/usr/bin/env python3
"""Claude FOMO store: validate, save, list and render entries.

Standard library only, Python 3.9+. The entry shape is defined in
schema/entry.schema.json; the validation below mirrors it by hand and must be
kept in sync with it.

Everything lives in <project root>/.claude-fomo/, which ignores itself in git.
The project root is the first folder above the current directory that holds
.git, otherwise the current directory. CLAUDE_FOMO_HOME (tests only) names
the store folder itself.

    store.py save <entry.json>      validate, upsert, render, print the saved paths
    store.py validate <entry.json>  validate only, exit 1 with clear errors
    store.py list                   one line per lesson: date, id, title, re-read date
    store.py show <task-id>         print the lesson as plain text
    store.py interview-add <task-id> <items.json>  append interview items to a saved entry
    store.py derive-add <task-id> <items.json>     append derive results to a saved entry
    store.py derive-list            decisions not yet derived, as JSON
    store.py home                  print the store folder and the temp dir for drafts
"""

import argparse
import copy
import datetime as dt
import html
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

SCHEMA_VERSION = 1
FIRST_INTERVAL_DAYS = 3

# Per /log run. A stored entry merged over several runs may hold more.
COUNT_LIMITS = {"decisions": (0, 4), "questions": (1, 3), "quiz": (3, 5)}
# The field that identifies an item when merging, so re-running /log never duplicates it.
MERGE_KEYS = {"decisions": "title", "questions": "asked", "quiz": "question"}
# Items added by interview-add and derive-add: never overwritten, kept across full saves.
APPEND_ONLY_KEYS = {"interview": "question", "derive": "decision"}

LAYERS = ("business_logic", "code", "architecture", "stack")
RISKS = ("low", "medium", "high")
DECISION_KINDS = ("product", "architecture", "security", "workaround", "deferred", "process")
QUIZ_TYPES = ("predict", "why", "where", "trap")
INTERVIEW_ASKERS = ("senior", "pm", "customer")
INTERVIEW_TOPICS = ("technical", "product")
INTERVIEW_VERDICTS = ("solid", "partial", "missed", "skipped")
ASKER_LABELS = {"senior": "Senior", "pm": "PM", "customer": "Customer"}
# Items per interview-add or derive-add call. A stored entry has no limit.
APPEND_ADD_LIMITS = (1, 5)

TASK_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
PROJECT_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MAX_SNIPPET_LINES = 10

TOP_FIELDS = ("schema_version", "task", "decisions", "questions", "quiz", "interview", "derive", "code", "review")
TASK_FIELDS = (
    "id", "title", "project", "repo", "branch", "stack", "layers", "risk",
    "how_it_works", "surprised_me", "would_bite_again", "read_order", "created_at", "updated_at",
)
READ_ORDER_FIELDS = ("where", "role")
READ_ORDER_LIMITS = (1, 5)
DERIVE_FIELDS = ("decision", "result", "better_idea", "derived_at")
DERIVE_REQUIRED = DERIVE_FIELDS[:-1]
DERIVE_RESULTS = ("found", "hinted", "told")
TASK_REQUIRED = (
    "id", "title", "project", "stack", "layers", "risk",
    "how_it_works", "surprised_me", "would_bite_again",
)
DECISION_FIELDS = ("title", "chosen", "rejected", "why", "kind", "reversible", "files", "impact")
QUESTION_FIELDS = ("asked", "should_have_asked", "rating", "feedback")
QUIZ_FIELDS = ("type", "question", "answer", "file")
INTERVIEW_FIELDS = ("question", "asker", "topic", "verdict", "my_answer", "feedback",
                    "answer", "say_it", "file", "answered_at")
INTERVIEW_REQUIRED = INTERVIEW_FIELDS[:-1]
CODE_FIELDS = ("file", "before", "after", "note")
REVIEW_FIELDS = ("due", "interval_days", "last_reviewed", "times_reviewed")

# Values are never echoed in errors, so a rejected secret doesn't end up in a log either.
SECRET_PATTERNS = (
    ("AWS access key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("API secret key", re.compile(r"\b(?:sk|rk)[-_](?:[A-Za-z0-9]+[-_])*[A-Za-z0-9]{16,}")),
    ("GitHub token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})")),
    ("Slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}")),
    ("JSON Web Token", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")),
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("password in a URL", re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://[^/\s:@]+:[^/\s@]+@")),
    ("token in a URL", re.compile(r"://[A-Za-z0-9_-]{20,}@")),
    ("credential value", re.compile(
        r"(?i)(?<![a-z])(?:api[_-]?key|secret|token|password|passwd|pwd)[a-z0-9_-]*"
        r"[\"']?\s*[:=]\s*[\"']?[^\s\"'`,;.()\[\]{}<>$]{8,}(?=[\s\"'`,;]|$)"
    )),
)


class EntryError(Exception):
    """An entry that can't be saved. `errors` holds one message per problem."""

    def __init__(self, errors):
        super().__init__("\n".join(errors))
        self.errors = errors


# ---------------------------------------------------------------- paths


STORE_NAME = ".claude-fomo"
GITIGNORE_TEXT = "*\n"


def project_root(start=None):
    """The first folder at or above start (default: cwd) that holds .git, else start."""
    start = Path(start or Path.cwd()).resolve()
    for folder in (start,) + tuple(start.parents):
        if (folder / ".git").exists():
            return folder
    return start


def path_root():
    """The folder that entry file paths are relative to."""
    return Path.cwd().resolve() if os.environ.get("CLAUDE_FOMO_HOME") else project_root()


def store_dir():
    override = os.environ.get("CLAUDE_FOMO_HOME")
    return Path(override).expanduser() if override else project_root() / STORE_NAME


def lessons_dir():
    return store_dir() / "lessons"


def tmp_dir():
    return store_dir() / "tmp"


def ensure_store():
    """Create the store folder and make sure git ignores all of it."""
    folder = store_dir()
    folder.mkdir(parents=True, exist_ok=True)
    gitignore = folder / ".gitignore"
    if not gitignore.exists() or gitignore.read_text(encoding="utf-8") != GITIGNORE_TEXT:
        _write_atomic(gitignore, GITIGNORE_TEXT)
    return folder


def display_path(path):
    """path relative to the project, with forward slashes, or absolute when outside it."""
    path = Path(path).resolve()
    try:
        return path.relative_to(path_root()).as_posix()
    except ValueError:
        return str(path)


def path_warnings(data, root, prefix=""):
    """One warning per repo path in data that doesn't exist under root.

    data is an entry, or a list of interview or derive items named by prefix.
    """
    refs = []
    if isinstance(data, list):
        refs += [("%s[%d].file" % (prefix, i), item.get("file")) for i, item in enumerate(data)]
    else:
        for i, d in enumerate(data.get("decisions", [])):
            refs += [("decisions[%d].files[%d]" % (i, j), f) for j, f in enumerate(d.get("files", []))]
        refs += [("quiz[%d].file" % i, q.get("file")) for i, q in enumerate(data.get("quiz", []))]
        for i, r in enumerate(data.get("task", {}).get("read_order", [])):
            refs.append(("task.read_order[%d].where" % i, r.get("where", "").split("::")[0]))
        if data.get("code"):
            refs.append(("code.file", data["code"].get("file")))
        refs += [("interview[%d].file" % i, it.get("file")) for i, it in enumerate(data.get("interview", []))]
    return ["warning: %s: no such file in the project: %s" % (field, rel)
            for field, rel in refs if isinstance(rel, str) and rel.strip() and not (root / rel.strip()).exists()]


def entry_paths(task_id):
    base = lessons_dir() / task_id
    return base.with_suffix(".json"), base.with_suffix(".html")


def find_entry(task_id):
    """Return the stored JSON path for a task id, matched case-insensitively, or None."""
    root = lessons_dir()
    if not root.is_dir():
        return None
    wanted = task_id.casefold()
    for path in sorted(root.glob("*.json")):
        if path.stem.casefold() == wanted:
            return path
    return None


def iter_entries():
    root = lessons_dir()
    if not root.is_dir():
        return
    for path in sorted(root.glob("*.json")):
        yield path, load_json(path)


# ---------------------------------------------------------------- validation


def validate_entry(data, mode="input"):
    """Return a list of error messages; empty means valid.

    mode="input" checks a fresh entry from /log, including count limits.
    mode="stored" skips the max-count limits, since merged entries can grow.
    """
    errors = []
    if not isinstance(data, dict):
        return ["entry: expected a JSON object"]
    _check_keys(data, "", TOP_FIELDS, ("schema_version", "task", "decisions", "questions", "quiz"), errors)

    if "schema_version" in data and data["schema_version"] != SCHEMA_VERSION:
        errors.append("schema_version: expected %d, got %s" % (SCHEMA_VERSION, _show(data["schema_version"])))

    if "task" in data:
        _check_task(data["task"], errors)

    item_checks = {"decisions": _check_decision, "questions": _check_question, "quiz": _check_quiz_item}
    for key, check in item_checks.items():
        if key not in data:
            continue
        items = data[key]
        if not isinstance(items, list):
            errors.append("%s: expected a list" % key)
            continue
        low, high = COUNT_LIMITS[key]
        if len(items) < low:
            errors.append("%s: expected at least %d item%s, got %d" % (key, low, "" if low == 1 else "s", len(items)))
        if mode == "input" and len(items) > high:
            errors.append("%s: expected at most %d items, got %d" % (key, high, len(items)))
        for i, item in enumerate(items):
            check(item, "%s[%d]" % (key, i), errors)

    for key, check in (("interview", _check_interview_item), ("derive", _check_derive_item)):
        if key in data:
            if isinstance(data[key], list):
                for i, item in enumerate(data[key]):
                    check(item, "%s[%d]" % (key, i), errors)
            else:
                errors.append("%s: expected a list" % key)

    if "code" in data:
        _check_code(data["code"], errors)
    if "review" in data:
        _check_review(data["review"], errors)

    errors.extend(scan_secrets(data))
    return errors


def scan_secrets(data, path=""):
    errors = []
    if isinstance(data, dict):
        for key, value in data.items():
            errors.extend(scan_secrets(value, _join(path, key)))
    elif isinstance(data, list):
        for i, value in enumerate(data):
            errors.extend(scan_secrets(value, "%s[%d]" % (path, i)))
    elif isinstance(data, str):
        for name, pattern in SECRET_PATTERNS:
            if pattern.search(data):
                errors.append("%s: looks like it contains a %s. Remove it; never copy secrets into an entry"
                              % (path or "entry", name))
                break
    return errors


def _check_task(task, errors):
    path = "task"
    if not _check_keys(task, path, TASK_FIELDS, TASK_REQUIRED, errors):
        return
    if "id" in task:
        _check_pattern(task["id"], "task.id", TASK_ID_RE,
                       "letters, digits, '.', '_' or '-', starting with a letter or digit (max 100)", errors)
    if "title" in task:
        _check_text(task["title"], "task.title", errors, max_len=120)
    if "project" in task:
        _check_pattern(task["project"], "task.project", PROJECT_RE,
                       "a lowercase slug: a-z, 0-9, '.', '_' or '-' (max 64)", errors)
    for key in ("repo", "branch"):
        if key in task and task[key] is not None:
            _check_text(task[key], "task." + key, errors)
    if "stack" in task:
        _check_list(task["stack"], "task.stack", errors, min_items=1, unique=True)
    if "layers" in task:
        _check_list(task["layers"], "task.layers", errors, min_items=1, unique=True, choices=LAYERS)
    if "risk" in task:
        _check_enum(task["risk"], "task.risk", RISKS, errors)
    for key, max_len in (("how_it_works", 900), ("surprised_me", 400), ("would_bite_again", 400)):
        if key in task:
            _check_text(task[key], "task." + key, errors, max_len=max_len)
    if "read_order" in task:
        items = task["read_order"]
        low, high = READ_ORDER_LIMITS
        if not isinstance(items, list):
            errors.append("task.read_order: expected a list")
        else:
            if not low <= len(items) <= high:
                errors.append("task.read_order: expected %d to %d items, got %d" % (low, high, len(items)))
            for i, item in enumerate(items):
                _check_read_order_item(item, "task.read_order[%d]" % i, errors)
    for key in ("created_at", "updated_at"):
        if key in task:
            _check_datetime(task[key], "task." + key, errors)


def _check_read_order_item(item, path, errors):
    if not _check_keys(item, path, READ_ORDER_FIELDS, READ_ORDER_FIELDS, errors):
        return
    for key, max_len in (("where", 200), ("role", 120)):
        if key in item:
            _check_text(item[key], "%s.%s" % (path, key), errors, max_len=max_len)


def _check_derive_item(item, path, errors):
    if not _check_keys(item, path, DERIVE_FIELDS, DERIVE_REQUIRED, errors):
        return
    if "decision" in item:
        _check_text(item["decision"], path + ".decision", errors, max_len=120)
    if "result" in item:
        _check_enum(item["result"], path + ".result", DERIVE_RESULTS, errors)
    if item.get("better_idea") is not None:
        _check_text(item["better_idea"], path + ".better_idea", errors, max_len=400)
    if "derived_at" in item:
        _check_datetime(item["derived_at"], path + ".derived_at", errors)


def _check_decision(item, path, errors):
    if not _check_keys(item, path, DECISION_FIELDS, DECISION_FIELDS[:-1], errors):
        return
    if "title" in item:
        _check_text(item["title"], path + ".title", errors, max_len=120)
    for key in ("chosen", "why"):
        if key in item:
            _check_text(item[key], "%s.%s" % (path, key), errors)
    if "impact" in item:
        _check_text(item["impact"], path + ".impact", errors)
    if "rejected" in item:
        _check_list(item["rejected"], path + ".rejected", errors, min_items=1,
                    hint="name at least one real alternative that was not used")
    if "kind" in item:
        _check_enum(item["kind"], path + ".kind", DECISION_KINDS, errors)
    if "reversible" in item and not isinstance(item["reversible"], bool):
        errors.append("%s.reversible: expected true or false, got %s" % (path, _show(item["reversible"])))
    if "files" in item:
        _check_list(item["files"], path + ".files", errors, min_items=1)


def _check_question(item, path, errors):
    if not _check_keys(item, path, QUESTION_FIELDS, QUESTION_FIELDS, errors):
        return
    for key in ("asked", "should_have_asked", "feedback"):
        if key in item:
            _check_text(item[key], "%s.%s" % (path, key), errors)
    if "rating" in item:
        rating = item["rating"]
        if not _is_int(rating) or not 1 <= rating <= 5:
            errors.append("%s.rating: expected a whole number from 1 to 5, got %s" % (path, _show(rating)))


def _check_quiz_item(item, path, errors):
    if not _check_keys(item, path, QUIZ_FIELDS, QUIZ_FIELDS, errors):
        return
    if "type" in item:
        _check_enum(item["type"], path + ".type", QUIZ_TYPES, errors)
    if "question" in item:
        _check_text(item["question"], path + ".question", errors)
    if "answer" in item:
        _check_text(item["answer"], path + ".answer", errors, max_len=500)
    if "file" in item:
        _check_text(item["file"], path + ".file", errors)


def _check_interview_item(item, path, errors):
    if not _check_keys(item, path, INTERVIEW_FIELDS, INTERVIEW_REQUIRED, errors):
        return
    for key, choices in (("asker", INTERVIEW_ASKERS), ("topic", INTERVIEW_TOPICS), ("verdict", INTERVIEW_VERDICTS)):
        if key in item:
            _check_enum(item[key], "%s.%s" % (path, key), choices, errors)
    for key, max_len in (("question", 300), ("answer", 500), ("say_it", 300), ("file", None)):
        if key in item:
            _check_text(item[key], "%s.%s" % (path, key), errors, max_len=max_len)
    skipped = item.get("verdict") == "skipped"
    for key, max_len in (("my_answer", 2000), ("feedback", 600)):
        value = item.get(key)
        if value is None:
            if key == "feedback" and "feedback" in item and not skipped:
                errors.append("%s.feedback: required unless the verdict is skipped" % path)
        elif skipped:
            errors.append("%s.%s: must be null when the verdict is skipped" % (path, key))
        else:
            _check_text(value, "%s.%s" % (path, key), errors, max_len=max_len)
    if "answered_at" in item:
        _check_datetime(item["answered_at"], path + ".answered_at", errors)


def _check_code(code, errors):
    path = "code"
    if not _check_keys(code, path, CODE_FIELDS, CODE_FIELDS[:-1], errors):
        return
    for key in ("file", "note"):
        if key in code:
            _check_text(code[key], "%s.%s" % (path, key), errors)
    for key in ("before", "after"):
        if key not in code:
            continue
        snippet = code[key]
        if not isinstance(snippet, str):
            errors.append("%s.%s: expected a string, got %s" % (path, key, _show(snippet)))
        elif len(snippet.split("\n")) > MAX_SNIPPET_LINES:
            errors.append("%s.%s: expected at most %d lines, got %d"
                          % (path, key, MAX_SNIPPET_LINES, len(snippet.split("\n"))))


def _check_review(review, errors):
    path = "review"
    if not _check_keys(review, path, REVIEW_FIELDS, REVIEW_FIELDS, errors):
        return
    if "due" in review:
        _check_date(review["due"], "review.due", errors)
    if "last_reviewed" in review and review["last_reviewed"] is not None:
        _check_date(review["last_reviewed"], "review.last_reviewed", errors)
    if "interval_days" in review:
        value = review["interval_days"]
        if not _is_int(value) or value < 1:
            errors.append("review.interval_days: expected a whole number of at least 1, got %s" % _show(value))
    if "times_reviewed" in review:
        value = review["times_reviewed"]
        if not _is_int(value) or value < 0:
            errors.append("review.times_reviewed: expected a whole number of at least 0, got %s" % _show(value))


def _check_keys(obj, path, allowed, required, errors):
    """Check obj is an object with the required keys and nothing unknown. False if not an object."""
    label = path or "entry"
    if not isinstance(obj, dict):
        errors.append("%s: expected an object, got %s" % (label, _show(obj)))
        return False
    for key in required:
        if key not in obj:
            errors.append("%s: required field is missing" % _join(path, key))
    for key in obj:
        if key not in allowed:
            errors.append("%s: unknown field (allowed: %s)" % (_join(path, key), ", ".join(allowed)))
    return True


def _check_text(value, path, errors, max_len=None):
    if not isinstance(value, str):
        errors.append("%s: expected a string, got %s" % (path, _show(value)))
    elif not value.strip():
        errors.append("%s: must not be empty" % path)
    elif max_len is not None and len(value) > max_len:
        errors.append("%s: too long (%d characters, max %d)" % (path, len(value), max_len))


def _check_pattern(value, path, pattern, description, errors):
    if not isinstance(value, str):
        errors.append("%s: expected a string, got %s" % (path, _show(value)))
    elif not pattern.match(value):
        errors.append("%s: %s is not valid; use %s" % (path, _show(value), description))


def _check_enum(value, path, choices, errors):
    if value not in choices:
        errors.append("%s: %s is not one of %s" % (path, _show(value), ", ".join(choices)))


def _check_list(value, path, errors, min_items=0, unique=False, choices=None, hint=None):
    if not isinstance(value, list):
        errors.append("%s: expected a list, got %s" % (path, _show(value)))
        return
    if len(value) < min_items:
        message = "%s: expected at least %d item%s" % (path, min_items, "" if min_items == 1 else "s")
        errors.append(message + ("; " + hint if hint else ""))
    for i, item in enumerate(value):
        item_path = "%s[%d]" % (path, i)
        if choices is not None:
            _check_enum(item, item_path, choices, errors)
        else:
            _check_text(item, item_path, errors)
    if unique:
        seen = set()
        for item in value:
            if isinstance(item, str) and item in seen:
                errors.append("%s: %s is listed twice" % (path, _show(item)))
            seen.add(item if isinstance(item, str) else None)


def _check_datetime(value, path, errors):
    if not isinstance(value, str) or "T" not in value or parse_datetime(value) is None:
        errors.append("%s: expected an ISO 8601 date-time like 2026-10-21T14:05:00+00:00, got %s"
                      % (path, _show(value)))


def _check_date(value, path, errors):
    ok = isinstance(value, str) and DATE_RE.match(value)
    if ok:
        try:
            dt.date.fromisoformat(value)
        except ValueError:
            ok = False
    if not ok:
        errors.append("%s: expected a date like 2026-10-21, got %s" % (path, _show(value)))


def parse_datetime(value):
    try:
        # fromisoformat only accepts a trailing "Z" from Python 3.11 on.
        return dt.datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
    except ValueError:
        return None


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _join(path, key):
    return "%s.%s" % (path, key) if path else key


def _show(value):
    text = json.dumps(value, ensure_ascii=False)
    return text if len(text) <= 60 else text[:57] + "..."


# ---------------------------------------------------------------- save / merge


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_entry_file(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f)
    except FileNotFoundError:
        raise EntryError(["%s: file not found" % path])
    except json.JSONDecodeError as e:
        raise EntryError(["%s: not valid JSON (line %d, column %d: %s)" % (path, e.lineno, e.colno, e.msg)])


def save(src, now=None):
    """Validate the entry at src and upsert it by task.id.

    Returns a dict with status ("new", "updated" or "unchanged"), the saved paths
    and how many decisions, questions and quiz items were added.
    """
    src = Path(src)
    incoming = load_entry_file(src)
    errors = validate_entry(incoming, mode="input")
    if errors:
        raise EntryError(errors)

    now = now or dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    task = incoming["task"]
    ensure_store()
    json_path, html_path = entry_paths(task["id"])
    existing_path = find_entry(task["id"])

    notes = []
    if "review" in incoming:
        notes.append("note: ignored the review block; review dates are managed by store.py")

    if existing_path is None:
        entry, added = _new_entry(incoming, now)
        status = "new"
    else:
        json_path, html_path = existing_path, existing_path.with_suffix(".html")
        existing = load_json(existing_path)
        entry, added = _merge(existing, incoming)
        status = "unchanged" if _without_updated_at(entry) == _without_updated_at(existing) else "updated"
        if status == "updated":
            entry["task"]["updated_at"] = now.isoformat()
        else:
            entry = existing

    stored_errors = validate_entry(entry, mode="stored")
    if stored_errors:
        raise EntryError(["merged entry is invalid: " + e for e in stored_errors])

    if status != "unchanged":
        _write_atomic(json_path, json.dumps(entry, indent=2, ensure_ascii=False) + "\n")
    index_path = write_site(json_path)

    if _is_inside(src, tmp_dir()):
        src.unlink()

    return {"status": status, "id": entry["task"]["id"], "json": json_path, "html": html_path, "index": index_path,
            "added": added, "notes": notes, "warnings": path_warnings(incoming, path_root())}


def add_interview(task_id, src, now=None):
    """Append the interview items in the JSON list at src to the saved entry task_id.

    Items whose question is already stored are skipped; stored items are never changed.
    Returns a dict with status ("updated" or "unchanged"), the saved paths, the added
    and skipped counts and path warnings.
    """
    return _append_items(task_id, src, "interview", _check_interview_item, "answered_at", now)


def add_derive(task_id, src, now=None):
    """Append the derive results in the JSON list at src to the saved entry task_id.

    Each item's decision must match a decision title in that entry (ignoring case and
    spacing); it is stored with the exact title. Same return value as add_interview.
    """
    def match_titles(items, entry, errors):
        titles = {_merge_key(d["title"]): d["title"] for d in entry["decisions"]}
        for i, item in enumerate(items):
            title = titles.get(_merge_key(item["decision"]))
            if title is None:
                errors.append("derive[%d].decision: no decision with this title in %s; use one from derive-list"
                              % (i, entry["task"]["id"]))
            else:
                item["decision"] = title
    return _append_items(task_id, src, "derive", _check_derive_item, "derived_at", now, match_titles)


def _append_items(task_id, src, kind, check, stamp, now, prepare=None):
    """Shared by add_interview and add_derive: validate, append new items only, re-render."""
    src = Path(src)
    items = load_entry_file(src)
    if not isinstance(items, list):
        raise EntryError(["%s: expected a JSON list of %s items" % (src, kind)])
    low, high = APPEND_ADD_LIMITS
    if not low <= len(items) <= high:
        raise EntryError(["%s: expected %d to %d items, got %d" % (kind, low, high, len(items))])
    errors = []
    for i, item in enumerate(items):
        check(item, "%s[%d]" % (kind, i), errors)
    errors.extend(scan_secrets(items, kind))
    if errors:
        raise EntryError(errors)

    ensure_store()
    json_path = find_entry(task_id)
    if json_path is None:
        raise EntryError(["%s: no entry with this task id in %s; save the lesson first"
                          % (task_id, display_path(lessons_dir()))])
    entry = load_json(json_path)
    items = copy.deepcopy(items)
    if prepare:
        prepare(items, entry, errors)
        if errors:
            raise EntryError(errors)

    now = now or dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    items = [dict(item, **{stamp: item.get(stamp) or now.isoformat()}) for item in items]
    stored = entry.get(kind, [])
    combined = _append_new(stored, items, APPEND_ONLY_KEYS[kind])
    added = len(combined) - len(stored)

    if added:
        entry = copy.deepcopy(entry)
        entry[kind] = combined
        entry["task"]["updated_at"] = now.isoformat()
        entry = canonical(entry)
        stored_errors = validate_entry(entry, mode="stored")
        if stored_errors:
            raise EntryError(["merged entry is invalid: " + e for e in stored_errors])
        _write_atomic(json_path, json.dumps(entry, indent=2, ensure_ascii=False) + "\n")
    index_path = write_site(json_path)

    if _is_inside(src, tmp_dir()):
        src.unlink()

    return {"status": "updated" if added else "unchanged", "id": entry["task"]["id"], "json": json_path,
            "html": json_path.with_suffix(".html"), "index": index_path, "added": added,
            "skipped": len(items) - added, "warnings": path_warnings(items, path_root(), kind)}


def pending_derive():
    """Every logged decision not yet derived, newest lesson first, with what derive needs."""
    rows = sorted(iter_entries(), key=lambda pair: pair[1]["task"].get("created_at", ""), reverse=True)
    pending = []
    for _, entry in rows:
        task = entry["task"]
        done = {_merge_key(item["decision"]) for item in entry.get("derive", [])}
        for d in entry["decisions"]:
            if _merge_key(d["title"]) in done:
                continue
            pending.append({"task_id": task["id"], "lesson_title": task["title"],
                            "how_it_works": task["how_it_works"], "read_order": task.get("read_order", []),
                            "title": d["title"], "chosen": d["chosen"], "rejected": d["rejected"],
                            "why": d["why"], "kind": d["kind"], "files": d["files"]})
    return pending


def _new_entry(incoming, now):
    entry = copy.deepcopy(incoming)
    entry.pop("review", None)
    task = entry["task"]
    task.setdefault("created_at", now.isoformat())
    task.setdefault("updated_at", task["created_at"])
    added = {}
    for key, field in MERGE_KEYS.items():
        entry[key] = _append_new([], entry[key], field)
        added[key] = len(entry[key])
    for key, field in APPEND_ONLY_KEYS.items():
        if key in entry:
            entry[key] = _append_new([], entry[key], field)
    created =parse_datetime(task["created_at"]).date()
    entry["review"] = {
        "due": (created + dt.timedelta(days=FIRST_INTERVAL_DAYS)).isoformat(),
        "interval_days": FIRST_INTERVAL_DAYS,
        "last_reviewed": None,
        "times_reviewed": 0,
    }
    return canonical(entry), added


def _merge(existing, incoming):
    """Update task fields, append only new decisions/questions/quiz items, keep review."""
    entry = copy.deepcopy(existing)
    task = dict(existing["task"])
    task.update(incoming["task"])
    task["id"] = existing["task"]["id"]  # the file name; a re-log may type it in another case
    task["created_at"] = existing["task"]["created_at"]
    task["updated_at"] = existing["task"].get("updated_at", task["created_at"])
    entry["task"] = task
    entry["schema_version"] = SCHEMA_VERSION
    added = {}
    for key, field in MERGE_KEYS.items():
        before = len(entry.get(key, []))
        entry[key] = _append_new(entry.get(key, []), incoming[key], field)
        added[key] = len(entry[key]) - before
    for key, field in APPEND_ONLY_KEYS.items():
        combined = _append_new(existing.get(key, []), incoming.get(key, []), field)
        if combined:
            entry[key] = combined
    if "code" in incoming:
        entry["code"] = copy.deepcopy(incoming["code"])
    return canonical(entry), added


def _append_new(items, new_items, field):
    result = list(items)
    seen = {_merge_key(item[field]) for item in items}
    for item in new_items:
        key = _merge_key(item[field])
        if key not in seen:
            seen.add(key)
            result.append(copy.deepcopy(item))
    return result


def _merge_key(text):
    return " ".join(text.split()).casefold()


def _without_updated_at(entry):
    entry = copy.deepcopy(entry)
    entry.get("task", {}).pop("updated_at", None)
    return entry


def canonical(entry):
    """Order keys like the schema so stored files diff cleanly."""
    orders = {"task": TASK_FIELDS, "code": CODE_FIELDS, "review": REVIEW_FIELDS}
    item_orders = {"decisions": DECISION_FIELDS, "questions": QUESTION_FIELDS, "quiz": QUIZ_FIELDS,
                   "interview": INTERVIEW_FIELDS, "derive": DERIVE_FIELDS}
    out = {}
    for key in TOP_FIELDS:
        if key not in entry:
            continue
        value = entry[key]
        if key in orders:
            value = _ordered(value, orders[key])
        elif key in item_orders:
            value = [_ordered(item, item_orders[key]) for item in value]
        out[key] = value
    return out


def _ordered(obj, order):
    return {key: obj[key] for key in order if key in obj}


def _write_atomic(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-", suffix=path.suffix)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _is_inside(path, folder):
    try:
        path.resolve().relative_to(folder.resolve())
        return True
    except ValueError:
        return False


# ---------------------------------------------------------------- html
#
# Readable output is HTML rendered from the JSON. Pages use no JavaScript and no
# network: answers hide in <details>, styles and fonts are copied next to the pages. Every
# value from an entry is escaped, because lesson text comes from transcripts and code.

PLUGIN_VERSION = "0.4.0"
VERDICT_LABELS = {"solid": "Solid", "partial": "Partial", "missed": "Missed", "skipped": "Skipped"}
DERIVE_LABELS = {"found": "found it myself", "hinted": "needed hints", "told": "was told"}
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
# Group 1 is a sentence end. The first two branches skip `code` and abbreviations, whose dots don't count.
SENTENCE_END_RE = re.compile(
    "`[^`]*`|\\b(?:e\\.g|i\\.e|vs|etc)\\."
    "|([.!?\u061f][\"')\\]\u201d\u2019\u00bb]*(?=\\s)|[\u3002\uff01\uff1f][\u201d\u2019\u300d\u300f]*)", re.IGNORECASE)
TECH_DEBT_KINDS = ("workaround", "deferred")

# The styles are the landing page's. The fonts come from it too, so both always match.
STYLE_PATH = Path(__file__).resolve().parent / "lesson.css"
FONTS_SRC = Path(__file__).resolve().parent.parent / "site" / "fonts"


def _e(value):
    return html.escape(str(value), quote=True)


def _text(value, tag="p"):
    return '<%s dir="auto">%s</%s>' % (tag, _e(value), tag)


def _labelled(label, value):
    # The value gets its own direction: an English label must not force an Arabic value left-to-right.
    return '<p dir="auto"><strong>%s</strong> <span dir="auto">%s</span></p>' % (_e(label), _e(value))


def _code(value):
    return "<code>%s</code>" % _e(value)


def _nice_date(value):
    """14 Oct 2026, from a date or date-time. Fixed names, so the system locale can't change them."""
    day = parse_datetime(value).date()
    return "%d %s %d" % (day.day, MONTHS[day.month - 1], day.year)


def _first_sentence(text):
    """Split text after its first sentence. Dots inside code or in "e.g." don't end one."""
    end = next((match for match in SENTENCE_END_RE.finditer(text) if match.group(1)), None)
    return (text[:end.end()], text[end.end():]) if end else (text, "")


def _highlight(value):
    first, rest = _first_sentence(value)
    return '<p dir="auto"><mark>%s</mark>%s</p>' % (_e(first), _e(rest))


def _files(paths):
    return '<p class="files">%s</p>' % " ".join(_code(path) for path in paths)


def _answer(parts):
    return ["<details>", "<summary>Show answer</summary>", '<div class="answer">'] + parts + ["</div>", "</details>"]


def _section(section_id, heading, parts, note=None, css_class=None):
    head = ['<div class="head">', "<h2>%s</h2>" % _e(heading)]
    if note:
        head.append('<p class="hand">%s</p>' % _e(note))
    return (['<section id="%s"%s>' % (section_id, ' class="%s"' % css_class if css_class else ""), '<div class="wrap">']
            + head + ["</div>", '<div class="body">'] + parts + ["</div>", "</div>", "</section>"])


def _page(title, body, css_href, back=None):
    brand = "claude-<mark>fomo</mark>"
    lines = ["<!doctype html>", '<html lang="en">', "<head>", '<meta charset="utf-8">',
             '<meta name="viewport" content="width=device-width, initial-scale=1">',
             "<title>%s</title>" % _e(title), '<link rel="stylesheet" href="%s">' % css_href,
             "</head>", "<body>", '<div class="wrap bar">']
    if back:
        lines += ['<a class="brand" href="%s">%s</a>' % (back, brand), '<a class="back" href="%s">All lessons</a>' % back]
    else:
        lines.append('<span class="brand">%s</span>' % brand)
    return "\n".join(lines + ["</div>", "<main>"] + body + ["</main>", "</body>", "</html>"]) + "\n"


def render_html(entry, back="../index.html"):
    """The lesson page. Links assume it lives in lessons/ next to ../style.css."""
    task = entry["task"]
    meta = [("Risk", '<dd class="risk-%s">%s</dd>' % (_e(task["risk"]), _e(task["risk"].capitalize())))]
    values = [("Stack", ", ".join(task["stack"])),
              ("Layers", ", ".join(layer.replace("_", " ") for layer in task["layers"])),
              ("Branch", task.get("branch")), ("Repo", task.get("repo")),
              ("Logged", _nice_date(task["created_at"]) if task.get("created_at") else None),
              ("Re-read", _nice_date(entry["review"]["due"]) if entry.get("review") else None)]
    meta += [(label, _text(value, "dd")) for label, value in values if value]

    sections = [("how", "How it works", ['<div class="lead">', _text(task["how_it_works"]), "</div>"])]
    if task.get("read_order"):
        items = ["<li><div>%s%s</div></li>" % (_code(r["where"]), _text(r["role"])) for r in task["read_order"]]
        sections.append(("read-order", "Read it in this order", ['<ol class="path">'] + items + ["</ol>"]))
    sections.append(("surprised", "What surprised me",
                     ['<div class="lead">', _text(task["surprised_me"]), "</div>"]))
    sections.append(("bite", "What could bite again", [_highlight(task["would_bite_again"])],
                     "the trap you'd hit again", "dark"))
    if entry["decisions"]:
        sections.append(("decisions", "Decisions", _decisions_html(entry["decisions"])))
    sections.append(("questions", "What I asked", _questions_html(entry["questions"])))
    if entry.get("code"):
        sections.append(("code", "The code", _code_html(entry["code"])))
    if entry.get("interview"):
        sections.append(("interview", "Interview", _interview_html(entry["interview"])))
    if entry.get("derive"):
        sections.append(("derived", "Derived", _derived_html(entry["derive"])))
    sections.append(("quiz", "Quiz", _quiz_html(entry["quiz"]), "no peeking"))

    body = ['<header class="wrap">',
            '<p class="id">Lesson %s, %s</p>' % (_e(task["id"]), _e(task["project"])), _text(task["title"], "h1"),
            '<dl class="meta">' + "".join("<div><dt>%s</dt>%s</div>" % pair for pair in meta) + "</dl>",
            '<nav class="jump" aria-label="In this lesson">']
    body += ['<a href="#%s">%s</a>' % (s[0], _e(s[1])) for s in sections]
    body += ["</nav>", "</header>"]
    for section in sections:
        body += _section(*section)
    return _page(task["title"], body, "../style.css", back)


def _decisions_html(decisions):
    parts = []
    for d in decisions:
        parts += ['<article class="item">', _text(d["title"], "h3"),
                  '<p class="small">%s, %s</p>' % (_e(d["kind"].capitalize()),
                                                   "reversible" if d["reversible"] else "hard to reverse"),
                  '<div class="versus">',
                  '<div class="chose"><strong>Chose</strong>%s</div>' % _text(d["chosen"]),
                  "<div><strong>Instead of</strong><ul>%s</ul></div>" % "".join(_text(r, "li") for r in d["rejected"]),
                  "</div>", _labelled("Why:", d["why"])]
        if d.get("impact"):
            parts.append(_labelled("Impact:", d["impact"]))
        parts += [_files(d["files"]), "</article>"]
    return parts


def _questions_html(questions):
    parts = []
    for q in questions:
        bars = "".join('<i class="on"></i>' if i < q["rating"] else "<i></i>" for i in range(5))
        parts += ['<article class="item">', _text(q["asked"]).replace("<p ", '<p class="bubble" ', 1),
                  '<p class="hand">I should have asked</p>',
                  '<p class="better" dir="auto"><mark>%s</mark></p>' % _e(q["should_have_asked"]),
                  '<p class="small rating"><span class="bars" aria-hidden="true">%s</span> '
                  "How I drove it: %d out of 5</p>" % (bars, q["rating"]),
                  _text(q["feedback"]), "</article>"]
    return parts


def _code_html(code):
    parts = [_text(code["note"])] if code.get("note") else []
    parts.append(_files([code["file"]]))
    for label, key in (("Before", "before"), ("After", "after")):
        if code[key].strip():
            parts += ['<div class="%s">' % key, "<strong>%s</strong>" % label,
                      '<pre tabindex="0"><code>%s</code></pre>' % _e(code[key]), "</div>"]
    return parts


def _interview_html(items):
    parts = []
    for item in items:
        verdict = item["verdict"]
        parts += ['<article class="item">',
                  '<p class="small">%s asks: <span class="verdict %s">%s</span></p>'
                  % (ASKER_LABELS[item["asker"]], verdict, VERDICT_LABELS[verdict]),
                  _text(item["question"], "h3")]
        answer = [_labelled("Answer:", item["answer"]), _labelled("Say it:", item["say_it"]), _files([item["file"]])]
        if verdict == "skipped":
            parts += _answer(answer)
        else:
            parts += [_labelled("My answer:", item["my_answer"] or "I didn't know."),
                      _labelled("Feedback:", item["feedback"])] + answer
        parts.append("</article>")
    return parts


def _derived_html(items):
    parts = []
    for item in items:
        parts += ['<article class="item">', _text(item["decision"], "h3"),
                  '<p class="small"><span class="result %s">%s</span></p>'
                  % (item["result"], DERIVE_LABELS[item["result"]])]
        if item.get("better_idea"):
            parts.append(_labelled("Better idea:", item["better_idea"]))
        parts.append("</article>")
    return parts


def _quiz_html(items):
    parts = []
    for item in items:
        parts += ['<article class="card">', '<p class="small">%s</p>' % _e(item["type"].capitalize()),
                  _text(item["question"], "h3")]
        parts += _answer([_text(item["answer"]), '<p class="small">From %s</p>' % _code(item["file"])])
        parts.append("</article>")
    return parts


def render_index(entries):
    """index.html: every lesson, what to practice and tech debt. Empty sections are left out."""
    entries = sorted(entries, key=lambda e: e["task"].get("created_at", ""), reverse=True)
    project = entries[0]["task"]["project"] if entries else project_root().name

    def link(entry):
        return '<a href="lessons/%s.html">%s</a>' % (_e(entry["task"]["id"]), _e(entry["task"]["id"]))

    def aside_section(section_id, heading, parts):
        return ['<section id="%s">' % section_id, "<h2>%s</h2>" % heading] + parts + ["</section>"]

    rows = []
    for entry in entries:
        task = entry["task"]
        due = (entry.get("review") or {}).get("due")
        dates = [_nice_date(task["created_at"])] if task.get("created_at") else []
        dates += ["re-read " + _nice_date(due)] if due else []
        rows.append('<li><h2><a dir="auto" href="lessons/%s.html">%s</a></h2>'
                    '<p class="small"><span class="risk-%s">%s risk</span>, %s, %s</p><p class="small dates">%s</p></li>' % (
                        _e(task["id"]), _e(task["title"]), _e(task["risk"]), _e(task["risk"].capitalize()),
                        _plural(len(entry["decisions"]), "decision"), _plural(len(entry["quiz"]), "quiz question"),
                        " ".join("<span>%s</span>" % date for date in dates)))

    aside = []
    total = sum(len(entry["decisions"]) for entry in entries)
    derived = [item for entry in entries for item in entry.get("derive", [])]
    retry = ['<li>%s<p class="small"><span class="%s">%s</span> in %s</p></li>' % (
        _text(item["question"]), item["verdict"], VERDICT_LABELS[item["verdict"]], link(entry))
        for entry in entries for item in entry.get("interview", []) if item["verdict"] != "solid"]
    practice = []
    if total:
        found = sum(1 for item in derived if item["result"] == "found")
        practice += ["<p>%d of %s derived, %d found yourself</p>" % (len(derived), _plural(total, "decision"), found),
                     '<progress max="%d" value="%d" aria-label="Decisions derived"></progress>' % (total, len(derived))]
        if len(derived) < total:
            practice.append('<p class="small">Run <code>/claude-fomo:derive</code> for the next one.</p>')
    if retry:
        practice += ["<ul>"] + retry + ["</ul>"]
    if practice:
        aside += aside_section("practice", "To practice", practice)
    debt = ['<li>%s<p class="small">%s in %s</p></li>' % (_text(d["title"]), _e(d["kind"].capitalize()), link(entry))
            for entry in entries for d in entry["decisions"] if d["kind"] in TECH_DEBT_KINDS]
    if debt:
        aside += aside_section("tech-debt", "Tech debt", ["<ul>"] + debt + ["</ul>"])

    body = ['<header class="wrap">', _text(project, "h1"),
            '<p class="intro">%s from this project. Open one to read it, and come back around its re-read date.</p>'
            % _plural(len(entries), "lesson"), "</header>",
            '<div class="wrap home%s">' % ("" if aside else " single"),
            '<ul class="lessons" id="lessons">'] + rows + ["</ul>"]
    if aside:
        body += ["<aside>"] + aside + ["</aside>"]
    return _page("Claude FOMO: " + project, body + ["</div>"], "style.css")


def render_text(entry):
    """A compact plain-text view for `show`, so skills read the lesson without HTML."""
    task = entry["task"]
    lines = [task["title"], "id: %s" % task["id"], "", "How it works: " + task["how_it_works"], ""]
    if entry["decisions"]:
        lines.append("Decisions:")
        lines += ["%d. %s" % (i, d["title"]) for i, d in enumerate(entry["decisions"], 1)]
        lines.append("")
    lines.append("Quiz:")
    lines += ["%d. %s" % (i, q["question"]) for i, q in enumerate(entry["quiz"], 1)]
    if entry.get("interview"):
        lines += ["", "Interview:"]
        lines += ["- [%s] %s" % (item["verdict"], item["question"]) for item in entry["interview"]]
    if entry.get("derive"):
        lines += ["", "Derived:"]
        lines += ["- [%s] %s" % (item["result"], item["decision"]) for item in entry["derive"]]
    return "\n".join(lines) + "\n"


def _write_if_changed(path, text):
    if not path.exists() or path.read_text(encoding="utf-8") != text:
        _write_atomic(path, text)


def copy_fonts(folder):
    """Copy missing or incomplete fonts, with their licences, into folder/fonts.

    Without them the pages fall back to system fonts, so a failure never blocks a save.
    """
    target = folder / "fonts"
    try:
        for src in sorted(FONTS_SRC.glob("*.woff2")) + sorted(FONTS_SRC.glob("OFL-*.txt")):
            dest = target / src.name
            if dest.exists() and dest.stat().st_size == src.stat().st_size:
                continue
            target.mkdir(exist_ok=True)
            partial = target / (src.name + ".part")
            shutil.copyfile(str(src), str(partial))
            os.replace(str(partial), str(dest))
    except OSError:
        pass


def write_site(changed=None):
    """Write style.css, the fonts, the changed lesson page and index.html; return the index path.

    changed is the JSON path of the lesson that was just saved. After a plugin update
    (.version differs) every lesson page is re-rendered, so pages never mix layouts.
    """
    folder = ensure_store()
    _write_if_changed(folder / "style.css", STYLE_PATH.read_text(encoding="utf-8"))
    copy_fonts(folder)
    version_path = folder / ".version"
    current = version_path.read_text(encoding="utf-8").strip() if version_path.exists() else None
    pairs = list(iter_entries())
    if current != PLUGIN_VERSION:
        targets = pairs
    else:
        targets = [(path, entry) for path, entry in pairs
                   if (changed and path == Path(changed)) or not path.with_suffix(".html").exists()]
    for path, entry in targets:
        _write_if_changed(path.with_suffix(".html"), render_html(entry))
    if current != PLUGIN_VERSION:
        _write_atomic(version_path, PLUGIN_VERSION)
    index = folder / "index.html"
    _write_if_changed(index, render_index([entry for _, entry in pairs]))
    return index


# ---------------------------------------------------------------- queries


def summary_line(entry):
    task = entry["task"]
    created = parse_datetime(task["created_at"]).date().isoformat() if task.get("created_at") else "----------"
    due = (entry.get("review") or {}).get("due", "-")
    return "%s  %-24s  %s  (re-read %s)" % (created, task["id"], task["title"], due)


# ---------------------------------------------------------------- CLI


def _cmd_save(args):
    result = save(args.entry)
    added = result["added"]
    if result["status"] == "unchanged":
        detail = "unchanged"
    else:
        detail = "%s: +%s, +%s, +%d quiz" % (
            result["status"], _plural(added["decisions"], "decision"),
            _plural(added["questions"], "question"), added["quiz"])
    for note in result["notes"]:
        print(note, file=sys.stderr)
    for warning in result["warnings"]:
        print(warning)
    print("saved %s (%s)" % (result["id"], detail))
    print("open:  %s" % display_path(result["html"]))
    print("index: %s" % display_path(result["index"]))
    return 0


def _cmd_interview_add(args):
    return _print_added("interview", add_interview(args.task_id, args.items))


def _cmd_derive_add(args):
    return _print_added("derive", add_derive(args.task_id, args.items))


def _cmd_derive_list(args):
    pairs = list(iter_entries())
    data = {"total": sum(len(entry["decisions"]) for _, entry in pairs),
            "derived": sum(len(entry.get("derive", [])) for _, entry in pairs),
            "pending": pending_derive()}
    print(json.dumps(data, indent=2, ensure_ascii=False))
    return 0


def _print_added(kind, result):
    if result["added"]:
        detail = "%s: +%d, %s skipped" % (kind, result["added"], _plural(result["skipped"], "duplicate"))
    else:
        detail = "%s: unchanged" % kind
    for warning in result["warnings"]:
        print(warning)
    print("saved %s (%s)" % (result["id"], detail))
    print("open:  %s" % display_path(result["html"]))
    print("index: %s" % display_path(result["index"]))
    return 0


def _plural(count, noun):
    return "%d %s%s" % (count, noun, "" if count == 1 else "s")


def _cmd_validate(args):
    errors = validate_entry(load_entry_file(args.entry), mode="stored" if args.stored else "input")
    if errors:
        raise EntryError(errors)
    print("valid: %s" % args.entry)
    return 0


def _cmd_list(args):
    rows = sorted(iter_entries(), key=lambda pair: pair[1]["task"].get("created_at", ""), reverse=True)
    if not rows:
        print("no lessons yet in %s" % display_path(lessons_dir()))
    for _, entry in rows:
        print(summary_line(entry))
    return 0


def _cmd_show(args):
    path = find_entry(args.task_id)
    if path is None:
        raise EntryError(["%s: no entry with this task id in %s" % (args.task_id, display_path(lessons_dir()))])
    sys.stdout.write(render_text(load_json(path)))
    return 0


def _cmd_home(args):
    ensure_store()
    tmp_dir().mkdir(parents=True, exist_ok=True)
    print("store: %s" % store_dir())
    print("tmp:   %s" % tmp_dir())
    return 0


def build_parser():
    parser = argparse.ArgumentParser(prog="store.py", description="Claude FOMO local store.")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("save", help="validate, upsert, render the HTML, print the saved paths")
    p.add_argument("entry")
    p.set_defaults(func=_cmd_save)

    p = sub.add_parser("validate", help="validate only")
    p.add_argument("entry")
    p.add_argument("--stored", action="store_true", help="skip per-run count limits (for merged entries)")
    p.set_defaults(func=_cmd_validate)

    p = sub.add_parser("list", help="one line per lesson")
    p.set_defaults(func=_cmd_list)

    p = sub.add_parser("show", help="print the lesson as plain text")
    p.add_argument("task_id")
    p.set_defaults(func=_cmd_show)

    p = sub.add_parser("interview-add", help="append interview items to a saved entry")
    p.add_argument("task_id")
    p.add_argument("items", help="JSON file: a list of 1 to 5 interview items")
    p.set_defaults(func=_cmd_interview_add)

    p = sub.add_parser("derive-add", help="append derive results to a saved entry")
    p.add_argument("task_id")
    p.add_argument("items", help="JSON file: a list of 1 to 5 derive items")
    p.set_defaults(func=_cmd_derive_add)

    p = sub.add_parser("derive-list", help="decisions not yet derived, as JSON")
    p.set_defaults(func=_cmd_derive_list)

    p = sub.add_parser("home", help="print the store folder and the temp dir for drafts")
    p.set_defaults(func=_cmd_home)
    return parser


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except EntryError as e:
        print("error:", file=sys.stderr)
        for message in e.errors:
            print("  - " + message, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
