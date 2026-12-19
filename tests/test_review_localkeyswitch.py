"""Review tests for feature/project-sections (M3.74): `[engines.claude] api_key_env` in
`revali.toml` inside the repository's common git directory switches the API key fallback on
for that repository, and preflight says which way the switch stands. Black box through the
CLI with the fake gh, claude and runner; the worktree and clone cases read the loaded
configuration, as they have no branch under review to run."""

import hashlib
import os

from revali import EXIT_ERROR, EXIT_OK, engines
from revali.config import load_project_config, load_user_config
from revali.engines import claude as claude_engine
from tests.helpers import RepoCase, claude_entry, git, run_cli
from tests.test_usage_limit import limit_payload

NAME = "REVALI_REVIEW_LOCAL_KEY"
KEY = "revali-review-local-SENTINEL-51c0de77"  # not shaped like a real key (the secret scan)
DIGEST = hashlib.sha256(KEY.encode("utf-8")).hexdigest()
NAMED = '[engines.claude]\napi_key_env = "%s"\n' % NAME
MARK = "API key fallback:"
LOCAL = ".git/revali.toml"


def limit(cost=1.14):
    """A session stopped by the subscription's usage limit."""
    return {"exit": 1, "raw_stdout": limit_payload(cost=cost), "write_tests": False}


def new_process():
    """What a new process starts with: on the login, nothing spent on a key."""
    claude_engine.forget_api_key()
    engines.base.take_api_key_spend()


def key_state(case):
    """The machine's own key and an earlier test's switch must not decide."""
    os.environ.pop("ANTHROPIC_API_KEY", None)
    os.environ.pop(NAME, None)
    new_process()
    case.addCleanup(new_process)


def local_file(repo):
    """`revali.toml` in the git directory the repository's worktrees share."""
    common = git(["rev-parse", "--git-common-dir"], repo).strip()
    return os.path.join(os.path.normpath(os.path.join(repo, common)), "revali.toml")


def write_local(repo, text):
    path = local_file(repo)
    with open(path, "wb") as fh:
        fh.write(text if isinstance(text, bytes) else text.encode("utf-8"))
    return path


def keys(case):
    """Per claude call, the digest of the key it ran on ("" for the login)."""
    return [c.get("api_key_sha256", "") for c in case.fake_calls("claude")]


class SwitchCase(RepoCase):
    def setUp(self):
        super().setUp()
        key_state(self)

    def switch(self, text, repo=None):
        return write_local(repo or self.repo, text)

    def key_name(self, repo=None):
        cfg = load_project_config(repo or self.repo, load_user_config())
        return engines.for_role(cfg, "review").cfg.api_key_env

    def status_line(self, out):
        """What the one line on the switch says after its label."""
        found = [ln.split(MARK, 1)[1].strip() for ln in out.splitlines() if MARK in ln]
        self.assertEqual(len(found), 1, out)
        return found[0]


class OnAndOff(SwitchCase):
    """AC-1, AC-4"""

    def test_named_in_the_local_file_the_session_runs_again_on_the_key(self):
        path = self.switch(NAMED)
        os.environ[NAME] = KEY
        self.claude(limit(), claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(keys(self), ["", DIGEST])
        self.assertNotIn(KEY, out)
        with open(path, "rb") as fh:  # read, never written
            self.assertEqual(fh.read(), NAMED.encode("utf-8"))

    def limit_stops_the_run(self):
        os.environ[NAME] = KEY  # set, but nothing names it
        self.claude(limit(), claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("hit its usage limit", out)
        self.assertEqual(keys(self), [""])
        self.assertTrue(self.status_line(out).startswith("off"), out)

    def test_without_the_file_the_limit_stops_the_run(self):
        self.limit_stops_the_run()
        self.assertFalse(os.path.exists(local_file(self.repo)))  # and revali made none

    def test_with_an_empty_name_the_limit_stops_the_run(self):
        self.switch('[engines.claude]\napi_key_env = ""\n')
        self.limit_stops_the_run()

    def test_a_file_without_the_key_is_off(self):
        os.environ[NAME] = KEY
        for text in ("", "[engines.claude]\n"):
            with self.subTest(text=text):
                self.switch(text)
                self.assertEqual(self.key_name(), "")
                code, out = run_cli(["preflight"])
                self.assertEqual(code, EXIT_OK, out)
                self.assertTrue(self.status_line(out).startswith("off"), out)

    def test_the_file_leaves_the_working_tree_clean(self):
        before = git(["status", "--porcelain"], self.repo)
        path = self.switch(NAMED)
        os.environ[NAME] = KEY
        self.assertEqual(git(["status", "--porcelain"], self.repo), before)
        code, out = run_cli(["preflight"])  # its clean-tree check passes
        self.assertEqual(code, EXIT_OK, out)
        self.assertTrue(self.status_line(out).startswith("on"), out)
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), NAMED.encode("utf-8"))


