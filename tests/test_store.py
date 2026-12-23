import copy
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
STORE = ROOT / "scripts" / "store.py"
EXAMPLE = ROOT / "examples" / "entry.example.json"
sys.path.insert(0, str(STORE.parent))

import store  # noqa: E402

NOW = dt.datetime(2026, 10, 21, 9, 30, tzinfo=dt.timezone.utc)


def example():
    with open(EXAMPLE, encoding="utf-8") as f:
        return json.load(f)


class StoreTestCase(unittest.TestCase):
    def setUp(self):
        self._home = tempfile.TemporaryDirectory()
        self.home = Path(self._home.name)
        patcher = mock.patch.dict(os.environ, {"CLAUDE_FOMO_HOME": str(self.home)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self._home.cleanup)
        self._drafts = tempfile.TemporaryDirectory()
        self.addCleanup(self._drafts.cleanup)
        self.drafts = Path(self._drafts.name)

    def write_draft(self, entry, name="entry.json", folder=None):
        path = (folder or self.drafts) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(entry), encoding="utf-8")
        return path

    def save(self, entry, **kwargs):
        return store.save(self.write_draft(entry), now=kwargs.get("now", NOW))

    def stored(self, task_id="LOY-214"):
        json_path, _ = store.entry_paths(task_id)
        return json.loads(json_path.read_text(encoding="utf-8"))

    def run_cli(self, *args, cwd=None):
        env = dict(os.environ, CLAUDE_FOMO_HOME=str(self.home))
        return subprocess.run([sys.executable, str(STORE)] + list(args), capture_output=True,
                              text=True, encoding="utf-8", env=env, cwd=cwd)


class SaveAndRenderTests(StoreTestCase):
    def test_example_is_valid(self):
        self.assertEqual(store.validate_entry(example()), [])

    def test_valid_entry_saves_and_renders(self):
        result = self.save(example())

        self.assertEqual(result["status"], "new")
        self.assertEqual(result["json"], self.home / "lessons" / "LOY-214.json")
        self.assertEqual(result["html"], self.home / "lessons" / "LOY-214.html")
        entry = self.stored()
        self.assertEqual(entry["task"]["created_at"], "2026-10-14T16:20:00+00:00")
        self.assertEqual(entry["review"], {"due": "2026-10-17", "interval_days": 3,
                                           "last_reviewed": None, "times_reviewed": 0})
        page = result["html"].read_text(encoding="utf-8")
        self.assertIn("<h1", page)
        self.assertIn("Take loyalty points back when an order is refunded</h1>", page)
        self.assertIn('id="quiz"', page)
        self.assertIn("<summary>Show answer</summary>", page)
        self.assertIn("app/Tiers/TierCalculator.php", page)
        self.assertIn('<pre tabindex="0"><code>', page)
        self.assertIn("github.com/acme/loyalty-api", page)
        self.assertIn("feature/LOY-214-refund-points", page)

    def test_entry_without_repo_shows_branch_only(self):
        entry = example()
        entry["task"]["repo"] = None
        page = self.save(entry)["html"].read_text(encoding="utf-8")
        self.assertNotIn("github.com/acme/loyalty-api", page)
        self.assertIn("feature/LOY-214-refund-points", page)

    def test_new_entry_without_created_at_is_due_three_days_from_now(self):
        entry = example()
        del entry["task"]["created_at"]
        self.save(entry)

        saved = self.stored()
        self.assertEqual(saved["task"]["created_at"], NOW.isoformat())
        self.assertEqual(saved["task"]["updated_at"], NOW.isoformat())
        self.assertEqual(saved["review"]["due"], "2026-10-24")

    def test_incoming_review_is_ignored(self):
        entry = example()
        entry["review"] = {"due": "2020-01-01", "interval_days": 60, "last_reviewed": None, "times_reviewed": 9}
        result = self.save(entry)

        self.assertEqual(self.stored()["review"]["due"], "2026-10-17")
        self.assertTrue(result["notes"])

    def test_draft_in_tmp_is_removed_after_save(self):
        draft = self.write_draft(example(), folder=self.home / "tmp")
        store.save(draft, now=NOW)
        self.assertFalse(draft.exists())

    def test_draft_outside_tmp_is_kept(self):
        draft = self.write_draft(example())
        store.save(draft, now=NOW)
        self.assertTrue(draft.exists())


