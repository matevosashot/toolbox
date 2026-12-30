# toolbox

A lightweight Python utility package for machine and git introspection.

## Table of Contents

- [Installation](#installation)
- [Functions](#functions)
  - `[git_info()](#git_infodirectory-none)`
  - `[get_launch_info()](#get_launch_infostring-true)`
  - `[get_hostname()](#get_hostname)`
  - `[get_local_ip()](#get_local_ip)`
- [CLI Scripts](#cli-scripts)
  - `[telesend](#telesend)`
  - `[telesend-data](#telesend-data)`
  - `[pingservers](#pingservers)`
  - `[teleserver](#teleserver)`
  - `[toolbox claude_notify_hook](#toolbox-claude_notify_hook)` — Claude Code Telegram notifications
  - `[claude_here](#claude_here)` — start Claude Code in a tmux window
  - `[toolbox claude_sessions](#toolbox-claude_sessions)` — reopen Claude Code sessions after a kill or reboot
  - `[sbash](#sbash)` — describe a command in words, review it, run it in your shell
  - `[toolbox worker](#toolbox-worker)` — file-system task queue ([full docs](docs/tasker.md))
- [Path utilities](#path-utilities)
  - `[get_versions()](#get_versionspath)`
  - `[path_versioned()](#path_versionedpath-versionnext-before_extensionfalse)`
  - `[makedir_versioned()](#makedir_versionedpath)`
- [sys.path utilities](#syspath-utilities)
  - `[update()](#updatedepth1-ancestor_namenone)`
  - `[find_in_path()](#find_in_pathpath)`
- [Logging utilities](#logging-utilities)
  - `[setup_loggers()](#setup_loggers)`
  - `[report_errors()](#report_errorsfunc--raise_errorfalse-logger)`
  - `[get_telegram_handler()](#get_telegram_handlerchat_id-)`
  - `[get_file_handler()](#get_file_handlerpathnone-levelloggininfo-modea)`

---

## Installation

```bash
pip install git+https://github.com/matevosashot/toolbox
```

or (for development)

```bash
pip install -e .
```

### Updating

```bash
toolbox --version     # show the version, check for a newer one and offer to install it
toolbox --upgrade     # or --update: install the latest version from GitHub
```

`--version` only asks in a terminal; in scripts it prints what is available. `--upgrade` updates the Python environment `toolbox` runs from, and does nothing if the latest commit is installed. An editable installation is left alone: update its checkout with `git pull`.

## Functions

### `git_info(directory=None)`

Returns the current git branch and commit hash for a given directory.

```python
import toolbox

branch, commit = toolbox.git_info(directory="./")
# ('main', 'a3f5c2d...')
```

```bash
$ toolbox git_info ./
$ toolbox git_info --directory="./"
```

---

### `get_launch_info(string=True)`

Returns information about the current process: interpreter path, timestamp, command-line arguments, hostname, local IP, and git branch/commit if available.

```python
import toolbox

print(toolbox.get_launch_info())
# python ['script.py']
# 2026-03-26 10:00:00
# Env: /usr/bin/python3
# Git branch: main, a3f5c2d...
# Host: my-machine 192.168.1.10
```

Pass `string=False` to get a dict instead:

```python
info = toolbox.get_launch_info(string=False)
# {
#   'interpreter': '/usr/bin/python3',
#   'datetime': datetime(...),
#   'args': ['script.py'],
#   'hostname': 'my-machine',
#   'local_ip': '192.168.1.10',
#   'git_branch': 'main',
#   'git_commit': 'a3f5c2d...'
# }
```

---

### `get_hostname()`

Returns the hostname of the current machine.

```python
import toolbox

toolbox.get_hostname()
# 'my-machine'
```

---

### `get_local_ip()`

Returns the local IP address of the current machine.

```python
import toolbox

toolbox.get_local_ip()
# '192.168.1.10'
```

---

## CLI Scripts

### `telesend`

Sends a Telegram message from the command line. The message is prefixed with the current hostname and timestamp. Requires the `TELEGRAM_BOT_TOKEN` environment variable to be set.

```bash
telesend "deployment finished on node-3"
```

Output in Telegram:

```
*my-machine*  `2026-03-29 14:00:00` 🔵
deployment finished on node-3
```

---

### `telesend-data`

Sends a file (image, video, audio, or any document) to a Telegram chat. The endpoint is picked automatically from the file's MIME type:


| Extension / MIME        | Endpoint       | Compression            |
| ----------------------- | -------------- | ---------------------- |
| `image/*` (jpg, png, …) | `sendPhoto`    | Re-encoded by Telegram |
| `video/*` (mp4, …)      | `sendVideo`    | Re-encoded by Telegram |
| `audio/*` (mp3, wav, …) | `sendAudio`    | Kept if compatible     |
| anything else           | `sendDocument` | None — byte-perfect    |


Pass `--asfile` to force `sendDocument` for any input — useful for sending images or videos without Telegram's lossy re-encoding.

```bash
telesend-data <file> [caption...] [--asfile] [--no-header] [--chat_id=<id>] [--thread_id=<id>]
```


| Argument           | Description                                                                                                                                      |
| ------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------- |
| `file`             | Path to the file to send.                                                                                                                      |
| `caption`          | Optional caption text (everything after the file path).                                                                                        |
| `--asfile`         | Send as document, no compression, no data loss.                                                                                                |
| `--no-header`      | Omit the `*hostname* *ip*` / timestamp header from the caption.                                                                                |
| `--chat_id=<id>`   | Destination chat. Named shortcut (`default`, `log`, `train`, `claude`) or a raw numeric id. May embed a topic as `<id>:<thread_id>`. Default: `default`. |
| `--thread_id=<id>` | Message thread (topic) id to send into. Overrides any `:<thread_id>` embedded in `--chat_id`. Default: none.                                    |


Requires the `TELEGRAM_BOT_TOKEN` environment variable to be set.

```bash
# Compressed photo with auto header + caption (goes to 'default')
telesend-data screenshot.png "loss curve at epoch 42"

# Lossless original PNG, no header
telesend-data screenshot.png --asfile --no-header

# Video — auto-detected, sent to the 'claude' chat
telesend-data demo.mp4 "build worked" --chat_id=claude

# Raw numeric chat id
telesend-data report.pdf --chat_id=-1001234567890

# Into a specific topic/thread (id 42) of the 'claude' chat
telesend-data demo.mp4 "build worked" --chat_id=claude:42
```

---

### `pingservers`

Continuously pings a list of servers at a given interval. If any server becomes unreachable, it sends a Telegram alert via `telesend` and exits.

```bash
pingservers [interval] <server1> <server2> [...]
```


| Argument   | Description                                      |
| ---------- | ------------------------------------------------ |
| `interval` | Optional. Ping interval in seconds (default: 60) |
| `server`   | One or more hostnames or IP addresses to monitor |


```bash
# Ping two servers every 30 seconds
pingservers 30 192.168.1.1 192.168.1.2

# Use default 60-second interval
pingservers my-server-1 my-server-2
```

---

### `teleserver`

A Telegram remote shell. Polls a Telegram channel for messages that start with a configurable prefix (`$` by default), executes them as shell commands on the local machine, and sends the output back to the channel.

```bash
toolbox teleserver [--chat_id log] [--prefix '$'] [--poll_interval 1] [--timeout 30] [--log_path ~/logs/]
```


| Argument          | Default               | Description                                                                 |
| ----------------- | --------------------- | --------------------------------------------------------------------------- |
| `--chat_id`       | `log`                 | Channel to listen on. Named shortcuts: `log`, `train`. Or a raw numeric ID. Append `:<thread_id>` to scope to a topic, e.g. `log:42`. |
| `--token`         | `$TELEGRAM_BOT_TOKEN` | Telegram bot token.                                                         |
| `--prefix`        | `$`                   | Message prefix that marks a command. Both `$cmd` and `$ cmd` are accepted.  |
| `--poll_interval` | `1.0`                 | Seconds between polling cycles.                                             |
| `--timeout`       | `30`                  | Maximum seconds a shell command may run before being killed.                |
| `--log_path`      | `~/logs/`             | Directory (or `.log` file path) for log output.                             |


**Usage — in the Telegram channel:**

```
$ ls -la
$ df -h
$ cat /etc/hostname
```

**Sensitive-command guard**

Commands matching destructive patterns (`rm`, `dd`, `sudo`, `kill`, `shutdown`, `mv`, `chmod`, `chown`, etc.) are blocked on the first send. The bot replies asking you to send the exact same message again within 60 seconds to confirm:

```
You:  $ rm old_checkpoint.pt
Bot:  ⚠ WARNING: sensitive command detected.
      Send again to confirm (60s window):
      $ rm old_checkpoint.pt

You:  $ rm old_checkpoint.pt   ← confirmed, executes
```

Sending any other command before confirming cancels the pending operation silently.

---

### `toolbox claude_notify_hook`

Claude Code hook that sends a Telegram message (via the `claude` chat by default) when a turn finishes after a long run, or when Claude needs your input. Hook JSON is read from stdin.

| Mode     | Claude hook        | Behaviour |
|----------|--------------------|-----------|
| `start`  | `UserPromptSubmit` | Records the time of your last message (`/tmp/claude_start_<session_id>`). |
| `stop`   | `Stop`             | Notifies if the turn took longer than the threshold (default 60 s). |
| `notify` | `Notification`     | Notifies when Claude needs you (permission prompt, question). Ignores `idle_prompt` (Claude idle after finishing) and `auth_success` by default. The message shows the type, e.g. `input needed (permission_prompt)`, and every event is logged to `/tmp/claude_notify.log` (time, session, type, message, sent/ignored). |
| `statusline` | `statusLine`   | Saves Claude's cost and model to `/tmp/claude_state_<session_id>.json` (hooks don't receive them) and prints `<model> • $<cost>`. |

Message (Telegram Markdown):

```
✅ <session title>
3m 53s • $0.42($3.18) • Sonnet 5.5 • <hostname>
/path/to/session/cwd
<session id>
open            <- link to https://claude.ai/code/session_<id>, only if Remote Control is on
```

The cost is `this turn($session total)` as reported by Claude Code through the statusline command; the cost and model are omitted if the `statusLine` hook isn't configured. The `open` link is built from the `bridge-session` entry Claude Code writes to the transcript once Remote Control is enabled for the session; it is omitted otherwise (and can be stale if Remote Control was turned off again). `⏳ <title> — input needed` is used for `notify`. The title is the `/rename` name if set, otherwise Claude's auto-generated title, otherwise `untitled`. Errors never block Claude (the hook always exits 0).

**Options** (precedence: CLI flags > config file > defaults):

| Flag | Config key | Default | Meaning |
|------|-----------|---------|---------|
| `--threshold SECONDS` | `threshold` | `60` | Minimum turn duration for `stop`. |
| `--exclude DIR` (repeatable) | `exclude_dirs` | none | Skip sessions whose cwd is `DIR` or inside it. Flag values are added to the file's list. |
| `--ignore-type TYPE` (repeatable) | `ignore_types` | `idle_prompt`, `auth_success` | Notification types `notify` ignores; replaces the default list. |
| `--chat NAME` | `chat` | `claude` | Chat shortcut or id (see `telesend-data --chat_id`). |
| `--config PATH` | – | `~/.claude/claude_notify_hook.json` | Config file location. |

```json
{"threshold": 60, "exclude_dirs": ["~/scratch", "/data/tmp"], "chat": "claude"}
```

**Claude settings** — add the hooks block from [docs/claude_settings_template.json](docs/claude_settings_template.json) to `~/.claude/settings.json`:

```json
{
  "hooks": {
    "Notification":     [{"matcher": "", "hooks": [{"type": "command", "command": "toolbox claude_notify_hook notify"}]}],
    "UserPromptSubmit": [{"hooks": [{"type": "command", "command": "toolbox claude_notify_hook start"}]}],
    "Stop":             [{"hooks": [{"type": "command", "command": "toolbox claude_notify_hook stop --threshold 60 --exclude ~/scratch"}]}]
  },
  "statusLine": {"type": "command", "command": "toolbox claude_notify_hook statusline"}
}
```

Requires `TELEGRAM_BOT_TOKEN` (see `toolbox.configs.telegram`). Running sessions need `/hooks` or a restart to pick up changes.

---

### `claude_here`

Starts Claude Code for the current directory in a new window of the tmux session `claude` (created if missing), with Remote Control enabled, and shows the window. The window stays open when Claude exits. Also available as `toolbox claude_here`.

```bash
claude_here [<session_name>] [-- <extra claude args>]

claude_here                        # named after the current directory
claude_here training -- --model opus
```

If a window with that name exists, `-2`, `-3`, … is added.

---

### `toolbox claude_sessions`

Remembers the Claude Code sessions open in the tmux session `claude` and reopens them, each in its own window and directory with its conversation, after the tmux session was killed or the machine rebooted. Linux only.

```bash
toolbox claude_sessions install     # once per machine: save every minute, restore at boot
toolbox claude_sessions restore     # after killing the tmux session by accident
```

| Command | Behaviour |
|---------|-----------|
| `list` | Shows the saved sessions: open, missing, closed, skipped. |
| `restore [NAME...]` | Reopens the missing sessions, or only the named ones. Never opens a session twice. `--dry-run` only shows them; `--wait SECONDS` waits for directories on network storage. |
| `skip NAME...` / `unskip NAME...` | Leaves sessions out of automatic restores, or includes them again. |
| `forget NAME...` | Drops sessions that are not open from the list. |
| `save` | Saves the open sessions (the timer runs this). |
| `install` / `uninstall` | Adds or removes the systemd user units. |

`NAME` is the session name or the start of its id (8+ characters).

- **One session closed, others still open:** taken as deliberate. It is not reopened automatically; `restore NAME` brings it back.
- **The whole tmux session gone:** the last list is kept, also if you start a new `claude` tmux session before restoring.
- **What comes back:** the conversation, idle. An unfinished reply and background commands are lost, and so are extra `claude` flags (such as `--model`). Remote Control is turned on again if it was on.
- Sessions opened less than a minute before the kill may not be saved yet.
- For a restore at boot rather than at first login: `sudo loginctl enable-linger $USER`.

The list is in `~/.local/state/toolbox/claude_sessions.json`.

---

### `sbash`

Smart bash: describe what you need, Claude suggests the command, you review it, and it runs in your current shell. Needs [Claude Code](https://claude.com/claude-code), logged in (no API key).

```bash
sbash list the running system services
sbash copy all the images from here to ~/pictures
sbash                              # asks for the request; nothing needs quoting
sbash -b which service uses port 8080 and how do I restart it
```

**Setup**, once per machine: add the line to the end of `~/.zshrc` or `~/.bashrc` and open a new shell. If the file is shared between machines, put `command -v sbash >/dev/null &&` in front, for those without `sbash`.

```bash
eval "$(command sbash --init zsh)"     # or: --init bash
```

This defines a shell function. A program cannot run anything in the shell that started it, so without the function `sbash` only prints this line.

| Key | Action |
|-----|--------|
| `Enter` | Runs the command in your shell: `cd`, `export`, aliases and `sudo` work as if you had typed it. It is added to the history. |
| `e` | Edits the command in the line (in `$EDITOR` if it has several lines), then shows the keys again. |
| `p` | Asks what to change and suggests again. Claude remembers the conversation and your edits. |
| `q`, `Esc`, `Ctrl-C` | Cancels. Nothing runs. |

| Option | Behaviour |
|--------|-----------|
| `-b`, `--allow-bash` | Lets Claude run commands to look at the system before it suggests one. Each of them is shown. |
| `-m`, `--model MODEL` | Claude model. Default: `$SBASH_MODEL`, or `sonnet`. |

Options go before the request.

**What Claude can access**

- **By default:** no tools, so it cannot read files or run commands. It gets your request, the names of the files in the current directory (up to 300, hidden ones included), and what Claude Code always adds: the path of the directory, the system, the shell, and the email of your Claude account. Your hooks, `CLAUDE.md`, MCP servers and skills are not loaded, and the conversation is not saved.
- **With `-b`:** it can run commands, so it can also read files. It is told only to look, `sudo` is refused, and Claude Code's auto mode checks each command. This is not a sandbox: it can still write files. Your own permission rules are not loaded.

**Good to know**

- The shell reads your request first. Quote it, or run `sbash` alone, if it has `'`, `"`, `&`, `|`, `;`, `<`, `>`, `(`, `$`, `!`, `#` or a backtick; in bash also `*` and `?`.
- The command runs inside a function, so variables made with `declare` or `typeset` are gone afterwards. `X=1` and `export X=1` stay.
- A command that deletes or overwrites usually comes with a warning. The warning is written by Claude: read the command too.

---

### `toolbox worker`

Runs a [tasker](docs/tasker.md) worker — a file-system based task queue
where each task is a bash script in a shared `pending/` directory.
Workers race to claim scripts via atomic `os.rename`, run them, and
move them into `completed/` or `failed/` based on the exit code.

```bash
toolbox worker --task-base-path /shared/jobs --loop
```


| Argument                 | Default                                   | Description                                                     |
| ------------------------ | ----------------------------------------- | --------------------------------------------------------------- |
| `--task-base-path`, `-p` | `$TASK_BASE_PATH`                         | Root directory containing `pending/`, `running/`, …             |
| `--worker-name`, `-n`    | hostname                                  | Identifier embedded into running/completed file names.          |
| `--loop`                 | off                                       | Poll forever instead of processing a single task and exiting.   |
| `--no-random`            | off                                       | Pick the first listed pending task instead of a random one.     |
| `--idle-sleep`           | `10`                                      | Seconds to sleep when the queue is empty.                       |
| `--failure-sleep`        | `2`                                       | Seconds to sleep after a failed task.                           |
| `--restart-sleep`        | `5`                                       | Seconds to sleep after an unhandled exception in `--loop` mode. |
| `--stdout-dir`           | `<task_base_path>/stdout/`                | Directory for per-task stdout/stderr capture files.             |
| `--log-path`             | `<task_base_path>/logs/<worker_name>.log` | Worker log file (or directory).                                 |
| `--telegram`             | off                                       | Forward `ERROR`-level log records to Telegram.                  |


For the file-name grammar (priority `!`, task arrays `[N]`,
non-propagating `*`), the on-disk layout, the programmatic API, and
the concurrency model, see the dedicated reference:

→ **[docs/tasker.md](docs/tasker.md)**

A runnable demo is in `[examples/worker/](examples/worker/README.md)`.

---

## Path utilities

### `get_versions(path)`

Returns all existing versioned paths for a given base path. Matches both naming styles: `name_vN.ext` and `name.ext_vN`.

```python
from toolbox.path import get_versions

get_versions("./outputs/model.pt")
# ['./outputs/model_v1.pt', './outputs/model_v2.pt']
```

---

### `path_versioned(path, version="next", before_extension=False)`

Returns a versioned variant of the given path.

- `version="next"` — returns `path` unchanged if it does not exist; otherwise increments `_v1`, `_v2`, … until finding an unused path.
- `version=<int>` — returns the explicitly versioned path without any existence check.
- `before_extension=True` — inserts the version tag before the file extension (`name_vN.ext`); default is after (`name.ext_vN`).

```python
from toolbox.path import path_versioned

# Auto-increment (file already exists)
path_versioned("./outputs/model.pt")
# './outputs/model.pt_v1'

# Explicit version, tag before extension
path_versioned("./outputs/model.pt", version=3, before_extension=True)
# './outputs/model_v3.pt'
```

---

### `makedir_versioned(path)`

Creates and returns a versioned directory. If `path` does not exist it is created and returned as-is; otherwise the next unused versioned path is created and returned.

```python
from toolbox.path import makedir_versioned

makedir_versioned("./runs/experiment")
# './runs/experiment'        (created on first call)

makedir_versioned("./runs/experiment")
# './runs/experiment_v1'     (created on second call)
```

---

## sys.path utilities

Helpers for manipulating and searching the Python import path. The module mirrors stdlib `sys.path` semantics and is accessed as `toolbox.sys.path.<verb>`.

### `update(depth=1, ancestor_name=None)`

Inserts an ancestor directory of the *caller's* file at the front of `sys.path`. Useful for bootstrapping imports in scripts that aren't launched from the project root.

The caller's file is located via stack introspection (`sys._getframe` with an `inspect.stack` fallback), so the function takes no path argument — it always operates relative to whoever called it.

- `depth=N` — ascend `N` directory levels above the caller's file. `depth=0` adds the directory directly containing the caller; `depth=1` (the default) adds its parent.
- `ancestor_name="my_project"` — ascend until a directory with that basename is reached. Raises `ValueError` if none is found before the filesystem root. When given, `depth` is ignored.

Returns the directory that was inserted.

```python
import toolbox.sys.path

# Project layout:
#   /repos/my_project/
#       my_project/             <- importable package
#       scripts/sub/
#           train.py            <- this file calling update()

toolbox.sys.path.update(depth=2)
# '/repos/my_project'
# sys.path[0] is now '/repos/my_project', so `import my_project` works.

toolbox.sys.path.update(ancestor_name="my_project")
# Same result, but robust to scripts being moved deeper in the tree.
```

---

### `find_in_path(path)`

Locates a file or directory either at the given path or under any `sys.path` entry, and returns its absolute path.

Resolution order:

1. If `path` exists as given (absolute, or relative to the current working directory), its absolute form is returned.
2. If `path` is absolute and does not exist, `ValueError` is raised — an absolute path cannot be meaningfully resolved against `sys.path`.
3. Otherwise each entry of `sys.path` is joined with `path` in order and the first existing result is returned as an absolute path.

```python
from toolbox.sys.path import find_in_path

find_in_path("configs/default.yaml")
# '/repos/my_project/configs/default.yaml'

find_in_path("/etc/hosts")
# '/etc/hosts'                  (existing absolute path returned as-is)

find_in_path("nope.txt")
# FileNotFoundError: Path 'nope.txt' not found in sys.path
```

---

## Logging utilities

### `setup_loggers(...)`

Configures and returns the root `main` logger. A file handler is always attached; additional handlers are enabled via flags.

```python
from toolbox import setup_loggers

logger = setup_loggers(
    base_path="./logs",   # directory or .log file path for the main log
    debug=True,           # also write DEBUG records to ~/logs/debug.log
    telegram=True,        # forward WARNING+ to the Telegram "log" channel
    train_logger=True,    # set up main.train → Telegram "train" channel
    stdout=True,          # mirror output to stdout
)

logger.info("Training started")
```


| Parameter      | Type   | Default | Description                                    |
| -------------- | ------ | ------- | ---------------------------------------------- |
| `base_path`    | `str   | None`   | `~/logs/`                                      |
| `debug`        | `bool` | `False` | Enable verbose debug log at `~/logs/debug.log` |
| `telegram`     | `bool` | `False` | Send WARNING+ records to Telegram              |
| `train_logger` | `bool` | `True`  | Configure `main.train` child logger            |
| `stdout`       | `bool` | `False` | Echo records to stdout                         |


---

### `report_errors(func, *, raise_error=False, logger=...)`

Decorator that catches exceptions, logs them via the `main` logger, and optionally re-raises. Supports both bare and parameterised usage.

```python
from toolbox import report_errors

@report_errors
def risky():
    ...  # exceptions are logged, execution continues

@report_errors(raise_error=True)
def strict():
    ...  # exceptions are logged and then re-raised
```

---

### `get_telegram_handler(chat_id, ...)`

Creates a `[TelegramHandler](https://github.com/sashel/telegram-handler)` that posts log records to a Telegram chat. `chat_id` can be a raw integer chat ID or a named shortcut (`"log"` or `"train"`), optionally with a `:<thread_id>` suffix (e.g. `"log:42"`) to post into a specific topic/thread.

```python
from toolbox import get_telegram_handler
import logging

handler = get_telegram_handler(
    chat_id="log",
    level=logging.WARNING,
    disable_notification=False,
    emoji=False,
)
logging.getLogger("main").addHandler(handler)
```

The bot token is read from the `TELEGRAM_BOT_TOKEN` environment variable.

---

### `get_file_handler(path=None, level=logging.INFO, mode='a')`

Creates a `logging.FileHandler` with a detailed formatter. If `path` is a directory, the filename is auto-generated as `log@<ip>.log`; if it ends with `.log` it is used as-is.

```python
from toolbox import get_file_handler
import logging

logging.getLogger("main").addHandler(get_file_handler("./logs", level=logging.DEBUG))
```

