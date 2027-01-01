# Edits to a Reviewer's tests

An edit to a test file of an earlier Reviewer can weaken what that Reviewer checked. `revali preflight` names
each such file that the branch changes or deletes and says whether the edit can do that. It stops nothing and
leaves the exit code as it is; the authoring session follows it as [skill/SKILL.md](../../skill/SKILL.md) says.

It compares a file that matches `test_file_pattern` with the base, and a file that a round on this branch
committed with the last such commit.

| The edit | What preflight says |
|---|---|
| only comments, docstrings, formatting, imports, or names changed one to one over the file, to a name it did not have; a test, a function or a constant added beside the old ones | `no approval needed` |
| an assertion changed, added, removed or moved, also in a later line of it; inside one, only the file's own names may be renamed | `ask the user` |
| a test removed or renamed, or the file deleted | `ask the user` |
| a skip or an expected failure added | `ask the user` |
| a string, a number or another literal changed, as an assertion may compare with it | `ask the user` |
| other code changed, such as `setUp`, a statement of a test, a call of another known function, or the name of a fixture that the file does not define | `ask the user` |
| a file that is not Python, or that cannot be read as Python | `ask the user` |

Only the files as they are count, not who would be right: an edit that corrects a wrong test is asked about too.
It cannot see what an import or a renamed function now does.
