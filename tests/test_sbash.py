"""Runs sbash in real interactive shells on a pseudo-terminal, with a fake ``claude``."""
import fcntl
import json
import os
import pty
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import termios
import time
import unittest

from tmux_env import REPO

sys.path.insert(0, REPO)
from toolbox import sbash  # noqa: E402

# Speaks Claude Code's stream-json protocol: logs what it gets, gives the prepared answers.
FAKE_CLAUDE = r'''#!%s
import json, os, sys, time
home = os.environ["HOME"]
def log(kind, value):
    with open(home + "/claude.jsonl", "a") as fh:
        fh.write(json.dumps([kind, value]) + "\n")
log("start", {"args": sys.argv[1:], "cwd": os.getcwd(), "pid": os.getpid()})
answers = json.load(open(home + "/answers.json"))
for line in sys.stdin:
    log("message", json.loads(line)["message"]["content"])
    answer = answers.pop(0)
    if answer == "die":
        sys.exit("Something broke")
    if answer == "hang":
        time.sleep(600)
    time.sleep(answer.get("delay", 0))
    for command in answer.get("runs", []):
        print(json.dumps({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "Bash", "input": {"command": command}}]}}), flush=True)
    result = {"type": "result", "subtype": "success", "is_error": "error" in answer}
    if "error" in answer:
        result["result"] = answer["error"]
    else:
        result["structured_output"] = {"command": answer["command"], "warning": answer.get("warning", ""),
                                       "explanation": answer.get("explanation", "")}
    print(json.dumps(result), flush=True)
''' % sys.executable

MENU = "[q] cancel"
PROMPT = "READY>"


class Terminal:
    def __init__(self, argv, env, cwd):
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.chdir(cwd)
            os.execvpe(argv[0], argv, env)
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, b"\x32\x00\xc8\x00\x00\x00\x00\x00")
        self.output = ""

    def send(self, text):
        os.write(self.fd, text.encode())

    def expect(self, text, timeout=20):
        """Wait for text; return what came before it and forget both."""
        end = time.time() + timeout
        while text not in self.output:
            if not select.select([self.fd], [], [], max(0, end - time.time()))[0]:
                raise AssertionError("no %r in %r" % (text, self.output))
            try:
                data = os.read(self.fd, 65536)
            except OSError:
                raise AssertionError("closed, no %r in %r" % (text, self.output))
            self.output += re.sub(r"\x1b\[[?>=0-9;]*[A-Za-z]", "", data.decode("utf-8", "replace"))
        before, self.output = self.output.split(text, 1)
        return before

    def close(self):
        os.kill(self.pid, signal.SIGKILL)
        os.waitpid(self.pid, 0)
        os.close(self.fd)


