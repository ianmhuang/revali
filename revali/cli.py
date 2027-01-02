"""Command line interface. Exit codes: 0 ok / ready, 1 pipeline error,
2 author must act, 3 human must decide, 4 (wait only) still running."""

import argparse
import sys

from revali import EXIT_ERROR, NAME, VERSION, pipeline, stats
from revali.config import ConfigError
from revali.state import StateError


def _command(sub, name: str, sentence: str, func):
    """Register a subcommand whose one sentence serves both the `revali --help` listing
    (`help=`) and its own `revali <cmd> -h` (`description=`); argparse feeds only the
    listing from `help=`."""
    p = sub.add_parser(name, help=sentence, description=sentence)
    p.set_defaults(func=func)
    return p


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=NAME,
        description="Review, validate and merge a feature branch with headless reviewer sessions.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="echo every command revali runs (to the terminal; for a detached run, to "
        "logs/run.log)",
    )
    parser.add_argument(
        "--version",
        action="version",
        version="%s %s" % (NAME, VERSION),
        help="print the version and exit (same line as `%s version`)" % NAME,
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = _command(
        sub,
        "run",
        "start the pipeline on the current branch (detached by default)",
        pipeline.cmd_run,
    )
    p_run.add_argument(
        "--foreground", action="store_true", help="run in this process instead of detaching"
    )
    p_run.add_argument(
        "--dry-run", action="store_true", help="print what would happen, spawn nothing"
    )
    p_run.add_argument(
        "--base", default="", help="base branch for this run (overrides revali.toml)"
    )
    p_run.add_argument(
        "--reviewer-model",
        default=None,
        metavar="MODEL",
        help="reviewer model for this run only (overrides [review] model)",
    )

    p_pre = _command(sub, "preflight", "run the preflight checks only", pipeline.cmd_preflight)
    p_pre.add_argument(
        "--base", default="", help="base branch to check against (overrides revali.toml)"
    )

    p_wait = _command(
        sub,
        "wait",
        "wait for the running pipeline (returns its exit code, or 4 if still running)",
        pipeline.cmd_wait,
    )
    p_wait.add_argument(
        "--timeout",
        default="9m",
        type=pipeline.wait_time,
        help="e.g. 30s, 9m, 1h (default 9m); a number alone is seconds",
    )
    p_wait.add_argument(
        "--branch", default="", help="wait for that branch's run instead of the checked-out one"
    )

    p_status = _command(
        sub, "status", "show the state of the current (or given) branch", pipeline.cmd_status
    )
    p_status.add_argument(
        "--branch", default="", help="branch to show instead of the checked-out one"
    )

    _command(
        sub, "reset", "drop state.json for the current branch, keep the files", pipeline.cmd_reset
    )

    p_clean = _command(sub, "clean", "delete the state directory of a branch", pipeline.cmd_clean)
    p_clean.add_argument(
        "branch", help="the branch whose state directory goes (its git branch may be gone)"
    )

    _command(
        sub,
        "stop",
        "kill the running pipeline in this working tree, whatever branch is checked out, "
        "or record a run that died without a result as stopped",
        pipeline.cmd_stop,
    )
    _command(
        sub,
        "merge",
        "merge the PR of the current branch (only after READY TO MERGE)",
        pipeline.cmd_merge,
    )
    p_archive = _command(
        sub,
        "archive",
        "record a PR merged or closed without `revali merge` and archive its review files "
        "(never merges)",
        pipeline.cmd_archive,
    )
    p_archive.add_argument(
        "--branch", default="", help="branch to record instead of the checked-out one"
    )
    p_init = _command(
        sub,
        "init",
        "write the project's setup files from revali's templates (never overwrites)",
        _cmd_init,
    )
    from revali.project_init import AUTHOR_TOOLS, DEFAULT_AUTHORS

    p_init.add_argument(
        "--author",
        action="append",
        metavar="TOOL",
        # the known tools come from the table, so an agent reading the help sees every one
        help="an author tool to set the project up for, one of %s (repeatable); without "
        "it init asks in a terminal, and sets up %s when not run in one"
        % (", ".join(AUTHOR_TOOLS), ", ".join(DEFAULT_AUTHORS)),
    )
    p_release = _command(
        sub,
        "release",
        "tag the pushed tip of the base branch (or of [project] release_branch), push the tag"
        " and publish its GitHub Release",
        _cmd_release,
    )
    p_release.add_argument("version", help="X.Y.Z or vX.Y.Z; the tag is vX.Y.Z")
    p_release.add_argument(
        "--notes", default="", help="a lead line above the generated notes, also in the tag"
    )
    p_release.add_argument(
        "--dry-run",
        action="store_true",
        help="run the checks, print the commands and the release notes, change nothing",
    )
    _command(
        sub,
        "badges",
        "print the README badges that fit the project and are missing, and those that "
        "contradict it; changes no file",
        _cmd_badges,
    )
    p_stats = _command(sub, "stats", "summarise the run history", _cmd_stats)
    p_stats.add_argument(
        "--by",
        choices=stats.BY,
        default="",
        help="one row per month, per revali version, per model of the first review round or per "
        "kind of change instead of per repository, with how the first rounds ended; for a month "
        "or a version a pipeline counts where its first history row is",
    )
    p_stats.add_argument(
        "--quality",
        action="store_true",
        help="another table: changes passed in one round, causes of failed validations, criteria "
        "without a test, how much test code, escaped bugs; `-` where nothing is recorded",
    )
    p_stats.add_argument(
        "--since",
        type=stats.since_date,
        default=None,
        metavar="YYYY-MM-DD",
        help="only the pipelines whose first history row is on or after this date",
    )
    p_stats.add_argument(
        "--repo",
        type=stats.repo_name,
        default=None,
        metavar="OWNER/NAME",
        help="only this repository (upper and lower case are the same)",
    )
    _command(sub, "version", "print the version", pipeline.cmd_version)
    return parser


def _cmd_init(args) -> int:
    from revali.project_init import cmd_init

    return cmd_init(args)


def _cmd_release(args) -> int:
    from revali.release import cmd_release

    return cmd_release(args)


def _cmd_badges(args) -> int:
    from revali.badges import cmd_badges

    return cmd_badges(args)


def _cmd_stats(args) -> int:
    return stats.cmd_stats(args)


def _tolerant_output() -> None:
    """A stage message can hold anything a tool printed (black's emoji); on a console or pipe
    whose encoding cannot represent it, print a replacement character rather than die."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(errors="replace")
            except (OSError, ValueError):
                pass


def main(argv=None) -> int:
    _tolerant_output()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except StateError as exc:  # a hand-edited or damaged state.json, from any command
        print(pipeline.state_error_line(exc))
        return EXIT_ERROR
    except ConfigError as exc:  # one no command handles: a damaged defaults.toml, say
        for problem in exc.problems:
            print("ERROR: %s" % problem)
        return EXIT_ERROR
    except KeyboardInterrupt:
        print("interrupted")
        return 1


if __name__ == "__main__":
    sys.exit(main())
