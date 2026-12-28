"""Save and restore the Claude Code sessions running in the tmux session ``claude``.

Usage::

    toolbox claude_sessions save               # remember the open sessions (run by a timer)
    toolbox claude_sessions list               # what is saved, and what would be restored
    toolbox claude_sessions restore [name...]  # reopen what is missing
    toolbox claude_sessions skip/unskip NAME   # exclude from / include in automatic restores
    toolbox claude_sessions forget NAME        # drop from the saved list
    toolbox claude_sessions install            # systemd user units: save every minute, restore at boot

Claude Code writes a record of every running session to ``~/.claude/sessions``.
``save`` matches those with the windows of the tmux session and stores them:

* open    sessions seen by the last save
* lost    the whole tmux session went away (killed, reboot): restored by default
* closed  one session ended while others went on: taken as deliberate, restored only by name
"""
import argparse
import contextlib
import fcntl
import glob
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time

from toolbox.claude_tmux import (TMUX_SESSION, TmuxError, new_window, session_exists, tmux,
                                 type_command, wait_for_shell)

MAX_CLOSED = 20
UNITS = ("toolbox-claude-save.service", "toolbox-claude-save.timer",
         "toolbox-claude-restore.service")


# ---------------------------------------------------------------- saved state

def _state_dir():
    base = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    return os.path.join(base, "toolbox")


def _state_path():
    return os.path.join(_state_dir(), "claude_sessions.json")


def load_state():
    state = {"tmux_created": None, "open": [], "lost": [], "closed": [], "skip": []}
    try:
        with open(_state_path(), encoding="utf-8") as fh:
            state.update(json.load(fh))
    except FileNotFoundError:
        pass
    return state


def store_state(state):
    tmp = _state_path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=1, ensure_ascii=False)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, _state_path())


@contextlib.contextmanager
def state_lock(wait=True):
    """Yields False if another process holds the lock and wait is off."""
    os.makedirs(_state_dir(), exist_ok=True)
    with open(_state_path() + ".lock", "w") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        except BlockingIOError:
            yield False
            return
        yield True


# ------------------------------------------------------- what is running now

def _claude_dir():
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")


def _proc_stat(pid):
    """(parent pid, start time) of a process, or None."""
    try:
        with open("/proc/%d/stat" % pid) as fh:
            fields = fh.read().rsplit(")", 1)[1].split()
        return int(fields[1]), fields[19]
    except (OSError, IndexError, ValueError):
        return None


def running_claudes():
    """Records of the interactive Claude Code processes that are alive."""
    records = []
    for path in glob.glob(os.path.join(_claude_dir(), "sessions", "*.json")):
        try:
            with open(path, encoding="utf-8") as fh:
                rec = json.load(fh)
            pid = int(rec["pid"])
            rec["sessionId"], rec["cwd"]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        stat = _proc_stat(pid)
        # the start time tells a live session from a reused pid
        if stat is None or str(rec.get("procStart", stat[1])) != stat[1]:
            continue
        if rec.get("kind", "interactive") == "interactive":
            records.append(rec)
    return records


def tmux_panes(session):
    """(creation time of the tmux session, {pane pid: pane info}); (None, {}) without one."""
    if not session_exists(session):
        return None, {}
    out = tmux("list-panes", "-s", "-t", "=" + session, "-F",
               "\t".join(["#{session_created}", "#{pane_pid}", "#{window_id}", "#{window_index}",
                          "#{automatic-rename}", "#{window_name}", "#{pane_title}"]), check=False)
    created, panes = None, {}
    for line in (out or "").split("\n"):
        parts = line.split("\t", 6)
        if len(parts) == 7:
            created = parts[0]
            panes[int(parts[1])] = {"window_id": parts[2], "window_index": int(parts[3]),
                                    "auto_rename": parts[4] == "1", "window_name": parts[5],
                                    "title": parts[6]}
    return created, panes


def _pane_of(pid, panes):
    while pid > 1:
        if pid in panes:
            return panes[pid]
        stat = _proc_stat(pid)
        if stat is None:
            return None
        pid = stat[0]
    return None


def conversation_dir(session_id, cwd):
    """Directory `claude --resume` must start in, or None if there is no conversation yet.

    Conversations are stored in a folder named after the directory they started
    in, which is not always the directory the session reports now.
    """
    paths = glob.glob(os.path.join(_claude_dir(), "projects", "*", session_id + ".jsonl"))
    folders = {os.path.basename(os.path.dirname(p)): p for p in paths}
    if not folders:
        return None

    def encode(directory):
        return re.sub(r"[^A-Za-z0-9]", "-", directory)

    if encode(cwd) in folders:
        return cwd
    for folder, path in folders.items():
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if '"cwd"' not in line:
                    continue
                try:
                    found = json.loads(line).get("cwd")
                except (ValueError, AttributeError):
                    continue
                if isinstance(found, str) and encode(found) == folder:
                    return found
    return cwd


