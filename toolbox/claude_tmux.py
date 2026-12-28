"""tmux helpers shared by ``claude_here`` and ``claude_sessions``."""
import os
import subprocess
import time

TMUX_SESSION = "claude"


class TmuxError(RuntimeError):
    pass


def _env():
    # If this call starts the tmux server, its environment is inherited by every
    # later window: don't leak the markers of a Claude Code session we run in.
    return {k: v for k, v in os.environ.items()
            if k != "CLAUDECODE" and not k.startswith("CLAUDE_CODE_")}


def tmux(*args, check=True):
    """Run a tmux command and return its stdout (None if it failed and not check)."""
    try:
        res = subprocess.run(["tmux", *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             universal_newlines=True, env=_env())
    except FileNotFoundError:
        raise TmuxError("tmux not found in PATH")
    if res.returncode != 0:
        if check:
            raise TmuxError("tmux %s: %s" % (args[0], res.stderr.strip()))
        return None
    return res.stdout.rstrip("\n")


def session_exists(session):
    return tmux("has-session", "-t", "=" + session, check=False) is not None


def new_window(session, name, directory, fixed_name=True):
    """Open a window (creating the session if needed); return (window_id, pane_id)."""
    fmt = "#{window_id} #{pane_id}"
    if session_exists(session):
        out = tmux("new-window", "-d", "-t", "=%s:" % session, "-n", name,
                   "-c", directory, "-P", "-F", fmt)
    else:
        out = tmux("new-session", "-d", "-s", session, "-n", name,
                   "-c", directory, "-P", "-F", fmt)
    window, pane = out.split()
    # -n turns automatic-rename off for the window; keep that explicit
    if fixed_name:
        tmux("set-window-option", "-t", window, "automatic-rename", "off")
    else:
        tmux("set-window-option", "-u", "-t", window, "automatic-rename")
    return window, pane


def wait_for_shell(pane, timeout=30.0):
    """Wait until the shell of a new pane shows a prompt that stopped changing.

    Keys typed while the shell is still starting can be swallowed by its startup.
    """
    deadline = time.monotonic() + timeout
    previous = None
    while time.monotonic() < deadline:
        text = tmux("capture-pane", "-p", "-t", pane, check=False)
        if text is None:
            return False
        if text.strip() and text == previous:
            return True
        previous = text
        time.sleep(0.3)
    return False


def type_command(pane, command):
    """Type a command into the pane's shell, so the window survives when it exits."""
    tmux("send-keys", "-t", pane, "-l", command)
    tmux("send-keys", "-t", pane, "Enter")
