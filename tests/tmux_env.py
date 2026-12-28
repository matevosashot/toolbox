"""Isolated tmux server, home directory and a fake ``claude`` for the tests."""
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Behaves like Claude Code as far as toolbox can see: writes the session record
# and the transcript, logs its arguments, runs until it is killed.
FAKE_CLAUDE = r'''#!%s
import json, os, re, sys, time, uuid
home = os.environ["HOME"]
args = sys.argv[1:]
with open(home + "/claude_calls.jsonl", "a") as fh:
    fh.write(json.dumps({"args": args, "cwd": os.getcwd()}) + "\n")
def opt(name):
    return args[args.index(name) + 1] if name in args and args.index(name) + 1 < len(args) else None
time.sleep(float(os.environ.get("FAKE_CLAUDE_DELAY", "0")))
sid = opt("--resume") or str(uuid.uuid4())
folder = home + "/.claude/projects/" + re.sub("[^A-Za-z0-9]", "-", os.getcwd())
names = home + "/names.json"
known = json.load(open(names)) if os.path.exists(names) else {}
if opt("--resume"):
    if not os.path.exists("%%s/%%s.jsonl" %% (folder, sid)):
        sys.exit("No conversation found with session ID: " + sid)
name = opt("-n") or known.get(sid)
known[sid] = name
json.dump(known, open(names, "w"))
os.makedirs(folder, exist_ok=True)
with open("%%s/%%s.jsonl" %% (folder, sid), "a") as fh:
    fh.write(json.dumps({"type": "user", "cwd": os.getcwd()}) + "\n")
os.makedirs(home + "/.claude/sessions", exist_ok=True)
start = open("/proc/self/stat").read().rsplit(")", 1)[1].split()[19]
rec = {"pid": os.getpid(), "sessionId": sid, "cwd": os.getcwd(), "kind": "interactive",
       "procStart": start, "name": name or "derived-1", "nameSource": "user" if name else "derived"}
if "--remote-control" in args:
    rec["bridgeSessionId"] = "session_x"
json.dump(rec, open("%%s/.claude/sessions/%%d.json" %% (home, os.getpid()), "w"))
time.sleep(600)
''' % sys.executable


class TmuxTestCase(unittest.TestCase):
    def setUp(self):
        if not shutil.which("tmux"):
            self.skipTest("tmux not installed")
        self.home = os.path.realpath(tempfile.mkdtemp(prefix="tbx-"))
        os.makedirs(self.home + "/bin")
        os.makedirs(self.home + "/tmux")
        claude = self.home + "/bin/claude"
        with open(claude, "w") as fh:
            fh.write(FAKE_CLAUDE)
        os.chmod(claude, os.stat(claude).st_mode | stat.S_IXUSR)
        self.env = {
            "HOME": self.home, "SHELL": "/bin/bash", "TERM": "xterm", "LANG": "C.UTF-8",
            "TMUX_TMPDIR": self.home + "/tmux", "PYTHONPATH": REPO,
            "PATH": self.home + "/bin:" + os.environ["PATH"],
        }
        self.dirs = {}
        for name in "abc":
            self.dirs[name] = "%s/work/%s.dir" % (self.home, name)
            os.makedirs(self.dirs[name])

    def tearDown(self):
        self.tmux("kill-server", check=False)
        shutil.rmtree(self.home, ignore_errors=True)

    def tmux(self, *args, check=True):
        return subprocess.run(["tmux", *args], env=self.env, check=check, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, universal_newlines=True).stdout.strip()

    def toolbox(self, module, *args, cwd=None, code=0):
        env = dict(self.env, PWD=cwd or self.home)
        res = subprocess.run([sys.executable, "-m", "toolbox." + module, *args], env=env,
                             cwd=cwd or self.home, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             universal_newlines=True)
        self.assertEqual(res.returncode, code, res.stdout)
        return res.stdout

    def calls(self):
        try:
            with open(self.home + "/claude_calls.jsonl") as fh:
                return [json.loads(line) for line in fh]
        except FileNotFoundError:
            return []

    def live(self):
        """{name: record} of running fake claudes."""
        out = {}
        folder = self.home + "/.claude/sessions"
        for f in os.listdir(folder) if os.path.isdir(folder) else []:
            try:
                with open(folder + "/" + f) as fh:
                    rec = json.load(fh)
            except ValueError:
                continue
            if os.path.exists("/proc/%d" % rec["pid"]):
                out[rec["name"]] = rec
        return out

    def wait(self, condition, timeout=20):
        end = time.time() + timeout
        while time.time() < end:
            if condition():
                return
            time.sleep(0.1)
        self.fail("timed out waiting")