def _entry(rec, pane, directory):
    title = re.sub(r"^\W+", "", pane["title"]).strip()
    named = rec.get("nameSource") == "user" and bool(rec.get("name"))
    return {
        "id": rec["sessionId"],
        "name": rec["name"] if named else title or rec.get("name") or rec["sessionId"][:8],
        "named": named,
        "dir": directory,
        "remote_control": bool(rec.get("bridgeSessionId")),
        "window_index": pane["window_index"],
        "window_name": pane["window_name"],
        "auto_rename": pane["auto_rename"],
        "seen_at": int(time.time()),
    }


# ---------------------------------------------------------------------- save

def _add(entries, new):
    """entries plus new ones, the later entry winning for the same conversation."""
    ids = {e["id"] for e in new}
    return [e for e in entries if e["id"] not in ids] + new


def save(session=TMUX_SESSION):
    with state_lock(wait=False) as locked:
        if not locked:   # a restore is running; it writes the state itself
            return None
        state = load_state()
        update(state, session)
        store_state(state)
        return state


def update(state, session):
    """Bring the state in line with what is running."""
    created, panes = tmux_panes(session)
    if created is None:
        # Killed or not started yet: exactly what the saved list is for.
        return
    running = running_claudes()
    known_dirs = {e["id"]: e["dir"] for e in state["open"]}
    now = []
    for rec in running:
        pane = _pane_of(int(rec["pid"]), panes)
        if pane is None:
            continue
        directory = known_dirs.get(rec["sessionId"]) or conversation_dir(rec["sessionId"], rec["cwd"])
        if directory:
            now = _add(now, [_entry(rec, pane, directory)])
    now_ids = {e["id"] for e in now}
    gone = [e for e in state["open"] if e["id"] not in now_ids]

    if state["tmux_created"] != created:
        state["lost"] = _add(state["lost"], gone)      # a new tmux session replaced the saved one
    else:
        # Just restored sessions need a while to start (or wait for an answer).
        windows = {p["window_id"] for p in panes.values()}
        starting = [e for e in gone if e.get("starting_in") in windows]
        gone = [e for e in gone if e not in starting]
        if len(gone) > 1 and not now and not starting:
            state["lost"] = _add(state["lost"], gone)  # all at once: not closed one by one
        else:
            stamp = int(time.time())
            state["closed"] = _add(state["closed"], [dict(e, closed_at=stamp) for e in gone])
        now += starting

    alive = {r["sessionId"] for r in running} | {e["id"] for e in now}
    state["tmux_created"] = created
    state["open"] = sorted(now, key=lambda e: e["window_index"])
    state["lost"] = [e for e in state["lost"] if e["id"] not in alive]
    state["closed"] = [e for e in state["closed"] if e["id"] not in alive][-MAX_CLOSED:]


# ------------------------------------------------------------------- restore

def matches(entry, name):
    return name == entry["name"] or (len(name) >= 8 and entry["id"].startswith(name))


def is_skipped(entry, state):
    return any(s["name"] == entry["name"] or s.get("id") == entry["id"] for s in state["skip"])


def missing(state, session):
    """Saved sessions that should be open but are not."""
    created, panes = tmux_panes(session)
    windows = {p["window_id"] for p in panes.values()}
    alive = {r["sessionId"] for r in running_claudes()}
    entries = _add(state["lost"], state["open"])
    return [e for e in entries if e["id"] not in alive
            and not (created is not None and created == state["tmux_created"]
                     and e.get("starting_in") in windows)]


def _wait_for_paths(entries, seconds):
    """After a boot the network storage may come up later than we do."""
    paths = {e["dir"] for e in entries}
    for rc in ("~/.tmux.conf", "~/.zshrc", "~/.bashrc", "~/.profile"):
        rc = os.path.expanduser(rc)
        if os.path.islink(rc):
            paths.add(rc)
    deadline = time.monotonic() + seconds
    while True:
        paths = {p for p in paths if not os.path.exists(p)}
        if not paths or time.monotonic() >= deadline:
            return
        time.sleep(2)


def resume_command(entry):
    command = ["claude", "--resume", entry["id"]]
    if entry["remote_control"]:
        command.append("--remote-control")
        if entry["named"]:
            command.append(entry["name"])
    return " ".join(shlex.quote(c) for c in command)