class ValidationTests(StoreTestCase):
    def assertError(self, entry, *fragments):
        errors = store.validate_entry(entry)
        joined = "\n".join(errors)
        for fragment in fragments:
            self.assertIn(fragment, joined)
        return errors

    def test_bad_enum_names_field_and_allowed_values(self):
        entry = example()
        entry["task"]["layers"] = ["business_logic", "frontend"]
        self.assertError(entry, "task.layers[1]", '"frontend" is not one of business_logic, code, architecture, stack')

    def test_missing_field(self):
        entry = example()
        del entry["task"]["risk"]
        self.assertError(entry, "task.risk: required field is missing")

    def test_unknown_field(self):
        entry = example()
        entry["decisions"][0]["owner"] = "me"
        self.assertError(entry, "decisions[0].owner: unknown field")

    def test_too_many_quiz_items(self):
        entry = example()
        entry["quiz"] = entry["quiz"] + entry["quiz"][:2]
        self.assertError(entry, "quiz: expected at most 5 items, got 6")

    def test_decision_needs_a_rejected_alternative(self):
        entry = example()
        entry["decisions"][0]["rejected"] = []
        self.assertError(entry, "decisions[0].rejected: expected at least 1 item")

    def test_rating_range_and_bad_id(self):
        entry = example()
        entry["questions"][0]["rating"] = 6
        entry["task"]["id"] = "#42"
        self.assertError(entry, "questions[0].rating: expected a whole number from 1 to 5", "task.id")

    def test_code_snippet_line_limit(self):
        entry = example()
        entry["code"]["after"] = "\n".join("line %d" % i for i in range(11))
        self.assertError(entry, "code.after: expected at most 10 lines, got 11")

    def test_example_interview_is_valid(self):
        entry = example()
        self.assertEqual(len(entry["interview"]), 3)
        self.assertEqual(store.validate_entry(entry), [])

    def test_entry_without_interview_is_still_valid(self):
        entry = example()
        del entry["interview"]
        self.assertEqual(store.validate_entry(entry), [])

    def test_interview_enums_and_skipped_rules(self):
        entry = example()
        entry["interview"][0]["asker"] = "cto"
        entry["interview"][1]["feedback"] = None
        entry["interview"][2]["feedback"] = "Should be null"
        self.assertError(entry, 'interview[0].asker: "cto" is not one of senior, pm, customer',
                         "interview[1].feedback: required unless the verdict is skipped",
                         "interview[2].feedback: must be null when the verdict is skipped")

    def test_interview_length_limits(self):
        entry = example()
        entry["interview"][0]["say_it"] = "x" * 301
        self.assertError(entry, "interview[0].say_it")

    def test_invalid_entry_is_not_saved(self):
        entry = example()
        entry["task"]["risk"] = "extreme"
        with self.assertRaises(store.EntryError) as ctx:
            self.save(entry)
        self.assertIn("task.risk", str(ctx.exception))
        self.assertFalse((self.home / "lessons").exists())

    def test_invalid_json_reports_line(self):
        draft = self.drafts / "broken.json"
        draft.write_text('{"task": {\n  "id": "x",\n}', encoding="utf-8")
        with self.assertRaises(store.EntryError) as ctx:
            store.save(draft)
        self.assertIn("not valid JSON (line 2", str(ctx.exception))


class ReadOrderAndDeriveTests(StoreTestCase):
    def test_example_read_order_and_derive_are_valid(self):
        entry = example()
        self.assertIn("read_order", entry["task"])
        self.assertIn("derive", entry)
        self.assertEqual(store.validate_entry(entry), [])

    def test_read_order_limits(self):
        entry = example()
        entry["task"]["read_order"] = [{"where": "a.php", "role": "x"}] * 6
        self.assertIn("task.read_order", "\n".join(store.validate_entry(entry)))
        entry["task"]["read_order"] = [{"where": "a.php", "role": "x" * 121}]
        self.assertIn("task.read_order[0].role", "\n".join(store.validate_entry(entry)))

    def test_derive_result_enum(self):
        entry = example()
        entry["derive"][0]["result"] = "solved"
        self.assertIn("found, hinted, told", "\n".join(store.validate_entry(entry)))

    def test_entry_without_read_order_or_derive_is_valid(self):
        entry = example()
        del entry["task"]["read_order"]
        del entry["derive"]
        self.assertEqual(store.validate_entry(entry), [])

    def test_full_save_keeps_derive(self):
        self.save(example())
        again = example()
        del again["derive"]
        self.save(again)
        self.assertEqual(len(self.stored()["derive"]), 2)


EXAMPLE_PATHS = (
    "app/Http/Controllers/StripeWebhookController.php",
    "app/Points/PointsBalance.php",
    "app/Points/RefundOrderPoints.php",
    "app/Tiers/TierCalculator.php",
    "database/migrations/2026_10_14_120000_add_refund_columns_to_points_ledger.php",
)


class PathWarningTests(StoreTestCase):
    def setUp(self):
        super().setUp()
        self._project = tempfile.TemporaryDirectory()
        self.addCleanup(self._project.cleanup)
        self.project = Path(self._project.name)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.project)

    def make(self, *paths):
        for rel in paths:
            path = self.project / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x", encoding="utf-8")

    def test_missing_paths_warn_but_save(self):
        self.make("app/Points/RefundOrderPoints.php")
        result = self.save(example())
        self.assertTrue(any("no such file in the project: app/Tiers/TierCalculator.php" in w
                            for w in result["warnings"]), result["warnings"])
        self.assertTrue(result["json"].exists())

    def test_symbol_is_stripped_before_check(self):
        self.make(*EXAMPLE_PATHS)
        result = self.save(example())
        self.assertFalse(any("read_order" in w for w in result["warnings"]), result["warnings"])

    def test_all_paths_present_no_warnings(self):
        self.make(*EXAMPLE_PATHS)
        self.assertEqual(self.save(example())["warnings"], [])

    def test_interview_add_warns_too(self):
        self.make(*EXAMPLE_PATHS)
        entry = example()
        del entry["interview"]
        self.save(entry)
        item = dict(example()["interview"][0], file="app/Missing.php")
        result = store.add_interview("LOY-214", self.write_draft([item], "i.json"), now=NOW)
        self.assertEqual(result["warnings"],
                         ["warning: interview[0].file: no such file in the project: app/Missing.php"])

    def test_cli_prints_warning_and_exits_zero(self):
        result = self.run_cli("save", str(EXAMPLE), cwd=str(self.project))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("warning:", result.stdout)


