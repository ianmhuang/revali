"""Which lines of revali/ the test suite runs.

    python tools/line_coverage.py [-j N] [--root DIR] [names ...]

Runs the suite (or the named tests) with tests/run_parallel.py while every Python process that
comes of it notes the lines of revali/ it runs, so what a test only starts as a process counts
too. Prints the share of the lines that ran and, per file, the ones that did not. DIR is the
checkout to measure, this one by default; nothing in it is changed.

Exit 0 with the figures; 1 when a test fails (there are no figures then), or when this Python is
older than 3.12 and has no `sys.monitoring`. Standard library only.

The figure says that a line ran, not that a test checks what it does. Code for another system than
the one this runs on counts as not run.
"""

import argparse
import collections
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_ENV = "REVALI_COVERAGE_OUT"
PACKAGE_ENV = "REVALI_COVERAGE_PACKAGE"
REMOVE_TRIES, REMOVE_PAUSE_S = 10, 0.5

# Written as sitecustomize.py to a folder on PYTHONPATH, which Python imports at every start. It
# keeps its own references, since tests replace functions of `os`, and writes each line at once,
# since a process can end without a chance to. DISABLE: each line is reported once per process.
HOOK = """import os
import sys

_out, _packages = os.environ.get("%(out)s"), os.environ.get("%(package)s")
if _out and _packages and hasattr(sys, "monitoring"):
    _m, _write, _getpid, _open = sys.monitoring, os.write, os.getpid, os.open
    _normcase, _sep = os.path.normcase, os.sep
    _prefixes = tuple(_normcase(p) + _sep for p in _packages.split(os.pathsep))
    _flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND
    _state = {"pid": None, "fd": -1}

    def _line(code, line):
        name = _normcase(code.co_filename)
        for prefix in _prefixes:
            if name.startswith(prefix):
                try:
                    if _state["pid"] != _getpid():  # the first line, or a fork
                        path = "%%s%%s%%d-%%d" %% (_out, _sep, _getpid(), id(_state))
                        _state["fd"] = _open(path, _flags, 0o644)
                        _state["pid"] = _getpid()
                    row = "%%s:%%d\\n" %% (name[len(prefix):].replace(_sep, "/"), line)
                    _write(_state["fd"], row.encode("utf-8", "surrogateescape"))
                except OSError:
                    _state["pid"] = None
                break
        return _m.DISABLE

    _m.use_tool_id(_m.COVERAGE_ID, "revali line coverage")
    _m.register_callback(_m.COVERAGE_ID, _m.events.LINE, _line)
    _m.set_events(_m.COVERAGE_ID, _m.events.LINE)
""" % {"out": OUT_ENV, "package": PACKAGE_ENV}


def code_lines(code):
    """The lines of a compiled file that can run. Python 3.14 compiles annotations to a function
    of their own, which runs only for someone who asks for them, so those do not count."""
    found = {line for _, _, line in code.co_lines() if line}
    for const in code.co_consts:
        if hasattr(const, "co_lines") and const.co_name != "__annotate__":
            found |= code_lines(const)
    return found


def lines_run(folder):
    """{file under revali/, as `a/b.py`: the lines some process ran}."""
    ran = collections.defaultdict(set)
    for name in os.listdir(folder):
        with open(os.path.join(folder, name), encoding="utf-8", errors="replace") as fh:
            for row in set(fh):
                path, _, line = row.strip().rpartition(":")
                if line.isdigit():  # a process killed while it wrote leaves half a row
                    ran[path].add(int(line))
    return ran


def ranges(lines):
    """`1-3, 7` for [1, 2, 3, 7]."""
    spans = []
    for line in lines:
        if spans and spans[-1][1] == line - 1:
            spans[-1][1] = line
        else:
            spans.append([line, line])
    return ", ".join(str(a) if a == b else "%d-%d" % (a, b) for a, b in spans)


def report(package, ran):
    """The lines to print."""
    rows, total = [], 0
    for base, folders, names in os.walk(package):
        folders.sort()
        for name in sorted(names):
            if not name.endswith(".py"):
                continue
            path = os.path.join(base, name)
            rel = os.path.relpath(path, package).replace(os.sep, "/")
            with open(path, "rb") as fh:
                lines = code_lines(compile(fh.read(), path, "exec"))
            missed = sorted(lines - ran.get(os.path.normcase(rel).replace(os.sep, "/"), set()))
            total += len(lines)
            rows.append((len(missed), len(lines), rel, ranges(missed)))
    hit = total - sum(row[0] for row in rows)
    share = 100.0 * hit / total if total else 0.0
    out = ["%d of %d lines of revali/ ran: %.1f%%" % (hit, total, share)]
    for missed, lines, rel, which in sorted(rows, key=lambda row: (-row[0], row[2])):
        if missed:
            out.append("%5d of %5d not run  revali/%s  %s" % (missed, lines, rel, which))
    return out


def remove(folder):
    """Delete the temporary folder. Windows refuses while a process that outlived the suite still
    has its file there open: wait a few seconds for it, then say what is left."""
    for left in reversed(range(REMOVE_TRIES)):
        shutil.rmtree(folder, ignore_errors=True)
        if not os.path.exists(folder):
            return
        if left:
            time.sleep(REMOVE_PAUSE_S)
    print("could not delete %s: a process still uses it" % folder, file=sys.stderr)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Which lines of revali/ the test suite runs.")
    parser.add_argument("-j", "--jobs", type=int, help="worker processes, as for the suite")
    parser.add_argument("--root", default=ROOT, metavar="DIR", help="the checkout to measure")
    parser.add_argument("names", nargs="*", help="test names; the whole suite by default")
    args = parser.parse_args(argv)
    if not hasattr(sys, "monitoring"):
        version = sys.version.split()[0]
        print("this needs Python 3.12 or newer, this is %s" % version, file=sys.stderr)
        return 1
    root = os.path.abspath(args.root)
    package, tests = os.path.join(root, "revali"), os.path.join(root, "tests")
    if not (os.path.isdir(package) and os.path.isdir(tests)):
        print("no revali/ and tests/ in %s" % root, file=sys.stderr)
        return 1
    runner = os.path.join(ROOT, "tests", "run_parallel.py")
    command = [sys.executable, runner, "-s", tests, "-t", root]
    if args.jobs is not None:
        command += ["-j", str(args.jobs)]
    tmp = tempfile.mkdtemp(prefix="revali-coverage-")
    try:
        hook, out = os.path.join(tmp, "hook"), os.path.join(tmp, "out")
        os.mkdir(hook)
        os.mkdir(out)
        with open(os.path.join(hook, "sitecustomize.py"), "w", encoding="utf-8") as fh:
            fh.write(HOOK)
        env = dict(os.environ)
        env[OUT_ENV] = out
        # a process started in the checkout names it by its real path
        env[PACKAGE_ENV] = os.pathsep.join(dict.fromkeys([package, os.path.realpath(package)]))
        env["PYTHONPATH"] = os.pathsep.join(filter(None, [hook, env.get("PYTHONPATH")]))
        if subprocess.run(command + args.names, cwd=root, env=env).returncode != 0:
            print("the suite failed, so there is no coverage to give", file=sys.stderr)
            return 1
        print("\n".join(report(package, lines_run(out))))
    finally:
        remove(tmp)
    return 0


if __name__ == "__main__":
    sys.exit(main())
