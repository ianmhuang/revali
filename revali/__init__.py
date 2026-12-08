"""revali - headless review / validate / merge pipeline for feature branches."""

NAME = "revali"
VERSION = "0.9.0"
CONFIG_VERSION = 1
# 13: `tokens` (the state's and each round's and validation's), `round` removed;
# 12: `api_key_sessions`, `api_key_cost_usd`; 11: `validated_sha`; 10: stage `closed`,
# `merged_outside`
STATE_VERSION = 13
# bumped when the reviewer's prompt as revali renders it, its schema or a checklist changes: a
# file under prompts/, schemas/ or checklists/, or the code that fills the prompt
PROMPT_VERSION = "26"

# Exit codes shared by every subcommand.
EXIT_OK = 0  # done / ready to merge
EXIT_ERROR = 1  # pipeline error, not a verdict
EXIT_ACTION = 2  # the author session must act (fix, rebase, answer)
EXIT_HUMAN = 3  # a human must decide

V1_KINDS = ("feature", "fix", "docs")
ALL_KINDS = ("feature", "fix", "docs", "refactor", "hotfix", "small")
V1_PLATFORMS = ("linux", "windows")
