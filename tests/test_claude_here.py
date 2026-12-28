import unittest

from tmux_env import TmuxTestCase


class ClaudeHereTest(TmuxTestCase):
    def test_new_session_then_second_window(self):
        self.toolbox("claude_here", cwd=self.dirs["a"])
        out = self.toolbox("claude_here", "--", "--model", "my model", cwd=self.dirs["a"])
        self.assertIn("a_dir-2", out)
        self.wait(lambda: len(self.live()) == 2)
        self.assertEqual(self.tmux("list-windows", "-t", "claude", "-F", "#{window_name}").split(),
                         ["a_dir", "a_dir-2"])
        self.assertEqual(self.calls(), [
            {"args": ["-n", "a_dir", "--remote-control", "a_dir"], "cwd": self.dirs["a"]},
            {"args": ["-n", "a_dir-2", "--remote-control", "a_dir-2", "--model", "my model"],
             "cwd": self.dirs["a"]}])

    def test_explicit_name_and_window_survives_exit(self):
        self.toolbox("claude_here", "x:y", cwd=self.dirs["b"])
        self.wait(lambda: "x_y" in self.live())
        self.tmux("send-keys", "-t", "claude", "C-c")
        self.wait(lambda: not self.live())
        self.assertEqual(self.tmux("list-windows", "-t", "claude", "-F", "#{window_name}"), "x_y")


if __name__ == "__main__":
    unittest.main()
