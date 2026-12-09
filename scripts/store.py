#!/usr/bin/env python3
"""Learning Log store: validate, save, list and render entries.

Standard library only, Python 3.9+. The entry shape is defined in
schema/entry.schema.json; the validation below mirrors it by hand and must be
kept in sync with it.

Everything lives in <project root>/.learning-log/, which ignores itself in git.
The project root is the first folder above the current directory that holds
.git, otherwise the current directory. LEARNING_LOG_HOME (tests only) names
the store folder itself.

    store.py save <entry.json>      validate, upsert, render, print the saved paths
    store.py validate <entry.json>  validate only, exit 1 with clear errors
    store.py list                   one line per lesson: date, id, title, re-read date
    store.py show <task-id>         print the lesson as plain text
    store.py interview-add <task-id> <items.json>  append interview items to a saved entry
    store.py home                   print the store folder and the temp dir for drafts
"""

import argparse
import copy
import datetime as dt
import json
import os
import re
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
# Items per interview-add call. A stored entry has no limit.
INTERVIEW_ADD_LIMITS = (1, 5)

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


STORE_NAME = ".learning-log"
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
    return Path.cwd().resolve() if os.environ.get("LEARNING_LOG_HOME") else project_root()


def store_dir():
    override = os.environ.get("LEARNING_LOG_HOME")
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
    return base.with_suffix(".json"), base.with_suffix(".md")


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
    json_path, md_path = entry_paths(task["id"])
    existing_path = find_entry(task["id"])

    notes = []
    if "review" in incoming:
        notes.append("note: ignored the review block; review dates are managed by store.py")

    if existing_path is None:
        entry, added = _new_entry(incoming, now)
        status = "new"
    else:
        json_path, md_path = existing_path, existing_path.with_suffix(".md")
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
    markdown = render_markdown(entry)
    if not md_path.exists() or md_path.read_text(encoding="utf-8") != markdown:
        _write_atomic(md_path, markdown)

    if _is_inside(src, tmp_dir()):
        src.unlink()

    return {"status": status, "id": entry["task"]["id"], "json": json_path, "md": md_path,
            "added": added, "notes": notes, "warnings": path_warnings(incoming, path_root())}


def add_interview(task_id, src, now=None):
    """Append the interview items in the JSON list at src to the saved entry task_id.

    Items whose question is already stored are skipped; stored items are never changed.
    Returns a dict with status ("updated" or "unchanged"), the saved paths and the
    added and skipped counts.
    """
    src = Path(src)
    items = load_entry_file(src)
    if not isinstance(items, list):
        raise EntryError(["%s: expected a JSON list of interview items" % src])
    low, high = INTERVIEW_ADD_LIMITS
    if not low <= len(items) <= high:
        raise EntryError(["interview: expected %d to %d items, got %d" % (low, high, len(items))])
    errors = []
    for i, item in enumerate(items):
        _check_interview_item(item, "interview[%d]" % i, errors)
    errors.extend(scan_secrets(items, "interview"))
    if errors:
        raise EntryError(errors)

    ensure_store()
    json_path = find_entry(task_id)
    if json_path is None:
        raise EntryError(["%s: no entry with this task id in %s; save the lesson first"
                          % (task_id, display_path(lessons_dir()))])
    md_path = json_path.with_suffix(".md")
    entry = load_json(json_path)

    now = now or dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    items = [dict(item, answered_at=item.get("answered_at") or now.isoformat()) for item in items]
    stored = entry.get("interview", [])
    combined = _append_new(stored, items, "question")
    added = len(combined) - len(stored)

    if added:
        entry = copy.deepcopy(entry)
        entry["interview"] = combined
        entry["task"]["updated_at"] = now.isoformat()
        entry = canonical(entry)
        stored_errors = validate_entry(entry, mode="stored")
        if stored_errors:
            raise EntryError(["merged entry is invalid: " + e for e in stored_errors])
        _write_atomic(json_path, json.dumps(entry, indent=2, ensure_ascii=False) + "\n")
    markdown = render_markdown(entry)
    if not md_path.exists() or md_path.read_text(encoding="utf-8") != markdown:
        _write_atomic(md_path, markdown)

    if _is_inside(src, tmp_dir()):
        src.unlink()

    return {"status": "updated" if added else "unchanged", "id": entry["task"]["id"], "json": json_path,
            "md": md_path, "added": added, "skipped": len(items) - added,
            "warnings": path_warnings(items, path_root(), "interview")}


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


# ---------------------------------------------------------------- markdown

FENCE_LANGUAGES = {
    ".py": "python", ".php": "php", ".js": "javascript", ".jsx": "jsx", ".ts": "typescript",
    ".tsx": "tsx", ".go": "go", ".rb": "ruby", ".java": "java", ".kt": "kotlin", ".rs": "rust",
    ".cs": "csharp", ".swift": "swift", ".sql": "sql", ".sh": "bash", ".c": "c", ".cpp": "cpp",
    ".ex": "elixir", ".dart": "dart", ".scala": "scala", ".vue": "vue", ".yml": "yaml", ".yaml": "yaml",
}