class SecretTests(StoreTestCase):
    # Built at runtime so no secret-shaped literal sits in the repo.
    SECRETS = {
        "API secret key": "sk-ant-api03-" + "Ab1" * 12,
        "AWS access key": "AKIA" + "ABCDEFGHIJ234567",
        "GitHub token": "ghp_" + "a1B2" * 9,
        "private key": "-----BEGIN RSA " + "PRIVATE KEY-----",
        "password in a URL": "postgres://app:" + "hunter2hunter2" + "@db.internal/loyalty",
        "credential value": "STRIPE_SECRET" + "=" + "whsec9f8e7d6c5b4a",
    }

    def test_entry_with_secret_is_rejected_without_echoing_it(self):
        for name, secret in self.SECRETS.items():
            with self.subTest(name):
                entry = example()
                entry["task"]["how_it_works"] = "Config used " + secret + " for the call."
                with self.assertRaises(store.EntryError) as ctx:
                    self.save(entry)
                message = str(ctx.exception)
                self.assertIn("task.how_it_works", message)
                self.assertIn(name, message)
                self.assertNotIn(secret, message)
                self.assertFalse((self.home / "lessons").exists())

    def test_secret_in_code_snippet_is_rejected(self):
        entry = example()
        entry["code"]["after"] = "client = Client('" + self.SECRETS["API secret key"] + "')"
        self.assertIn("code.after", "\n".join(store.validate_entry(entry)))

    def test_ordinary_words_are_not_flagged(self):
        entry = example()
        entry["task"]["surprised_me"] = ("The task-risk score and password reset tokens are unrelated; "
                                         "config.password = settings.DB_PASSWORD reads it from the env.")
        self.assertEqual(store.validate_entry(entry), [])


class UpsertTests(StoreTestCase):
    def test_saving_same_task_twice_changes_nothing(self):
        first = self.save(example())
        json_before = first["json"].read_bytes()
        html_before = first["html"].read_bytes()

        second = self.save(example(), now=NOW + dt.timedelta(days=1))

        self.assertEqual(second["status"], "unchanged")
        self.assertEqual(second["added"], {"decisions": 0, "questions": 0, "quiz": 0})
        self.assertEqual(first["json"].read_bytes(), json_before)
        self.assertEqual(first["html"].read_bytes(), html_before)
        entry = self.stored()
        self.assertEqual(len(entry["decisions"]), 4)
        self.assertEqual(len(entry["questions"]), 2)
        self.assertEqual(len(entry["quiz"]), 4)

    def test_resave_skips_existing_items_and_appends_new_ones(self):
        self.save(example())
        later = example()
        later["task"]["title"] = "Reverse loyalty points on full and partial refunds"
        later["decisions"] = later["decisions"][:1]
        later["decisions"][0]["title"] = "  reverse points with a LEDGER row,   not by editing the balance "
        later["decisions"].append({
            "title": "Round partial reversals down",
            "chosen": "intdiv() so a member never loses a fractional point they didn't earn.",
            "rejected": ["Round to nearest"],
            "why": "Rounding up could take back more points than the refund is worth.",
            "kind": "product",
            "reversible": True,
            "files": ["app/Points/RefundOrderPoints.php"],
        })
        later["questions"] = later["questions"][:1]
        later["quiz"] = later["quiz"][:3]
        del later["task"]["created_at"]

        result = self.save(later, now=NOW + dt.timedelta(days=2))

        self.assertEqual(result["status"], "updated")
        self.assertEqual(result["added"], {"decisions": 1, "questions": 0, "quiz": 0})
        entry = self.stored()
        self.assertEqual(entry["task"]["title"], "Reverse loyalty points on full and partial refunds")
        self.assertEqual(entry["task"]["created_at"], "2026-10-14T16:20:00+00:00")
        self.assertEqual(entry["task"]["updated_at"], (NOW + dt.timedelta(days=2)).isoformat())
        self.assertEqual([d["title"] for d in entry["decisions"]][-1], "Round partial reversals down")
        self.assertEqual(len(entry["decisions"]), 5)
        self.assertEqual(len(entry["questions"]), 2)
        self.assertEqual(len(entry["quiz"]), 4)
        self.assertEqual(entry["review"]["due"], "2026-10-17")

    def test_duplicates_within_one_entry_are_dropped(self):
        entry = example()
        entry["quiz"].append(copy.deepcopy(entry["quiz"][0]))
        self.save(entry)
        self.assertEqual(len(self.stored()["quiz"]), 4)

    def test_merged_entry_can_grow_past_per_run_limits(self):
        self.save(example())
        for n in range(3):
            more = example()
            more["decisions"] = [dict(more["decisions"][0], title="Extra decision %d" % n)]
            self.save(more)
        entry = self.stored()
        self.assertEqual(len(entry["decisions"]), 7)
        self.assertEqual(store.validate_entry(entry, mode="stored"), [])
        self.assertIn("decisions: expected at most 4 items", "\n".join(store.validate_entry(entry)))