def restore(names=(), session=TMUX_SESSION, dry_run=False, wait=0):
    """Reopen sessions; return (restored entries, [(entry, reason not restored)])."""
    with state_lock():
        state = load_state()
        update(state, session)
        candidates = missing(state, session)
        if names:
            pool = _add([e for e in state["closed"]], candidates)
            unknown = [n for n in names if not any(matches(e, n) for e in pool)]
            if unknown:
                sys.exit("not found among the sessions that are not open: %s" % ", ".join(unknown))
            chosen = [e for e in pool if any(matches(e, n) for n in names)]
        else:
            chosen = [e for e in candidates if not is_skipped(e, state)]
        chosen.sort(key=lambda e: e["window_index"])
        if not dry_run:
            _wait_for_paths(chosen, wait)

        ready, failed = [], []
        for e in chosen:
            if not os.path.isdir(e["dir"]):
                failed.append((e, "directory not found: %s" % e["dir"]))
            elif conversation_dir(e["id"], e["dir"]) is None:
                failed.append((e, "conversation not found"))
            else:
                ready.append(e)
        if dry_run or not ready:
            return ready, failed

        panes = []
        for i, e in enumerate(ready):
            window, pane = new_window(session, e["window_name"], e["dir"],
                                      fixed_name=not e["auto_rename"])
            ready[i] = dict(e, starting_in=window)
            ready[i].pop("closed_at", None)
            panes.append(pane)
        ids = {e["id"] for e in ready}
        # What was open in a tmux session that is gone and is not reopened now stays "lost".
        created, live_panes = tmux_panes(session)
        if created != state["tmux_created"]:
            state["lost"] = _add(state["lost"], state["open"])
            state["open"] = []
        state["tmux_created"] = created
        state["open"] = _add(state["open"], ready)
        for key in ("lost", "closed"):
            state[key] = [e for e in state[key] if e["id"] not in ids]
        store_state(state)   # before starting them, so an interruption loses nothing

        for e, pane in zip(ready, panes):
            wait_for_shell(pane)
            type_command(pane, resume_command(e))
        return ready, failed


# ------------------------------------------------------------------- systemd

def _unit_dir():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, "systemd", "user")


def unit_files(python):
    run = '"%s" -m toolbox.claude_sessions' % python
    env = 'Environment="PATH=%s"\nEnvironment="LANG=%s"' % (
        os.path.dirname(shutil.which("tmux") or "/usr/bin/tmux") + ":%h/.local/bin:/usr/local/bin:/usr/bin:/bin",
        os.environ.get("LANG") or "C.UTF-8")
    return {
        UNITS[0]: """[Unit]
Description=Remember the open Claude Code sessions (toolbox)

[Service]
Type=oneshot
%s
ExecStart=%s save
LogLevelMax=notice
""" % (env, run),
        UNITS[1]: """[Unit]
Description=Remember the open Claude Code sessions every minute (toolbox)

[Timer]
OnCalendar=minutely
AccuracySec=10s

[Install]
WantedBy=timers.target
""",
        # KillMode=process: the tmux server started here must outlive the unit.
        UNITS[2]: """[Unit]
Description=Reopen the Claude Code sessions after a reboot (toolbox)

[Service]
Type=oneshot
RemainAfterExit=yes
KillMode=process
TimeoutStartSec=infinity
WorkingDirectory=%%h
%s
ExecStart=%s restore --wait 900

[Install]
WantedBy=default.target
""" % (env, run),
    }


def _systemctl(*args):
    res = subprocess.run(["systemctl", "--user", *args])
    if res.returncode != 0:
        sys.exit("systemctl --user %s failed" % " ".join(args))


def install():
    os.makedirs(_unit_dir(), exist_ok=True)
    for name, text in unit_files(sys.executable).items():
        with open(os.path.join(_unit_dir(), name), "w") as fh:
            fh.write(text)
    _systemctl("daemon-reload")
    _systemctl("enable", "--now", UNITS[1])
    _systemctl("enable", UNITS[2])   # only from the next boot on
    print("Sessions are saved every minute and reopened after a reboot.")
    linger = subprocess.run(["loginctl", "show-user", str(os.getuid()), "-p", "Linger"],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            universal_newlines=True).stdout.strip()
    if linger != "Linger=yes":
        print("Note: they are reopened at your first login, not at boot. To change that:\n"
              "  sudo loginctl enable-linger $USER")


def uninstall():
    subprocess.run(["systemctl", "--user", "disable", "--now", UNITS[1]])
    subprocess.run(["systemctl", "--user", "disable", UNITS[2]])
    for name in UNITS:
        with contextlib.suppress(FileNotFoundError):
            os.remove(os.path.join(_unit_dir(), name))
    _systemctl("daemon-reload")
    print("Removed. The saved list stays in %s" % _state_path())


# ----------------------------------------------------------------------- CLI

