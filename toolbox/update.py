"""Version and updates of toolbox: ``toolbox --version``, ``--upgrade`` (or ``--update``)."""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
from importlib import metadata

REPO = "matevosashot/toolbox"
REPO_URL = "https://github.com/%s" % REPO
TIMEOUT = 8


class UpdateError(RuntimeError):
    pass


def installed_version():
    return metadata.version("toolbox")


def _direct_url():
    """What pip recorded about where this installation came from."""
    try:
        return json.loads(metadata.distribution("toolbox").read_text("direct_url.json") or "{}")
    except (ValueError, metadata.PackageNotFoundError):
        return {}


def installed_commit():
    return _direct_url().get("vcs_info", {}).get("commit_id")


def editable_path():
    """The checkout of a `pip install -e` installation, else None."""
    info = _direct_url()
    if info.get("dir_info", {}).get("editable"):
        return re.sub(r"^file://", "", info.get("url", "")) or "its checkout"
    return None


def latest():
    """(version, commit) of the default branch on GitHub."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    try:
        out = subprocess.run(["git", "ls-remote", REPO_URL, "HEAD"], env=env, timeout=TIMEOUT,
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, universal_newlines=True, check=True).stdout
        commit = out.split()[0]
        # by commit: the raw files of a branch are cached for minutes
        url = "https://raw.githubusercontent.com/%s/%s/pyproject.toml" % (REPO, commit)
        with urllib.request.urlopen(url, timeout=TIMEOUT) as response:
            text = response.read().decode("utf-8")
        return re.search(r'^version\s*=\s*"([^"]+)"', text, re.M).group(1), commit
    except (OSError, subprocess.SubprocessError, IndexError, AttributeError) as exc:
        detail = (getattr(exc, "stderr", None) or str(exc)).strip()
        raise UpdateError("could not check %s: %s" % (REPO_URL, detail.split("\n")[-1]))


def _key(version):
    return [int(n) for n in re.findall(r"\d+", version)]


def is_newer(version, than):
    return _key(version) > _key(than)


def _install_command():
    target = "git+" + REPO_URL
    uv = shutil.which("uv") or shutil.which("uv", path=os.path.expanduser("~/.local/bin"))
    if os.path.exists(os.path.join(sys.prefix, "uv-receipt.toml")):
        # a `uv tool install`: only uv tool also links new commands into ~/.local/bin
        if not uv:
            raise UpdateError("installed with uv tool, but uv was not found")
        return [uv, "tool", "upgrade", "toolbox"]
    if importlib.util.find_spec("pip"):
        return [sys.executable, "-m", "pip", "install", "--upgrade", target]
    if uv:
        return [uv, "pip", "install", "--python", sys.executable, "--upgrade", target]
    raise UpdateError("neither pip nor uv is available for %s" % sys.executable)


def upgrade():
    """Install the latest version, unless it is installed already."""
    path = editable_path()
    if path:
        raise UpdateError("toolbox runs from a checkout; update it with: git -C %s pull" % path)
    before = installed_version()
    version, commit = latest()
    if commit == installed_commit():
        print("toolbox %s is up to date." % before)
        return
    if is_newer(before, version):
        raise UpdateError("the installed version %s is newer than %s on GitHub" % (before, version))
    command = _install_command()
    print("Updating toolbox %s -> %s\n$ %s" % (before, version, " ".join(command)), flush=True)
    if subprocess.run(command).returncode != 0:
        raise UpdateError("the update failed; see the output above")
    print("toolbox %s installed. Running services use it after a restart." % version)


def _interactive():
    return sys.stdin.isatty() and sys.stdout.isatty()


def show_version():
    """Print the version, check for a newer one and offer to install it."""
    current = installed_version()
    print("toolbox %s" % current, flush=True)
    try:
        version, _ = latest()
    except UpdateError as exc:
        print("toolbox: %s" % exc, file=sys.stderr)   # offline is not an error here
        return
    if not is_newer(version, current):
        print("Up to date.")
        return
    print("Version %s is available." % version)
    if editable_path() or not _interactive():
        print("Update with: %s" % ("git -C %s pull" % editable_path() if editable_path()
                                   else "toolbox --upgrade"))
        return
    try:
        answer = input("Update now? [y/N] ")
    except (EOFError, KeyboardInterrupt):
        print()
        return
    if answer.strip().lower() in ("y", "yes"):
        upgrade()