class CliTests(StoreTestCase):
    def test_save_then_show_list(self):
        saved = self.run_cli("save", str(EXAMPLE))
        self.assertEqual(saved.returncode, 0, saved.stderr)
        self.assertIn("saved LOY-214 (new: +4 decisions, +2 questions, +4 quiz)", saved.stdout)

        one_more = example()
        one_more["questions"] = [dict(one_more["questions"][0], asked="One more request")]
        updated = self.run_cli("save", str(self.write_draft(one_more)))
        self.assertIn("saved LOY-214 (updated: +0 decisions, +1 question, +0 quiz)", updated.stdout)
        self.assertIn("open: ", saved.stdout)
        self.assertIn("LOY-214.html", saved.stdout)
        self.assertIn("index: ", saved.stdout)

        again = self.run_cli("save", str(EXAMPLE))
        self.assertIn("saved LOY-214 (unchanged)", again.stdout)

        shown = self.run_cli("show", "LOY-214")
        self.assertIn("Take loyalty points back", shown.stdout)

        listed = self.run_cli("list")
        self.assertIn("LOY-214", listed.stdout)
        self.assertIn("re-read 2026-10-17", listed.stdout)

    def test_validate_exits_nonzero_with_errors(self):
        entry = example()
        entry["quiz"][0]["type"] = "guess"
        result = self.run_cli("validate", str(self.write_draft(entry)))
        self.assertEqual(result.returncode, 1)
        self.assertIn('quiz[0].type: "guess" is not one of predict, why, where, trap', result.stderr)

    def test_show_unknown_id(self):
        result = self.run_cli("show", "NOPE-1")
        self.assertEqual(result.returncode, 1)
        self.assertIn("no entry with this task id", result.stderr)

    def test_home_creates_tmp(self):
        result = self.run_cli("home")
        self.assertEqual(result.returncode, 0)
        self.assertIn("store: " + str(self.home), result.stdout)
        self.assertIn("tmp:   " + str(self.home / "tmp"), result.stdout)
        self.assertTrue((self.home / "tmp").is_dir())


class RootTests(StoreTestCase):
    def setUp(self):
        super().setUp()
        self._tree = tempfile.TemporaryDirectory()
        self.addCleanup(self._tree.cleanup)
        self.tree = Path(self._tree.name).resolve()

    def test_root_walks_up_to_git_folder(self):
        (self.tree / ".git").mkdir()
        start = self.tree / "a" / "b"
        start.mkdir(parents=True)
        self.assertEqual(store.project_root(start), self.tree)

    def test_root_accepts_git_file(self):
        worktree = self.tree / "wt"
        (worktree / "src").mkdir(parents=True)
        (worktree / ".git").write_text("gitdir: x\n", encoding="utf-8")
        self.assertEqual(store.project_root(worktree / "src"), worktree)

    def test_root_without_git_is_start(self):
        start = self.tree / "plain"
        start.mkdir()
        if any((parent / ".git").exists() for parent in self.tree.parents):
            self.skipTest("an ancestor of the temp dir is a git repo")
        self.assertEqual(store.project_root(start), start)

    def test_home_env_is_the_store(self):
        self.assertEqual(store.store_dir(), self.home)
        self.assertEqual(store.lessons_dir(), self.home / "lessons")
        self.assertEqual(store.tmp_dir(), self.home / "tmp")

    def test_first_save_writes_gitignore(self):
        self.save(example())
        self.assertEqual((self.home / ".gitignore").read_text(encoding="utf-8"), "*\n")

    def test_deleted_gitignore_is_restored_on_next_write(self):
        self.save(example())
        (self.home / ".gitignore").unlink()
        self.save(example())
        self.assertEqual((self.home / ".gitignore").read_text(encoding="utf-8"), "*\n")


def entry_no_interview():
    entry = example()
    del entry["interview"]
    return entry


def interview_items():
    return copy.deepcopy(example()["interview"])