def _line(entry, status):
    home = os.path.expanduser("~")
    directory = entry["dir"]
    if directory == home or directory.startswith(home + "/"):
        directory = "~" + directory[len(home):]
    return "  %-8s %-26s %s  %s" % (status, entry["name"], entry["id"][:8], directory)


def print_list(session):
    with state_lock():
        state = load_state()
        update(state, session)
        store_state(state)
    gone = missing(state, session)
    gone_ids = {e["id"] for e in gone}
    is_open = [e for e in state["open"] if e["id"] not in gone_ids]
    sections = (("Open", "open", is_open), ("Not open, 'restore' reopens them", "missing", gone),
                ("Closed, 'restore NAME' reopens one", "closed", state["closed"]))
    empty = True
    for title, status, entries in sections:
        if entries:
            empty = False
            print("%s:" % title)
            for e in entries:
                print(_line(e, "skipped" if status != "closed" and is_skipped(e, state) else status))
    if state["skip"]:
        print("Not restored automatically: %s" % ", ".join(s["name"] for s in state["skip"]))
    if empty:
        print("No sessions saved.")


def change_skip(names, skip):
    with state_lock():
        state = load_state()
        entries = state["open"] + state["lost"] + state["closed"]
        for name in names:
            found = [e for e in entries if matches(e, name)]
            if skip:
                if not found:
                    sys.exit("no saved session called '%s'" % name)
                state["skip"] = [s for s in state["skip"] if s["name"] != found[0]["name"]]
                state["skip"].append({"name": found[0]["name"], "id": found[0]["id"]})
            else:
                kept = [s for s in state["skip"] if s["name"] != name
                        and not any(s.get("id") == e["id"] for e in found)]
                if len(kept) == len(state["skip"]):
                    sys.exit("'%s' is not skipped" % name)
                state["skip"] = kept
        store_state(state)


def forget(names, session):
    with state_lock():
        state = load_state()
        update(state, session)
        gone_ids = {e["id"] for e in missing(state, session)}
        pool = [e for e in state["open"] + state["lost"] + state["closed"]
                if e["id"] in gone_ids or e in state["closed"]]
        drop = set()
        for name in names:
            found = {e["id"] for e in pool if matches(e, name)}
            if not found:
                sys.exit("not found among the sessions that are not open: %s" % name)
            drop |= found
        for key in ("open", "lost", "closed"):
            state[key] = [e for e in state[key] if e["id"] not in drop]
        store_state(state)


def main():
    parser = argparse.ArgumentParser(
        prog="toolbox claude_sessions",
        description="Save and restore the Claude Code sessions of the tmux session '%s'."
                    % TMUX_SESSION)
    parser.add_argument("--tmux-session", default=TMUX_SESSION, help=argparse.SUPPRESS)
    sub = parser.add_subparsers(dest="command", metavar="command")
    sub.required = True
    sub.add_parser("save", help="remember the sessions that are open now")
    sub.add_parser("list", help="show the saved sessions")
    p = sub.add_parser("restore", help="reopen the sessions that are missing")
    p.add_argument("names", nargs="*", metavar="NAME",
                   help="only these (name or id); also finds closed and skipped ones")
    p.add_argument("-n", "--dry-run", action="store_true", help="only show what would be reopened")
    p.add_argument("--wait", type=float, default=0, metavar="SECONDS",
                   help="wait this long for missing directories (network storage after a boot)")
    for name, text in (("skip", "don't restore these automatically"),
                       ("unskip", "restore them automatically again"),
                       ("forget", "drop sessions that are not open from the saved list")):
        p = sub.add_parser(name, help=text)
        p.add_argument("names", nargs="+", metavar="NAME")
    sub.add_parser("install", help="save every minute and restore at boot (systemd user units)")
    sub.add_parser("uninstall", help="remove the systemd units")
    args = parser.parse_args()

    try:
        if args.command == "save":
            save(args.tmux_session)
        elif args.command == "list":
            print_list(args.tmux_session)
        elif args.command == "restore":
            done, failed = restore(args.names, args.tmux_session, args.dry_run, args.wait)
            if done:
                print("Would reopen:" if args.dry_run else "Reopened:")
                for e in done:
                    print(_line(e, ""))
            for e, reason in failed:
                print("Not reopened: %s (%s)" % (e["name"], reason), file=sys.stderr)
            if not done and not failed:
                print("Nothing to restore.")
            elif done and not args.dry_run:
                print("Show them with: tmux attach -t %s" % args.tmux_session)
            if failed:
                sys.exit(1)
        elif args.command in ("skip", "unskip"):
            change_skip(args.names, args.command == "skip")
        elif args.command == "forget":
            forget(args.names, args.tmux_session)
        elif args.command == "install":
            install()
        else:
            uninstall()
    except TmuxError as exc:
        sys.exit(str(exc))


if __name__ == "__main__":
    main()
