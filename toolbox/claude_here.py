"""Start a Claude Code session for the current directory in a tmux window.

Usage::

    claude_here [<session_name>] [-- <extra claude args>]

Opens a new window in the tmux session ``claude`` (created if missing), runs
``claude`` there with Remote Control enabled, and shows the window.
"""
import argparse
import os
import re
import shlex
import shutil
import sys

from toolbox.claude_tmux import (TMUX_SESSION, TmuxError, new_window, session_exists, tmux,
                                 type_command, wait_for_shell)


def unique_name(name, existing):
    """'.' and ':' have a special meaning in tmux targets; add -2, -3, ... if taken."""
    base = name = re.sub(r"[.:]", "_", name)
    i = 2
    while name in existing:
        name = "%s-%d" % (base, i)
        i += 1
    return name


def start(name, directory, extra_args=(), session=TMUX_SESSION):
    """Open the window and launch claude; return (window_id, final name)."""
    existing = []
    if session_exists(session):
        existing = tmux("list-windows", "-t", "=" + session, "-F", "#{window_name}").split("\n")
    name = unique_name(name, existing)
    window, pane = new_window(session, name, directory)
    wait_for_shell(pane)
    command = ["claude", "-n", name, "--remote-control", name, *extra_args]
    type_command(pane, " ".join(shlex.quote(c) for c in command))
    return window, name


def show(window, session=TMUX_SESSION):
    tmux("select-window", "-t", window)
    if os.environ.get("TMUX"):
        tmux("switch-client", "-t", window)
    elif sys.stdout.isatty():
        os.execvp("tmux", ["tmux", "attach-session", "-t", "=" + session])


def main():
    argv = sys.argv[1:]
    extra = []
    if "--" in argv:
        split = argv.index("--")
        argv, extra = argv[:split], argv[split + 1:]
    parser = argparse.ArgumentParser(
        prog="claude_here", usage="%(prog)s [<session_name>] [-- <extra claude args>]",
        description="Start Claude Code for the current directory in a new window of the "
                    "tmux session '%s', with Remote Control enabled." % TMUX_SESSION)
    parser.add_argument("session_name", nargs="?",
                        help="defaults to the current directory name")
    args = parser.parse_args(argv)

    if not shutil.which("claude"):
        sys.exit("claude not found in PATH")
    directory = os.environ.get("PWD") or os.getcwd()
    if not os.path.isdir(directory) or not os.path.samefile(directory, os.getcwd()):
        directory = os.getcwd()
    name = args.session_name or os.path.basename(directory) or "root"
    try:
        window, name = start(name, directory, extra)
        print("Started claude '%s' in %s (tmux %s:%s)" % (name, directory, TMUX_SESSION, name),
              flush=True)
        show(window)
    except TmuxError as exc:
        sys.exit(str(exc))


if __name__ == "__main__":
    main()