def render_markdown(entry):
    task = entry["task"]
    lines = ["# " + task["title"], ""]

    lines.append("- **Task:** `%s`" % task["id"])
    lines.append("- **Project:** " + task["project"])
    if task.get("repo"):
        lines.append("- **Repo:** " + task["repo"])
    if task.get("branch"):
        lines.append("- **Branch:** `%s`" % task["branch"])
    lines.append("- **Stack:** " + ", ".join(task["stack"]))
    lines.append("- **Layers:** " + ", ".join(layer.replace("_", " ") for layer in task["layers"]))
    lines.append("- **Risk:** " + task["risk"])
    logged = parse_datetime(task["created_at"]).date().isoformat() if task.get("created_at") else None
    if logged:
        lines.append("- **Logged:** " + logged)
    if entry.get("review"):
        lines.append("- **Review due:** " + entry["review"]["due"])
    lines.append("")

    for heading, key in (("How it works", "how_it_works"),
                         ("What surprised me", "surprised_me"),
                         ("What could bite again", "would_bite_again")):
        lines += ["## " + heading, "", task[key], ""]

    if entry["decisions"]:
        lines += ["## Decisions", ""]
        for i, d in enumerate(entry["decisions"], 1):
            lines.append("### %d. %s" % (i, d["title"]))
            lines.append("")
            lines.append("*%s, %s*" % (d["kind"], "reversible" if d["reversible"] else "hard to reverse"))
            lines.append("")
            lines.append("- **Chose:** " + d["chosen"])
            lines.append("- **Rejected:**")
            lines += ["  - " + alt for alt in d["rejected"]]
            lines.append("- **Why:** " + d["why"])
            if d.get("impact"):
                lines.append("- **Impact:** " + d["impact"])
            lines.append("- **Files:** " + ", ".join("`%s`" % f for f in d["files"]))
            lines.append("")

    lines += ["## Questions", ""]
    for q in entry["questions"]:
        lines.append("- **I asked:** " + q["asked"])
        lines.append("- **I should have asked:** " + q["should_have_asked"])
        lines.append("- **How I drove it (%d/5):** %s" % (q["rating"], q["feedback"]))
        lines.append("")

    lines += ["## Quiz", ""]
    for i, item in enumerate(entry["quiz"], 1):
        lines.append("**%d. %s.** %s" % (i, item["type"].capitalize(), item["question"]))
        lines.append("")
        lines.append("<details><summary>Answer</summary>")
        lines.append("")
        lines.append(item["answer"])
        lines.append("")
        lines.append("Proof: `%s`" % item["file"])
        lines.append("")
        lines.append("</details>")
        lines.append("")

    if entry.get("interview"):
        lines += ["## Interview", ""]
        for i, item in enumerate(entry["interview"], 1):
            lines += ["**%d. %s asks:** %s" % (i, ASKER_LABELS[item["asker"]], item["question"]), ""]
            if item["verdict"] != "skipped":
                lines.append("- **Verdict:** " + item["verdict"])
                lines.append("- **My answer:** " + (item["my_answer"] or "I didn't know."))
                lines.append("- **Feedback:** " + item["feedback"])
            lines.append("- **Answer:** %s (`%s`)" % (item["answer"], item["file"]))
            lines.append("- **Say it:** " + item["say_it"])
            lines.append("")

    code = entry.get("code")
    if code:
        lines += ["## Code", "", "`%s`" % code["file"], ""]
        if code.get("note"):
            lines += [code["note"], ""]
        language = FENCE_LANGUAGES.get(os.path.splitext(code["file"])[1].lower(), "")
        for label, key in (("Before", "before"), ("After", "after")):
            fence = _fence_for(code[key])
            lines += ["**%s**" % label, "", fence + language, code[key], fence, ""]

    return "\n".join(lines).rstrip("\n") + "\n"


def _fence_for(text):
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    return "`" * max(3, longest + 1)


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
    print("json: %s" % result["json"])
    print("md:   %s" % result["md"])
    return 0


def _cmd_interview_add(args):
    result = add_interview(args.task_id, args.items)
    if result["added"]:
        detail = "interview: +%d, %s skipped" % (result["added"], _plural(result["skipped"], "duplicate"))
    else:
        detail = "interview: unchanged"
    for warning in result["warnings"]:
        print(warning)
    print("saved %s (%s)" % (result["id"], detail))
    print("json: %s" % result["json"])
    print("md:   %s" % result["md"])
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
    md_path = path.with_suffix(".md")
    sys.stdout.write(md_path.read_text(encoding="utf-8") if md_path.exists() else render_markdown(load_json(path)))
    return 0


def _cmd_home(args):
    ensure_store()
    tmp_dir().mkdir(parents=True, exist_ok=True)
    print("store: %s" % store_dir())
    print("tmp:   %s" % tmp_dir())
    return 0


def build_parser():
    parser = argparse.ArgumentParser(prog="store.py", description="Learning Log local store.")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("save", help="validate, upsert, render .md, print the saved paths")
    p.add_argument("entry")
    p.set_defaults(func=_cmd_save)

    p = sub.add_parser("validate", help="validate only")
    p.add_argument("entry")
    p.add_argument("--stored", action="store_true", help="skip per-run count limits (for merged entries)")
    p.set_defaults(func=_cmd_validate)

    p = sub.add_parser("list", help="one line per lesson")
    p.set_defaults(func=_cmd_list)

    p = sub.add_parser("show", help="print the rendered Markdown")
    p.add_argument("task_id")
    p.set_defaults(func=_cmd_show)

    p = sub.add_parser("interview-add", help="append interview items to a saved entry")
    p.add_argument("task_id")
    p.add_argument("items", help="JSON file: a list of 1 to 5 interview items")
    p.set_defaults(func=_cmd_interview_add)

    p = sub.add_parser("home", help="print the storage root and the temp dir for drafts")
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
