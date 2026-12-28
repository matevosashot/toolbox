import json
import os
import subprocess
import unittest

from tmux_env import TmuxTestCase


class ClaudeSessionsTest(TmuxTestCase):
    def cs(self, *args, **kw):
        return self.toolbox("claude_sessions", *args, **kw)

    def start(self, *names):
        for n in names:
            self.toolbox("claude_here", n, cwd=self.dirs[n])
        self.wait(lambda: set(names) <= set(self.live()))
        self.cs("save")

    def state(self):
        with open(self.home + "/.local/state/toolbox/claude_sessions.json") as fh:
            state = json.load(fh)
        return {k: [e["name"] for e in state[k]] for k in ("open", "lost", "closed")}

    def kill_all(self):
        self.tmux("kill-session", "-t", "claude")
        self.wait(lambda: not self.live())

    def windows(self):
        return self.tmux("list-windows", "-t", "claude", "-F", "#{window_name}").split()

    def test_killed_session_is_restored(self):
        self.start("a", "b", "c")
        ids = {n: r["sessionId"] for n, r in self.live().items()}
        self.tmux("set-window-option", "-t", "claude:b", "automatic-rename", "on")
        self.wait(lambda: "b" not in self.windows())
        self.cs("save")
        self.kill_all()
        self.cs("save")                                     # the timer must not wipe the list
        self.assertEqual(self.state()["open"], ["a", "b", "c"])
        self.assertIn("Would reopen", self.cs("restore", "--dry-run"))
        self.assertFalse(self.live())
        self.cs("restore")
        self.wait(lambda: set(self.live()) == {"a", "b", "c"})
        self.assertEqual({n: r["sessionId"] for n, r in self.live().items()}, ids)
        self.assertEqual({n: r["cwd"] for n, r in self.live().items()}, self.dirs)
        self.assertEqual(self.calls()[3]["args"],
                         ["--resume", ids["a"], "--remote-control", "a"])
        auto = self.tmux("list-windows", "-t", "claude", "-F", "#{automatic-rename}").split()
        self.assertEqual(auto, ["0", "1", "0"])
        self.assertIn("Nothing to restore", self.cs("restore"))
        self.assertEqual(len(self.live()), 3)

    def test_closed_window_is_not_restored_unless_named(self):
        self.start("a", "b")
        self.tmux("kill-window", "-t", "claude:a")
        self.wait(lambda: set(self.live()) == {"b"})
        self.cs("save")
        self.assertEqual(self.state(), {"open": ["b"], "lost": [], "closed": ["a"]})
        self.assertIn("Nothing to restore", self.cs("restore"))
        self.cs("restore", "a")
        self.wait(lambda: set(self.live()) == {"a", "b"})
        self.cs("save")
        self.assertEqual(self.state(), {"open": ["a", "b"], "lost": [], "closed": []})

    def test_new_session_after_a_kill_keeps_the_old_list(self):
        self.start("a", "b")
        self.kill_all()
        self.start("c")
        self.assertEqual(self.state(), {"open": ["c"], "lost": ["a", "b"], "closed": []})
        self.cs("restore")
        self.wait(lambda: set(self.live()) == {"a", "b", "c"})
        self.cs("save")
        self.assertEqual(self.state()["lost"], [])

    def test_skip_and_forget(self):
        self.start("a", "b", "c")
        self.cs("skip", "a")
        self.cs("skip", "nope", code=1)
        self.kill_all()
        self.cs("forget", "b")
        self.cs("restore")
        self.wait(lambda: set(self.live()) == {"c"})
        self.assertIn("skipped", self.cs("list"))
        self.cs("unskip", "a")
        self.cs("restore")
        self.wait(lambda: set(self.live()) == {"a", "c"})

    def test_all_claudes_gone_at_once(self):
        self.start("a", "b")
        for rec in self.live().values():
            os.kill(rec["pid"], 9)
        self.wait(lambda: not self.live())
        self.cs("save")
        self.assertEqual(self.state()["lost"], ["a", "b"])

    def test_save_while_restored_sessions_are_starting(self):
        self.start("a", "b")
        self.kill_all()
        self.env["FAKE_CLAUDE_DELAY"] = "4"
        self.cs("restore")
        self.cs("save")
        self.assertFalse(self.live())
        self.assertEqual(self.state()["open"], ["a", "b"])
        self.assertIn("Nothing to restore", self.cs("restore"))
        self.wait(lambda: set(self.live()) == {"a", "b"})

    def test_missing_directory_stays_in_the_list(self):
        self.start("a", "b")
        self.kill_all()
        os.rename(self.dirs["a"], self.dirs["a"] + ".away")
        self.assertIn("directory not found", self.cs("restore", code=1))
        self.wait(lambda: set(self.live()) == {"b"})
        self.cs("save")
        self.assertEqual(self.state()["lost"], ["a"])
        # storage that comes up later
        mv = subprocess.Popen(["sh", "-c", "sleep 2; mv %s.away %s" % (self.dirs["a"], self.dirs["a"])])
        self.cs("restore", "--wait", "20")
        mv.wait()
        self.wait(lambda: set(self.live()) == {"a", "b"})

    def test_conversation_of_another_directory(self):
        self.start("a")
        path = "%s/.claude/sessions/%d.json" % (self.home, self.live()["a"]["pid"])
        rec = dict(self.live()["a"], cwd=self.dirs["b"])
        with open(path, "w") as fh:
            json.dump(rec, fh)
        os.remove(self.home + "/.local/state/toolbox/claude_sessions.json")
        self.cs("save")
        self.kill_all()
        self.cs("restore")
        self.wait(lambda: "a" in self.live())
        self.assertEqual(self.live()["a"]["cwd"], self.dirs["a"])


if __name__ == "__main__":
    unittest.main()
