import io
import os
import sys

# `revali init` without --author asks for the author tools when standard input is a
# terminal (M3.55.4). A suite started from a terminal must never wait for that answer, so
# no test reads the terminal; a test that wants a terminal patches sys.stdin itself.
sys.stdin = io.StringIO("")

# The fake claude records FORCE_PROMPT_CACHING_5M when its environment carries it
# (M3.49.2). A shell that exports it would add the key to every session record, including
# those of tests not built on RepoCase, so the suite never inherits it; revali's own runs
# set it for the session they start.
os.environ.pop("FORCE_PROMPT_CACHING_5M", None)
