"""Review tests for feature/project-sections (M3.74): `api_key_env` is refused in the user's
config.toml and in the project's revali.toml, a local file that holds anything but the one
key is a configuration error naming it, and a key pasted in place of its variable's name is
repeated nowhere. Black box through `revali preflight`, `run`, `status` and `wait`."""

import os

from revali import EXIT_ERROR, EXIT_OK
from revali.config import ConfigError, load_project_config, load_user_config
from tests.helpers import claude_entry, git, run_cli
from tests.test_review_localkeyswitch import KEY, LOCAL, NAME, NAMED, SwitchCase, local_file


class ErrorCase(SwitchCase):
    def setUp(self):
        super().setUp()
        self.claude(claude_entry())  # a session that started would be on record

    def user(self, text):
        with open(os.path.join(self.home, "config.toml"), "w", encoding="utf-8") as fh:
            fh.write(text)

    def refused(self, *words, commands=(("preflight",), ("run", "--foreground"))):
        """Each command stops with exit 1 and says `words` (paths compared with forward
        slashes); no session starts. Returns what they printed."""
        printed = ""
        for argv in commands:
            code, out = run_cli(list(argv))
            self.assertEqual(code, EXIT_ERROR, out)
            self.assertNotIn("Traceback", out)
            for word in words:
                self.assertIn(word, out.replace("\\", "/"))
            printed += out
        self.assertEqual(self.fake_calls("claude"), [])
        return printed


class OldPlaces(ErrorCase):
    """AC-2"""

    def test_the_user_file_whatever_the_engine_or_the_value(self):
        for engine, value in (
            ("claude", '"%s"' % NAME),
            ("claude", '""'),
            ("claude", "5"),
            ("agy", '"%s"' % NAME),
        ):
            with self.subTest(engine=engine, value=value):
                self.user("[engines.%s]\napi_key_env = %s\n" % (engine, value))
                out = self.refused("api_key_env", LOCAL)
                self.assertTrue("user config" in out or "config.toml" in out, out)

    def test_the_project_file(self):
        text = self.read("revali.toml")
        self.write("revali.toml", text + '\n[engines.claude]\napi_key_env = "%s"\n' % NAME)
        self.commit_all("the key in its old place")  # so a dirty tree is not what stops it
        out = self.refused("api_key_env", LOCAL)
        # the project's file is named, apart from the place the message points to
        self.assertRegex(out.replace("\\", "/"), r"(?<!\.git/)revali\.toml")

    def test_the_user_file_is_refused_also_when_the_project_switched_it_on(self):
        self.switch(NAMED)
        self.user(NAMED)
        os.environ[NAME] = KEY
        out = self.refused("api_key_env")
        self.assertTrue("user config" in out or "config.toml" in out, out)


class BadLocalFile(ErrorCase):
    """AC-5"""

    def test_each_is_a_configuration_error_that_names_the_file(self):
        cases = {
            "not UTF-8": b'[engines.claude]\napi_key_env = "\xff"\n',
            "not valid TOML": b"[engines.claude\n",
            "a number": b"[engines.claude]\napi_key_env = 5\n",
            "a list": b'[engines.claude]\napi_key_env = ["%s"]\n' % NAME.encode(),
            "a misspelt key": b'[engines.claude]\napi_key_evn = "%s"\n' % NAME.encode(),
            "another key beside it": NAMED.encode() + b'effort = "max"\n',
            "another engine": b'[engines.agy]\napi_key_env = "%s"\n' % NAME.encode(),
            "another table": b'[review]\nmodel = "opus"\n',
            "the key outside its table": b'api_key_env = "%s"\n' % NAME.encode(),
        }
        os.environ[NAME] = KEY
        for label, data in cases.items():
            with self.subTest(label):
                self.switch(data)
                self.refused(LOCAL)

    def test_status_and_wait_still_find_the_state_directory(self):
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        self.switch("[engines.claude\n")
        for argv in (["status"], ["wait", "--timeout", "1s"]):
            with self.subTest(argv=argv):
                code, out = run_cli(argv)
                self.assertEqual(code, EXIT_OK, out)
                self.assertNotIn("Traceback", out)
                self.assertIn("ready", out.lower())
        code, out = run_cli(["preflight"])  # while the file itself is still refused
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn(LOCAL, out.replace("\\", "/"))

    def test_it_stops_this_repository_only(self):
        clone = os.path.join(self.tmp, "clone")
        git(["clone", "-q", self.repo, clone], self.tmp)
        self.switch("[review]\n")
        with self.assertRaises(ConfigError):
            load_project_config(self.repo, load_user_config())
        self.assertEqual(self.key_name(clone), "")


class PastedKey(ErrorCase):
    """AC-6"""

    def holding(self, but):
        """The files under the test's directory that hold the key, apart from `but`."""
        found = []
        for folder, _, names in os.walk(self.tmp):
            for name in names:
                path = os.path.join(folder, name)
                with open(path, "rb") as fh:
                    if KEY.encode("utf-8") in fh.read():
                        found.append(os.path.normcase(os.path.realpath(path)))
        return sorted(set(found) - {os.path.normcase(os.path.realpath(but))})

    def test_quoted_or_not_in_each_of_the_three_files(self):
        project = os.path.join(self.repo, "revali.toml")
        places = (
            ("user", os.path.join(self.home, "config.toml"), None),
            ("project", project, self.read("revali.toml")),
            ("local", local_file(self.repo), None),
        )
        for quoted in (True, False):
            value = '"%s"' % KEY if quoted else KEY
            for label, path, before in places:
                with self.subTest(file=label, quoted=quoted):
                    with open(path, "w", encoding="utf-8", newline="\n") as fh:
                        fh.write((before or "") + "\n[engines.claude]\napi_key_env = %s\n" % value)
                    try:
                        out = self.refused() + run_cli(["status"])[1]
                        for part in (KEY, "SENTINEL", "51c0de77"):
                            self.assertNotIn(part, out)
                        # run.log, revali.log and state.json are among the files walked
                        self.assertEqual(self.holding(path), [])
                    finally:
                        if before is None:
                            os.remove(path)
                        else:
                            self.write("revali.toml", before)