class InterviewTests(StoreTestCase):
    def add(self, items, name="items.json", folder=None, task_id="LOY-214"):
        return store.add_interview(task_id, self.write_draft(items, name, folder), now=NOW)

    def test_add_appends_and_skips_duplicates(self):
        self.save(entry_no_interview())
        result = self.add(interview_items()[:2], "i1.json")
        self.assertEqual((result["status"], result["added"], result["skipped"]), ("updated", 2, 0))
        result = store.add_interview("loy-214", self.write_draft(interview_items(), "i2.json"), now=NOW)
        self.assertEqual((result["added"], result["skipped"]), (1, 2))
        self.assertEqual([i["verdict"] for i in self.stored()["interview"]], ["solid", "missed", "skipped"])

    def test_add_never_overwrites_an_existing_item(self):
        self.save(entry_no_interview())
        self.add(interview_items()[:1], "i1.json")
        changed = interview_items()[:1]
        changed[0]["verdict"] = "missed"
        result = self.add(changed, "i2.json")
        self.assertEqual((result["status"], result["added"]), ("unchanged", 0))
        self.assertEqual(self.stored()["interview"][0]["verdict"], "solid")

    def test_add_sets_answered_at_when_missing(self):
        self.save(entry_no_interview())
        item = interview_items()[0]
        del item["answered_at"]
        self.add([item])
        self.assertEqual(self.stored()["interview"][0]["answered_at"], NOW.isoformat())

    def test_add_bumps_updated_at(self):
        self.save(entry_no_interview(), now=NOW)
        later = NOW + dt.timedelta(hours=1)
        store.add_interview("LOY-214", self.write_draft(interview_items()[:1]), now=later)
        self.assertEqual(self.stored()["task"]["updated_at"], later.isoformat())

    def test_add_without_entry_fails(self):
        with self.assertRaises(store.EntryError) as ctx:
            self.add(interview_items()[:1], task_id="NOPE-1")
        self.assertIn("save the lesson first", str(ctx.exception))

    def test_add_rejects_empty_list_and_too_many(self):
        self.save(entry_no_interview())
        for bad in ([], interview_items() * 2, {"question": "not a list"}):
            with self.subTest(bad=type(bad).__name__ + str(len(bad))):
                with self.assertRaises(store.EntryError):
                    self.add(bad)
        self.assertNotIn("interview", self.stored())

    def test_invalid_item_is_not_saved_and_draft_kept(self):
        self.save(entry_no_interview())
        item = interview_items()[0]
        item["asker"] = "cto"
        path = self.write_draft([item], "i.json", store.tmp_dir())
        with self.assertRaises(store.EntryError) as ctx:
            store.add_interview("LOY-214", path, now=NOW)
        self.assertIn("interview[0].asker", str(ctx.exception))
        self.assertTrue(path.exists())
        self.assertNotIn("interview", self.stored())

    def test_secret_in_my_answer_is_rejected_without_echoing_it(self):
        self.save(entry_no_interview())
        secret = "sk_live_" + "a" * 24
        item = interview_items()[0]
        item["my_answer"] = "I called Stripe with " + secret
        with self.assertRaises(store.EntryError) as ctx:
            self.add([item])
        message = str(ctx.exception)
        self.assertIn("interview[0].my_answer", message)
        self.assertNotIn(secret, message)
        self.assertNotIn("interview", self.stored())

    def test_full_save_keeps_interview(self):
        self.save(entry_no_interview())
        self.add(interview_items())
        entry = entry_no_interview()
        entry["quiz"][0]["question"] = "A new quiz question?"
        self.save(entry)
        self.assertEqual(len(self.stored()["interview"]), 3)

    def test_draft_in_tmp_is_removed(self):
        self.save(entry_no_interview())
        path = self.write_draft(interview_items()[:1], "i.json", store.tmp_dir())
        store.add_interview("LOY-214", path, now=NOW)
        self.assertFalse(path.exists())

    def test_html_renders_interview(self):
        page = self.save(example())["html"].read_text(encoding="utf-8")
        self.assertIn('id="interview"', page)
        self.assertLess(page.index('id="interview"'), page.index('id="quiz"'))
        self.assertIn("Senior asks:", page)
        self.assertIn('class="verdict solid"', page)
        self.assertIn("I didn&#x27;t know.", page)
        self.assertIn("Customer asks:", page)
        self.assertIn("Yes, you keep Gold for now.", page)
        skipped = page[page.index("Customer asks:"):page.index('id="derived"')]
        self.assertNotIn("My answer", skipped)
        self.assertNotIn("Feedback", skipped)

    def test_html_without_interview_has_no_section(self):
        page = self.save(entry_no_interview())["html"].read_text(encoding="utf-8")
        self.assertNotIn('id="interview"', page)

    def test_add_rerenders_html(self):
        result = self.save(entry_no_interview())
        self.add(interview_items()[:1])
        self.assertIn('id="interview"', result["html"].read_text(encoding="utf-8"))

    def test_cli_interview_add(self):
        self.save(entry_no_interview())
        result = self.run_cli("interview-add", "LOY-214", str(self.write_draft(interview_items())))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("saved LOY-214 (interview: +3, 0 duplicates skipped)", result.stdout)
        result = self.run_cli("interview-add", "LOY-214", str(self.write_draft(interview_items())))
        self.assertIn("saved LOY-214 (interview: unchanged)", result.stdout)


SECTION_IDS = ("how", "read-order", "surprised", "bite", "decisions", "questions",
               "quiz", "interview", "derived", "code")