class Scope(SwitchCase):
    """AC-3"""

    def test_a_linked_worktree_shares_the_file(self):
        tree = os.path.join(self.tmp, "tree")
        git(["worktree", "add", "-q", "--detach", tree, "HEAD"], self.repo)
        self.switch(NAMED)
        self.assertEqual(self.key_name(tree), NAME)
        # and the file git names from inside the worktree is the same one
        self.switch('[engines.claude]\napi_key_env = "FROM_THE_TREE"\n', repo=tree)
        self.assertEqual(self.key_name(), "FROM_THE_TREE")
        self.assertEqual(self.key_name(tree), "FROM_THE_TREE")

    def test_a_second_clone_has_its_own(self):
        self.switch(NAMED)
        clone = os.path.join(self.tmp, "clone")
        git(["clone", "-q", self.repo, clone], self.tmp)
        self.assertEqual(self.key_name(clone), "")
        self.switch('[engines.claude]\napi_key_env = "THE_CLONES"\n', repo=clone)
        self.assertEqual(self.key_name(clone), "THE_CLONES")
        self.assertEqual(self.key_name(), NAME)

    def test_no_remote_is_needed(self):
        git(["remote", "remove", "origin"], self.repo)
        self.switch(NAMED)
        self.assertEqual(self.key_name(), NAME)


class TheLine(SwitchCase):
    """AC-7"""

    def line_of(self, argv):
        code, out = run_cli(argv)
        self.assertEqual(code, EXIT_OK, out)
        self.assertNotIn(KEY, out)
        return self.status_line(out)

    def test_each_state_in_preflight_and_a_dry_run(self):
        seen = {}
        for state, text, value in (
            ("not named", None, KEY),
            ("on", NAMED, KEY),
            ("unset", NAMED, None),
            ("empty", NAMED, ""),
        ):
            if text is not None:
                self.switch(text)
            os.environ.pop(NAME, None)
            if value is not None:
                os.environ[NAME] = value
            for argv in (["preflight"], ["run", "--dry-run"]):
                with self.subTest(state=state, argv=argv):
                    line = self.line_of(argv)
                    self.assertEqual(seen.setdefault(state, line), line)
                    self.assertTrue(line.startswith("on" if state == "on" else "off"), line)
                    self.assertIn(LOCAL, line)
                    if state == "not named":
                        self.assertNotIn(NAME, line)
                    else:
                        self.assertIn(NAME, line)
        # the two reasons for off read differently, and one reason whether unset or empty
        self.assertNotEqual(seen["not named"], seen["unset"])
        self.assertEqual(seen["unset"], seen["empty"])

    def test_a_run_prints_it_and_logs_it(self):
        self.switch(NAMED)
        os.environ[NAME] = KEY
        self.claude(claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        line = self.status_line(out)
        self.assertTrue(line.startswith("on"), line)
        self.assertIn(NAME, line)
        logged = []
        for folder, _, names in os.walk(self.rdir()):
            for name in names:
                with open(os.path.join(folder, name), "rb") as fh:
                    data = fh.read()
                self.assertNotIn(KEY.encode("utf-8"), data, name)
                if ("%s %s" % (MARK, line)).encode("utf-8") in data:
                    logged.append(name)
        self.assertTrue([n for n in logged if n.endswith(".log")], logged)
