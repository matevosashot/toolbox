import sys
import toolbox
from toolbox import update as _update
from toolbox.teleserver import main as _teleserver_main
from toolbox.tasker.worker import main as _worker_main
from toolbox.telesend_data import main as _telesend_data_main
from toolbox.scripts import get_claude_cwd as _get_claude_cwd
from toolbox.claude_notify_hook import main as _claude_notify_hook_main
from toolbox.claude_here import main as _claude_here_main
from toolbox.claude_sessions import main as _claude_sessions_main
from toolbox.sbash import main as _sbash_main


# Simple function commands: called with positional args and --key=value kwargs.
COMMANDS = {
    "git_info": toolbox.git_info,
    "local_ip": toolbox.get_local_ip,
    "get-claude-cwd": _get_claude_cwd,
}

# Subcommands that own their own argparse.  sys.argv[1] (the subcommand name)
# is stripped before they are invoked so their parsers see a clean argv.
SUBCOMMANDS = {
    "teleserver": _teleserver_main,
    "worker": _worker_main,
    "telesend-data": _telesend_data_main,
    "claude_notify_hook": _claude_notify_hook_main,
    "claude_here": _claude_here_main,
    "claude_sessions": _claude_sessions_main,
    "sbash": _sbash_main,
}


# Options of toolbox itself, given instead of a command.
OPTIONS = {
    "--version": _update.show_version,
    "--upgrade": _update.upgrade,
    "--update": _update.upgrade,
}


def _parse_args(raw):
    """Split raw CLI tokens into positional args and keyword kwargs."""
    args, kwargs = [], {}
    for token in raw:
        if token.startswith("--"):
            key, _, value = token[2:].partition("=")
            kwargs[key] = value
        else:
            args.append(token)
    return args, kwargs


def main():
    all_commands = {**COMMANDS, **SUBCOMMANDS}

    if len(sys.argv) == 2 and sys.argv[1] in OPTIONS:
        try:
            OPTIONS[sys.argv[1]]()
        except _update.UpdateError as exc:
            sys.exit("toolbox: %s" % exc)
        return

    if len(sys.argv) < 2 or sys.argv[1] not in all_commands:
        print("Usage: toolbox <command> [args...]")
        print(f"Commands: {', '.join(all_commands)}")
        print(f"Options: {', '.join(OPTIONS)}")
        sys.exit(1)

    command = sys.argv[1]

    if command in SUBCOMMANDS:
        # Remove the subcommand token so the subcommand's argparse sees sys.argv[1:]
        sys.argv = [sys.argv[0], *sys.argv[2:]]
        SUBCOMMANDS[command]()
    else:
        args, kwargs = _parse_args(sys.argv[2:])
        result = COMMANDS[command](*args, **kwargs)
        if result is not None:
            print(result)