class HtmlTests(StoreTestCase):
    def page(self, entry):
        return self.save(entry)["html"].read_text(encoding="utf-8")

    def test_page_has_every_section(self):
        page = self.page(example())
        for section in SECTION_IDS:
            self.assertIn('id="%s"' % section, page)
        self.assertIn('<meta charset="utf-8">', page)
        self.assertIn('href="../style.css"', page)
        self.assertIn('href="../index.html"', page)

    def test_quiz_answers_are_hidden(self):
        page = self.page(example())
        quiz = page[page.index('id="quiz"'):]
        self.assertEqual(quiz.count("<details>"), len(example()["quiz"]))

    def test_values_are_escaped(self):
        entry = example()
        entry["task"]["how_it_works"] = "<script>alert(1)</script> & \"q\""
        entry["code"]["after"] = "<b>x</b>"
        entry["interview"][0]["my_answer"] = "<img src=x>"
        page = self.page(entry)
        self.assertNotIn("<script>", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertNotIn("<b>x</b>", page)
        self.assertNotIn("<img src=x>", page)
        self.assertIn("&amp;", page)

    def test_arabic_text_survives(self):
        entry = example()
        entry["task"]["how_it_works"] = "النقاط تُسترد عند الإلغاء"
        page = self.page(entry)
        self.assertIn("النقاط تُسترد عند الإلغاء", page)
        self.assertIn('dir="auto"', page)

    def test_old_entry_without_new_sections_renders(self):
        entry = example()
        for key in ("interview", "derive", "code"):
            del entry[key]
        del entry["task"]["read_order"]
        page = store.render_html(entry)
        for section in ("read-order", "derived", "interview", "code"):
            self.assertNotIn('id="%s"' % section, page)

    def test_skipped_interview_answer_is_hidden(self):
        page = self.page(example())
        skipped = example()["interview"][2]
        question_at = page.index(skipped["question"].replace("'", "&#x27;"))
        self.assertLess(page.index("<details>", question_at), page.index(skipped["answer"][:40], question_at))

    def test_derived_results_are_labelled(self):
        page = self.page(example())
        derived = page[page.index('id="derived"'):]
        self.assertIn("found it myself", derived)
        self.assertIn("needed hints", derived)
        self.assertIn("processed_webhooks", derived)

    def test_style_and_version_written(self):
        self.save(example())
        css = (self.home / "style.css").read_text(encoding="utf-8")
        self.assertIn("prefers-color-scheme: dark", css)
        self.assertNotIn("@import", css)
        urls = re.findall(r"url\(([^)]*)\)", css)
        self.assertEqual(len(urls), 4)
        for url in urls:
            self.assertTrue((self.home / url.strip("\"'")).exists(), url)
        self.assertNotIn("http", css)
        self.assertNotIn("letter-spacing", css)  # it breaks joined Arabic letters
        self.assertEqual((self.home / ".version").read_text(encoding="utf-8"), store.PLUGIN_VERSION)

    def test_version_change_rerenders_all(self):
        first = self.save(example())
        first["html"].write_text("stale", encoding="utf-8")
        (self.home / ".version").write_text("0.0.0", encoding="utf-8")
        other = example()
        other["task"]["id"] = "LOY-300"
        self.save(other)
        self.assertNotEqual(first["html"].read_text(encoding="utf-8"), "stale")
        self.assertEqual((self.home / ".version").read_text(encoding="utf-8"), store.PLUGIN_VERSION)

    def test_first_sentence(self):
        cases = {
            "One here. Two here.": "One here.",
            "Call PointsBalance.for() in app/a.php first. Then stop.": "Call PointsBalance.for() in app/a.php first.",
            "Use a lock, e.g. Redis, here. Then stop.": "Use a lock, e.g. Redis, here.",
            "هل يتكرر؟ نعم.": "هل يتكرر؟",
            "重复发送。然后停止。": "重复发送。",
            "No closing mark": "No closing mark",
            "Run `git add . && git commit` twice. Then stop.": "Run `git add . && git commit` twice.",
            "The `$a ? 1 : 2` branch flips. Then stop.": "The `$a ? 1 : 2` branch flips.",
            "Redis vs. Postgres locks matter. Then stop.": "Redis vs. Postgres locks matter.",
            "Files, queues, etc. are retried. Then stop.": "Files, queues, etc. are retried.",
            "E.g. this one. Then stop.": "E.g. this one.",
            'It said "no retry." Then it retried.': 'It said "no retry."',
        }
        for text, first in cases.items():
            with self.subTest(text=text):
                got = store._first_sentence(text)
                self.assertEqual(got[0], first)
                self.assertEqual("".join(got), text)

    def test_jump_links_match_sections(self):
        minimal = example()
        for key in ("interview", "derive", "code"):
            del minimal[key]
        del minimal["task"]["read_order"]
        for entry in (example(), minimal):
            page = store.render_html(entry)
            links = re.findall(r'<a href="#([^"]+)"', page)
            self.assertTrue(links)
            self.assertEqual(links, re.findall(r'<section id="([^"]+)"', page))

    def test_empty_before_snippet_is_left_out(self):
        entry = example()
        entry["code"]["before"] = ""
        page = store.render_html(entry)
        self.assertNotIn(">Before<", page)
        self.assertIn(">After<", page)

    def test_page_without_dates_renders(self):
        entry = example()
        del entry["task"]["created_at"]
        self.assertNotIn("None", store.render_html(entry))
        entry["review"] = {"due": "2026-10-17"}
        self.assertIn("17 Oct 2026", store.render_html(entry))

    def test_dates_are_readable(self):
        page = self.page(example())
        self.assertIn("14 Oct 2026", page)
        self.assertIn("17 Oct 2026", page)

    def test_trap_and_better_question_are_highlighted(self):
        page = self.page(example())
        self.assertIn("<mark>Stripe retries webhooks and can send the same refund twice.</mark>", page)
        self.assertIn("<mark>What should happen to points on a partial refund", page)
        self.assertIn("3 out of 5", page)

    def test_back_link_can_be_left_out(self):
        self.assertNotIn("All lessons", store.render_html(example(), back=None))

    def test_show_is_plain_text(self):
        self.save(example())
        shown = self.run_cli("show", "LOY-214")
        self.assertEqual(shown.returncode, 0, shown.stderr)
        self.assertIn("Take loyalty points back when an order is refunded", shown.stdout)
        self.assertIn("Why did you add a ledger row", shown.stdout)
        self.assertNotIn("<details>", shown.stdout)
        self.assertNotIn("<html", shown.stdout)

    def test_plugin_version_matches_manifest(self):
        manifest = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(store.PLUGIN_VERSION, manifest["version"])


def example_page():
    """examples/entry.example.html: the example lesson, with the styles inlined and the site's fonts."""
    css = store.STYLE_PATH.read_text(encoding="utf-8").replace('url("fonts/', 'url("../site/fonts/')
    link = '<link rel="stylesheet" href="../style.css">'
    return store.render_html(example(), back=None).replace(link, "<style>\n" + css + "</style>")


class ExampleTests(unittest.TestCase):
    def test_example_page_is_current(self):
        page = (ROOT / "examples" / "entry.example.html").read_text(encoding="utf-8")
        self.assertTrue(page == example_page(), "stale: from tests/, write test_store.example_page() to it as UTF-8")


class FontTests(StoreTestCase):
    def test_fonts_and_licences_are_copied(self):
        self.save(example())
        names = {p.name for p in (self.home / "fonts").iterdir()}
        self.assertEqual(names, {p.name for p in store.FONTS_SRC.iterdir() if p.name != "fonts.css"})

    def test_missing_font_source_does_not_block_a_save(self):
        with mock.patch.object(store, "FONTS_SRC", self.home / "nope"):
            self.assertEqual(self.save(example())["status"], "new")

    def test_unwritable_fonts_do_not_block_a_save(self):
        (self.home / "fonts").write_text("a file, not a folder", encoding="utf-8")
        self.assertEqual(self.save(example())["status"], "new")

    def test_cut_short_font_is_replaced(self):
        self.save(example())
        font = self.home / "fonts" / "inter-latin-var.woff2"
        font.write_bytes(b"x")
        store.write_site()
        self.assertEqual(font.stat().st_size, (store.FONTS_SRC / font.name).stat().st_size)


class ReviewFixTests(StoreTestCase):
    def test_resave_with_other_case_keeps_stored_id_and_link(self):
        self.save(example())
        again = example()
        again["task"]["id"] = "loy-214"
        again["questions"] = [dict(again["questions"][0], asked="One more request")]
        self.save(again)
        self.assertEqual(self.stored()["task"]["id"], "LOY-214")
        index = (self.home / "index.html").read_text(encoding="utf-8")
        self.assertIn('href="lessons/LOY-214.html"', index)
        self.assertNotIn('href="lessons/loy-214.html"', index)

    def test_deleted_lesson_page_is_rebuilt_on_next_write(self):
        first = self.save(example())
        first["html"].unlink()
        other = example()
        other["task"]["id"] = "LOY-300"
        self.save(other)
        self.assertTrue(first["html"].exists())

    def test_labelled_values_get_their_own_direction(self):
        entry = example()
        entry["decisions"][0]["chosen"] = "سطر جديد في دفتر النقاط"
        entry["quiz"][0]["question"] = "ماذا يحدث للنقاط؟"
        entry["interview"][0]["question"] = "لماذا سطر جديد؟"
        page = self.save(entry)["html"].read_text(encoding="utf-8")
        for value in ("سطر جديد في دفتر النقاط", "ماذا يحدث للنقاط؟", "لماذا سطر جديد؟"):
            self.assertIn('dir="auto">%s</' % value, page)


class IndexTests(StoreTestCase):
    def index(self):
        return (self.home / "index.html").read_text(encoding="utf-8")

    def save_newer(self):
        other = example()
        other["task"]["id"] = "LOY-300"
        other["task"]["title"] = "A newer lesson"
        other["task"]["created_at"] = "2026-10-20T09:00:00+00:00"
        self.save(other)

    def test_index_sections_and_links(self):
        self.save(example())
        self.save_newer()
        index = self.index()
        self.assertLess(index.index("lessons/LOY-300.html"), index.index("lessons/LOY-214.html"))
        self.assertIn('id="lessons"', index)
        self.assertIn('id="tech-debt"', index)
        self.assertIn("Leave tier downgrades on refund for later", index)
        self.assertIn('id="practice"', index)
        self.assertIn("If a member already spent their points", index)
        for target in re.findall(r'href="(lessons/[^"]+)"', index):
            self.assertTrue((self.home / target).exists(), target)

    def test_empty_sections_are_left_out(self):
        entry = example()
        entry["decisions"] = [d for d in entry["decisions"] if d["kind"] not in ("workaround", "deferred")]
        entry["derive"] = [d for d in entry["derive"]
                           if d["decision"] in {x["title"] for x in entry["decisions"]}]
        del entry["interview"]
        self.save(entry)
        index = self.index()
        self.assertNotIn('id="tech-debt"', index)

    def test_index_derive_progress_line(self):
        self.save(example())
        self.assertIn("2 of 4 decisions derived, 1 found yourself", self.index())

    def test_lesson_row_shows_risk_counts_and_dates(self):
        self.save(example())
        index = self.index()
        for text in ("High risk", "4 decisions", "4 quiz questions", "14 Oct 2026", "re-read 17 Oct 2026"):
            self.assertIn(text, index)

    def test_no_side_column_when_nothing_to_show(self):
        entry = entry_no_interview()
        entry["decisions"], entry["derive"] = [], []
        self.save(entry)
        self.assertNotIn("<aside", self.index())

    def test_side_column_when_there_is_something_to_practice(self):
        self.save(example())
        self.assertIn("<aside", self.index())

    def test_index_without_dates_renders(self):
        entry = example()
        del entry["task"]["created_at"]
        self.assertNotIn("review", entry)
        self.assertNotIn("None", store.render_index([entry]))

    def test_unvalidated_enum_values_are_escaped(self):
        # Re-rendering reads stored files without validating them, so nothing may reach a page raw.
        entry = example()
        entry["task"]["risk"] = entry["decisions"][3]["kind"] = entry["quiz"][0]["type"] = "<i>x"
        for page in (store.render_html(entry), store.render_index([entry])):
            self.assertNotIn("<i>x", page.lower())

    def test_selected_text_in_the_dark_band_is_light(self):
        css = store.STYLE_PATH.read_text(encoding="utf-8")
        self.assertRegex(css, r"main > \.dark \{[^}]*--ink: var\(--inv-ink\)")

    def test_index_values_are_escaped(self):
        entry = example()
        entry["task"]["title"] = "<b>t</b>"
        entry["decisions"][3]["title"] = "<b>d</b>"
        entry["interview"][1]["question"] = "<b>q</b>"
        self.assertNotIn("<b>", store.render_index([entry]))

    def test_deleted_index_is_restored(self):
        self.save(entry_no_interview())
        (self.home / "index.html").unlink()
        store.add_interview("LOY-214", self.write_draft(interview_items()[:1], "i.json"), now=NOW)
        self.assertTrue((self.home / "index.html").exists())


def entry_no_derive():
    entry = example()
    del entry["derive"]
    return entry


class DeriveTests(StoreTestCase):
    TITLE = "Reverse points with a ledger row, not by editing the balance"

    def add(self, items, name="d.json", folder=None, task_id="LOY-214"):
        return store.add_derive(task_id, self.write_draft(items, name, folder), now=NOW)

    def test_add_matches_title_ignoring_case_and_spaces(self):
        self.save(entry_no_derive())
        self.add([{"decision": "  " + self.TITLE.upper() + " ", "result": "found", "better_idea": None}])
        stored = self.stored()["derive"]
        self.assertEqual(stored[0]["decision"], self.TITLE)
        self.assertEqual(stored[0]["derived_at"], NOW.isoformat())

    def test_unknown_decision_is_rejected(self):
        self.save(entry_no_derive())
        with self.assertRaises(store.EntryError) as ctx:
            self.add([{"decision": "Not a real decision", "result": "told", "better_idea": None}])
        self.assertIn("derive[0].decision: no decision with this title in LOY-214", str(ctx.exception))
        self.assertNotIn("derive", self.stored())

    def test_add_is_append_only(self):
        self.save(entry_no_derive())
        self.add([{"decision": self.TITLE, "result": "found", "better_idea": None}], "a.json")
        result = self.add([{"decision": self.TITLE, "result": "told", "better_idea": None}], "b.json")
        self.assertEqual((result["added"], result["skipped"]), (0, 1))
        self.assertEqual(self.stored()["derive"][0]["result"], "found")

    def test_secret_in_better_idea_is_rejected(self):
        self.save(entry_no_derive())
        secret = "sk_live_" + "a" * 24
        with self.assertRaises(store.EntryError) as ctx:
            self.add([{"decision": self.TITLE, "result": "found", "better_idea": "use " + secret}])
        self.assertNotIn(secret, str(ctx.exception))

    def test_add_rerenders_page_and_index(self):
        result = self.save(entry_no_derive())
        self.add([{"decision": self.TITLE, "result": "found", "better_idea": None}])
        self.assertIn('id="derived"', result["html"].read_text(encoding="utf-8"))
        index = (self.home / "index.html").read_text(encoding="utf-8")
        self.assertIn("1 of 4 decisions derived, 1 found yourself", index)

    def test_draft_in_tmp_is_removed(self):
        self.save(entry_no_derive())
        path = self.write_draft([{"decision": self.TITLE, "result": "found", "better_idea": None}],
                                "d.json", store.tmp_dir())
        store.add_derive("LOY-214", path, now=NOW)
        self.assertFalse(path.exists())

    def test_pending_excludes_derived_and_orders_newest_first(self):
        self.save(entry_no_derive())
        newer = entry_no_derive()
        newer["task"]["id"] = "LOY-300"
        newer["task"]["created_at"] = "2026-10-20T09:00:00+00:00"
        self.save(newer)
        self.add([{"decision": self.TITLE, "result": "found", "better_idea": None}])
        pending = store.pending_derive()
        self.assertEqual(pending[0]["task_id"], "LOY-300")
        self.assertNotIn(("LOY-214", self.TITLE), [(p["task_id"], p["title"]) for p in pending])
        self.assertEqual(len(pending), 7)
        first = pending[0]
        for key in ("lesson_title", "how_it_works", "read_order", "title", "chosen", "rejected", "why",
                    "kind", "files"):
            self.assertIn(key, first)

    def test_cli_derive_add_and_list(self):
        self.save(entry_no_derive())
        draft = self.write_draft([{"decision": self.TITLE, "result": "hinted", "better_idea": None}])
        added = self.run_cli("derive-add", "LOY-214", str(draft))
        self.assertEqual(added.returncode, 0, added.stderr)
        self.assertIn("saved LOY-214 (derive: +1, 0 duplicates skipped)", added.stdout)
        listed = self.run_cli("derive-list")
        self.assertEqual(listed.returncode, 0, listed.stderr)
        data = json.loads(listed.stdout)
        self.assertEqual((data["total"], data["derived"], len(data["pending"])), (4, 1, 3))


if __name__ == "__main__":
    unittest.main()
