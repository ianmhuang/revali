import os

# The fake claude records FORCE_PROMPT_CACHING_5M when its environment carries it
# (M3.49.2). A shell that exports it would add the key to every session record, including
# those of tests not built on RepoCase, so the suite never inherits it; revali's own runs
# set it for the session they start.
os.environ.pop("FORCE_PROMPT_CACHING_5M", None)
