# What READY TO MERGE names

Under its counters the READY TO MERGE summary names what the tests and checks did not cover, for you to look
at before the merge. Each line appears only when it has something to say, and none of them stops the merge.

| Line | What it names |
|---|---|
| `acceptance criteria no test covers:` | each such criterion with the Reviewer's reason; those with the same reason share a line |
| `added by the branch: 1 skip, 2 lint suppressions` | test skips and comments such as `noqa` in the lines the branch adds, the Reviewer's tests included; moved lines and documents do not count |
| `changed CI workflow and lint configuration:` | files such as `.github/workflows/*.yml` and `ruff.toml`; a file that holds other settings too, such as `setup.cfg` or `revali.toml`, only when its lint settings differ |
