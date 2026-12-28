import contextlib
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

from toolbox import _cli, update


class UpdateTestCase(unittest.TestCase):
    """No network, nothing installed: GitHub and pip are replaced."""

    def setUp(self):
        self.run = mock.Mock(return_value=mock.Mock(returncode=0))
        self.info = {"vcs_info": {"commit_id": "old"}}
        for target, value in (("latest", lambda: ("0.10.0", "new")),
                              ("installed_version", lambda: "0.9.1"),
                              ("_direct_url", lambda: self.info)):
            patcher = mock.patch.object(update, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(update.subprocess, "run", self.run)
        patcher.start()
        self.addCleanup(patcher.stop)

    def toolbox(self, *args):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["toolbox", *args]), contextlib.redirect_stdout(out):
            _cli.main()
        return out.getvalue()


class UpgradeTest(UpdateTestCase):
    def test_both_spellings_install(self):
        for option in ("--upgrade", "--update"):
            self.run.reset_mock()
            self.assertIn("0.9.1 -> 0.10.0", self.toolbox(option))
            self.assertEqual(self.run.call_args[0][0][-1], "git+" + update.REPO_URL)

    def test_uv_tool_installation(self):
        with tempfile.TemporaryDirectory() as prefix:
            open(os.path.join(prefix, "uv-receipt.toml"), "w").close()
            with mock.patch.object(sys, "prefix", prefix), \
                    mock.patch.object(update.shutil, "which", lambda *a, **k: "/x/uv"):
                self.toolbox("--upgrade")
        self.assertEqual(self.run.call_args[0][0], ["/x/uv", "tool", "upgrade", "toolbox"])

    def test_same_commit_is_not_reinstalled(self):
        self.info["vcs_info"]["commit_id"] = "new"
        self.assertIn("up to date", self.toolbox("--upgrade"))
        self.run.assert_not_called()

    def test_editable_and_newer_installations_are_left_alone(self):
        self.info = {"url": "file:///src/toolbox", "dir_info": {"editable": True}}
        with self.assertRaisesRegex(SystemExit, "git -C /src/toolbox pull"):
            self.toolbox("--upgrade")
        self.info = {}
        with mock.patch.object(update, "installed_version", lambda: "0.11.0"):
            with self.assertRaisesRegex(SystemExit, "newer"):
                self.toolbox("--upgrade")
        self.run.assert_not_called()

    def test_failed_install_is_an_error(self):
        self.run.return_value.returncode = 1
        with self.assertRaisesRegex(SystemExit, "failed"):
            self.toolbox("--upgrade")


class VersionTest(UpdateTestCase):
    def version(self, answer="", interactive=True):
        with mock.patch.object(update, "_interactive", lambda: interactive), \
                mock.patch("builtins.input", return_value=answer) as self.asked:
            return self.toolbox("--version")

    def test_yes_updates(self):
        out = self.version("y")
        self.assertTrue(out.startswith("toolbox 0.9.1\n"))
        self.assertIn("Version 0.10.0 is available", out)
        self.run.assert_called_once()

    def test_anything_else_does_not(self):
        for answer in ("", "n"):
            self.version(answer)
        self.run.assert_not_called()

    def test_no_question_outside_a_terminal(self):
        self.assertIn("toolbox --upgrade", self.version("y", interactive=False))
        self.asked.assert_not_called()
        self.run.assert_not_called()

    def test_no_question_when_up_to_date_or_offline(self):
        with mock.patch.object(update, "latest", lambda: ("0.9.1", "x")):
            self.assertIn("Up to date", self.version("y"))
        with mock.patch.object(update, "latest", side_effect=update.UpdateError("offline")), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(self.version("y"), "toolbox 0.9.1\n")
        self.asked.assert_not_called()


if __name__ == "__main__":
    unittest.main()