class ShellTests:
    """The same behaviour is expected in every shell."""
    shell = argv = None

    def setUp(self):
        if not shutil.which(self.shell):
            self.skipTest("%s not installed" % self.shell)
        self.home = os.path.realpath(tempfile.mkdtemp(prefix="sbash-"))
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.work = self.home + "/work"
        os.makedirs(self.work + "/sub dir")
        os.makedirs(self.home + "/bin")
        os.makedirs(self.home + "/tmp")
        for name in ("one.txt", "two.txt"):
            with open(self.work + "/" + name, "w") as fh:
                fh.write("CANARY-CONTENT\n")
        self.script("claude", FAKE_CLAUDE)
        self.script("sbash", "#!/bin/sh\nexec %s -m toolbox.sbash \"$@\"\n" % sys.executable)
        # A sudo that shows it was started by this very shell.
        self.script("sudo", "#!/bin/sh\necho \"sudo-parent=$PPID args=$*\"\n")
        self.env = {"HOME": self.home, "ZDOTDIR": self.home, "TERM": "xterm", "LANG": "C.UTF-8",
                    "PYTHONPATH": REPO, "SHELL": "/bin/" + self.shell,
                    "TMPDIR": self.home + "/tmp",
                    "PATH": self.home + "/bin:" + os.environ["PATH"]}

    def script(self, name, text):
        path = self.home + "/bin/" + name
        with open(path, "w") as fh:
            fh.write(text)
        os.chmod(path, 0o755)

    def start(self, *answers):
        with open(self.home + "/answers.json", "w") as fh:
            json.dump(answers, fh)
        self.term = Terminal(self.argv, self.env, self.work)
        self.addCleanup(self.term.close)
        self.term.send("PS1='REA''DY>'; unset PROMPT_COMMAND\n")
        self.term.expect(PROMPT)
        self.run_line('eval "$(command sbash --init %s)"' % self.shell)

    def run_line(self, line):
        self.term.send(line + "\n")
        return self.term.expect(PROMPT)

    def value(self, expression):
        out = self.run_line("echo \"<<\"%s\">>\"" % expression)
        return re.findall("<<(.*?)>>", out, re.S)[-1]

    def log(self, kind):
        try:
            with open(self.home + "/claude.jsonl") as fh:
                return [value for k, value in map(json.loads, fh) if k == kind]
        except FileNotFoundError:
            return []

    def assert_claude_stops(self):
        """It is told to stop, but sbash does not wait for it."""
        end = time.time() + 10
        while os.path.exists("/proc/%d" % self.log("start")[-1]["pid"]):
            self.assertLess(time.time(), end, "claude is still running")
            time.sleep(0.05)

    def ask(self, line="sbash do it"):
        self.term.send(line + "\n")
        return self.term.expect(MENU)

    def test_runs_in_this_shell(self):
        self.start({"command": "cd 'sub dir' && export X=set-by-sbash", "explanation": "Goes there."})
        self.assertIn("Goes there.", self.ask())
        self.assertEqual(self.log("start")[0]["cwd"], self.work)
        self.term.send("\n")
        self.term.expect(PROMPT)
        self.assert_claude_stops()
        self.assertEqual(self.value('"$PWD"'), self.work + "/sub dir")
        self.assertEqual(self.value('"$X"'), "set-by-sbash")

    def test_sudo_aliases_and_globs(self):
        self.start({"command": "sudo hi"}, )
        shell_pid = self.value("$$")
        self.ask()
        self.term.send("\n")
        self.assertIn("sudo-parent=%s args=hi" % shell_pid, self.term.expect(PROMPT))
        self.start({"command": "greet *.txt"})
        self.run_line("alias greet='echo hello'")
        self.ask()
        self.term.send("\n")
        self.assertIn("hello one.txt two.txt", self.term.expect(PROMPT))

    def test_exit_status_and_history(self):
        self.start({"command": "(exit 7)"})
        self.ask()
        self.term.send("\n")
        self.term.expect(PROMPT)
        self.assertEqual(self.value("$?"), "7")
        history = self.run_line("fc -l -10")
        self.assertRegex(history, r"\d+\*?\s+\(exit 7\)")

    def test_cancel_runs_nothing(self):
        for key in ("q", "\x1b", "\x03", "\x04"):
            with self.subTest(key=key):
                self.start({"command": "touch made"})
                self.ask()
                self.term.send(key)
                self.term.expect(PROMPT)
                self.assertEqual(self.value("$?"), "130")
        self.assertFalse(os.path.exists(self.work + "/made"))

    def test_other_keys_and_pastes_are_ignored(self):
        self.start({"command": "touch made"})
        self.ask()
        for keys in ("x", "\x1b[A", "yes\n"):
            self.term.send(keys)
            time.sleep(0.3)
        self.assertFalse(os.path.exists(self.work + "/made"))
        self.term.send("\n")
        self.term.expect(PROMPT)
        self.assertTrue(os.path.exists(self.work + "/made"))

    def test_enter_pressed_while_waiting_does_not_run(self):
        self.start({"command": "touch made", "delay": 1})
        self.term.send("sbash do it\n")
        self.term.expect("thinking")
        self.term.send("\n\n")
        self.term.expect(MENU)
        time.sleep(0.5)
        self.assertFalse(os.path.exists(self.work + "/made"))

    def test_edit(self):
        self.start({"command": "echo first", "warning": "careful"})
        self.assertIn("Warning: careful", self.ask())
        self.term.send("e")
        self.term.expect("edit> echo first")
        self.term.send(" second\n")
        self.assertNotIn("careful", self.term.expect(MENU))
        self.term.send("\n")
        self.assertIn("first second", self.term.expect(PROMPT))

    def test_edit_several_lines_in_editor(self):
        self.script("ed-it", "#!/bin/sh\nsed -i s/b/changed/ \"$1\"\n")
        self.env["EDITOR"] = "ed-it"
        self.start({"command": "echo a\necho b"})
        self.ask()
        self.term.send("e")
        self.term.expect(MENU)
        self.term.send("\n")
        self.assertRegex(self.term.expect(PROMPT), r"a\r\nchanged")

    def test_prompt_again(self):
        self.start({"command": "echo one"}, {"command": "echo two"}, {"error": "overloaded"},
                   {"command": "echo four"})
        self.ask("sbash say one")
        for text, expected in (("say two", "echo two"), ("fail", "overloaded")):
            self.term.send("p")
            self.term.expect("change> ")
            self.term.send(text + "\n")
            self.assertIn(expected, self.term.expect(MENU))
        self.term.send("e")
        self.term.expect("edit> echo two")
        self.term.send("!\n")
        self.term.expect(MENU)
        self.term.send("p")
        self.term.expect("change> ")
        self.term.send("say four\n")
        self.term.expect(MENU)
        self.term.send("\n")
        self.assertIn("four", self.term.expect(PROMPT))
        self.assertEqual(len(self.log("start")), 1)
        messages = [json.loads(m) for m in self.log("message")]
        self.assertEqual(messages[1], {"change_the_command": "say two"})
        self.assertEqual(messages[3], {"change_the_command": "say four",
                                       "the_user_had_edited_it_to": "echo two!"})

    def test_interrupted_edit_and_change_go_back_to_the_menu(self):
        self.start({"command": "touch made"})
        self.ask()
        for key, prompt in (("e", "edit> touch made"), ("p", "change> ")):
            self.term.send(key)
            self.term.expect(prompt)
            self.term.send(" and more\x03")
            self.assertIn("touch made", self.term.expect(MENU))
        self.term.send("\x1a")  # Ctrl-Z would leave it behind, waiting
        time.sleep(0.3)
        self.term.send("q")
        self.term.expect(PROMPT)
        self.assertEqual(self.value("$?"), "130")
        self.assert_claude_stops()
        self.assertEqual(os.listdir(self.env["TMPDIR"]), [])
        self.assertFalse(os.path.exists(self.work + "/made"))

    def test_question_instead_of_a_command(self):
        self.start({"command": "", "explanation": "Which one?"}, {"command": "echo that"})
        out = self.ask()
        self.assertIn("Which one?", out)
        self.assertNotIn("[Enter]", out)
        self.term.send("\n")
        self.term.expect(MENU)
        self.term.send("p")
        self.term.expect("request> ")
        self.term.send("that one\n")
        self.assertIn("[Enter]", self.term.expect(MENU))

    def test_claude_gets_only_file_names(self):
        self.start({"command": "true"})
        self.ask("sbash -- which file? *.txt -l")
        args = self.log("start")[0]["args"]
        self.assertEqual(args[args.index("--tools") + 1], "")
        self.assertEqual(args[args.index("--setting-sources") + 1], "")
        self.assertEqual(args[args.index("--model") + 1], "sonnet")
        self.assertIn("--strict-mcp-config", args)
        self.assertNotIn("Bash", args)
        self.assertIn("interactive %s shell" % self.shell, " ".join(args))
        message = json.loads(self.log("message")[0])
        self.assertEqual(message["files_in_current_directory"], ["one.txt", "sub dir/", "two.txt"])
        if self.shell == "zsh":
            self.assertEqual(message["request"], "which file? *.txt -l")
        self.assertNotIn("CANARY", json.dumps([args, message]))

    def test_allow_bash(self):
        self.start({"command": "true", "runs": ["df -h"]})
        self.assertIn("claude runs: df -h", self.ask("sbash -b -m opus free space"))
        args = self.log("start")[0]["args"]
        self.assertEqual(args[args.index("--tools") + 1], "Bash")
        self.assertEqual(args[args.index("--permission-mode") + 1], "auto")
        self.assertEqual(args[args.index("--model") + 1], "opus")
        self.assertEqual(json.loads(self.log("message")[0])["request"], "free space")

    def test_asks_for_the_request(self):
        self.start({"command": "true"})
        self.term.send("sbash\n")
        self.term.expect("request> ")
        self.term.send("what's \"this\" & that?\n")
        self.term.expect(MENU)
        self.assertEqual(json.loads(self.log("message")[0])["request"], "what's \"this\" & that?")

    def test_hidden_characters_are_shown(self):
        self.start({"command": "echo safe\x1b[2K\u202e"})
        out = self.ask()
        self.assertIn("echo safe\\x1b[2K\\u202e", out)
        self.assertIn("invisible characters", out)

    def test_claude_fails_or_is_interrupted(self):
        self.start("die")
        self.assertIn("claude stopped: Something broke", self.run_line("sbash do it"))
        self.start({"error": "Please run /login"})
        self.assertIn("claude: Please run /login", self.run_line("sbash do it"))
        self.start("hang")
        self.term.send("sbash do it\n")
        self.term.expect("thinking")
        end = time.time() + 10
        while len(self.log("message")) < 3 and time.time() < end:
            time.sleep(0.05)
        self.term.send("\x03")
        self.term.expect(PROMPT)
        self.assertEqual(self.value("$?"), "130")
        self.assert_claude_stops()

    def test_init_twice(self):
        self.start({"command": "echo works"})
        self.run_line('eval "$(sbash --init %s)"' % self.shell)
        self.assertIn("usage: sbash", self.run_line("sbash --help | cat"))
        self.ask()
        self.term.send("\n")
        self.assertIn("works", self.term.expect(PROMPT))


class ZshTest(ShellTests, unittest.TestCase):
    shell = "zsh"
    argv = ["zsh", "-f", "-i"]


class BashTest(ShellTests, unittest.TestCase):
    shell = "bash"
    argv = ["bash", "--norc", "--noprofile", "-i"]


class WithoutShellTest(unittest.TestCase):
    def test_not_set_up(self):
        res = subprocess.run([sys.executable, "-m", "toolbox.sbash", "list", "files"],
                             env=dict(os.environ, SHELL="/bin/zsh", PYTHONPATH=REPO),
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             universal_newlines=True)
        self.assertEqual(res.returncode, 1)
        self.assertIn('eval "$(command sbash --init zsh)"', res.stdout)

    def test_file_names_are_limited(self):
        with tempfile.TemporaryDirectory() as folder:
            for i in range(sbash.MAX_FILES + 1):
                open("%s/%04d" % (folder, i), "w").close()
            names, more = sbash.file_names(folder)
        self.assertEqual((len(names), names[0], more), (sbash.MAX_FILES, "0000", True))


if __name__ == "__main__":
    unittest.main()
