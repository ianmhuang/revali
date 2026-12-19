"""Review tests for feature/project-sections (M3.74): tools/doc_audit.py follows the local
file of the repository it audits, and tools/review_bench.py, whose cases run in temporary
clones, that of the revali checkout it is started from."""

import os
from unittest import mock

from revali import config
from tests import test_bench_tool, test_doc_audit
from tests.helpers import ROOT, claude_entry
from tests.test_review_localkeyswitch import (
    DIGEST,
    KEY,
    LOCAL,
    NAME,
    NAMED,
    key_state,
    keys,
    limit,
    write_local,
)


class TheAuditFollowsTheRepositoryItAudits(test_doc_audit.AuditCase):
    """AC-8"""

    def setUp(self):
        super().setUp()
        key_state(self)
        os.environ[NAME] = KEY

    def audit_one(self):
        self.claude(limit(cost=0.4), test_doc_audit.entry())
        code, out = self.run_audit("--budget-usd", "10", "--only", "README.md")
        self.assertNotIn(KEY, out)
        return out, self.results()[1]["README.md"]

    def test_on_the_document_is_audited_on_the_key(self):
        write_local(self.repo, NAMED)
        out, doc = self.audit_one()
        self.assertEqual(doc["status"], "done", out)
        self.assertEqual(keys(self), ["", DIGEST])

    def test_off_without_the_file_the_limit_stops_it(self):
        out, doc = self.audit_one()
        self.assertEqual(doc["status"], "error", out)
        self.assertEqual(keys(self), [""])

    def test_a_broken_file_stops_the_audit_before_a_session(self):
        write_local(self.repo, "[review]\n")
        self.claude(test_doc_audit.entry())
        code, out = self.run_audit("--budget-usd", "10", "--only", "README.md")
        self.assertEqual(code, 1, out)
        self.assertNotIn("Traceback", out)
        self.assertIn(LOCAL, out.replace("\\", "/"))
        self.assertEqual(self.calls(), [])


class TheBenchFollowsItsOwnCheckout(test_bench_tool.BenchCase):
    """AC-8"""

    def setUp(self):
        super().setUp()
        key_state(self)
        os.environ[NAME] = KEY

    def checkout_file(self, text):
        """A stand-in for `.git/revali.toml` of the revali checkout the bench is started from,
        which a test must not write: the file revali resolves for that checkout."""
        path = os.path.join(self.tmp, "checkout.toml")
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        resolve = config.local_config_path

        def same(a, b):
            return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))

        patch = mock.patch.object(
            config, "local_config_path", lambda root: path if same(root, ROOT) else resolve(root)
        )
        patch.start()
        self.addCleanup(patch.stop)

    def run_one(self):
        self.make_case("a-one")
        self.claude(limit(cost=0.1), claude_entry(write_tests=False))
        code, out, cases, _ = self.run_bench()
        self.assertNotIn(KEY, out)
        return out, cases["a-one"]

    def test_the_checkouts_switch_reaches_the_case(self):
        self.checkout_file(NAMED)
        out, case = self.run_one()
        self.assertEqual(keys(self), ["", DIGEST], out)
        self.assertNotEqual(case["outcome"], "not-run", out)

    def test_the_file_of_the_repository_a_case_is_cloned_from_is_not_followed(self):
        self.checkout_file("")
        write_local(self.repo, NAMED)
        out, case = self.run_one()
        self.assertEqual(case["outcome"], "not-run", out)
        self.assertEqual(keys(self), [""])
