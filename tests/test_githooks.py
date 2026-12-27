"""The identity checks in .githooks, run by git itself in a scratch repository."""
import os
import shutil
import subprocess
import tempfile
import unittest

HOOKS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".githooks")
SAFE = "1+someone@users.noreply.github.com"
WHOAMI = "samcitizen"       # what the fake whoami below answers


@unittest.skipIf(os.name == "nt", "the hooks are tested on macOS and Linux")
class Hooks(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        tools = os.path.join(folder.name, "tools")
        os.mkdir(tools)
        for name, script in {"whoami": f"echo {WHOAMI}", "id": 'echo "Sam Q Citizen"',
                             "scutil": 'echo "Sams-Computer"'}.items():
            with open(os.path.join(tools, name), "w", encoding="utf-8") as f:
                f.write(f"#!/bin/sh\n{script}\n")
            os.chmod(os.path.join(tools, name), 0o755)
        self.env = {"PATH": tools + os.pathsep + os.environ["PATH"], "HOME": folder.name, "GIT_CONFIG_NOSYSTEM": "1"}
        self.repo = os.path.join(folder.name, "repo")
        self.git("init", "-q", "-b", "main", self.repo, cwd=folder.name)
        self.git("init", "-q", "--bare", "remote.git", cwd=folder.name)
        self.git("remote", "add", "origin", os.path.join(folder.name, "remote.git"))
        shutil.copytree(HOOKS, os.path.join(self.repo, "hooks"))
        self.git("config", "core.hooksPath", "hooks")
        self.identity("someone", SAFE)

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd or self.repo, env=self.env, capture_output=True, text=True)

    def identity(self, name, email):
        self.git("config", "user.name", name)
        self.git("config", "user.email", email)

    def commit(self, text="hello", message="Add a note", *options):
        with open(os.path.join(self.repo, "note.txt"), "w", encoding="utf-8") as f:
            f.write(text)
        self.git("add", "note.txt")
        return self.git("commit", "-q", "-m", message, *options)

    def assertStopped(self, result, why):
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(why, result.stderr)
        for name in ("Citizen", WHOAMI, "Sams-Computer"):
            self.assertNotIn(name, result.stderr)       # says what kind of name, never the name

    def test_a_clean_commit_and_tag_go_through(self):
        self.assertEqual(self.commit().returncode, 0)
        self.git("tag", "-a", "v1", "-m", "Version 1")
        pushed = self.git("push", "-q", "origin", "main", "v1")
        self.assertEqual(pushed.returncode, 0, pushed.stderr)
        self.assertEqual(self.git("push", "-q", "origin", ":refs/tags/v1").returncode, 0)     # a deletion

    def test_a_real_email_address_stops_the_commit(self):
        self.identity("someone", "sam@mail.example")
        self.assertStopped(self.commit(), "no-reply address")

    def test_the_accounts_name_as_author_stops_the_commit(self):
        self.identity("Sam Q Citizen", SAFE)
        self.assertStopped(self.commit(), "full name")

    def test_names_in_the_change_or_message_stop_the_commit(self):
        self.assertStopped(self.commit(f"open /Users/{WHOAMI}/maps"), "home folder")
        self.assertStopped(self.commit("by SAM Q CITIZEN"), "full name")
        self.assertStopped(self.commit("fine", "Built on Sams-Computer"), "computer's name")

    def test_pushing_checks_commits_made_without_the_hooks(self):
        self.identity("someone", "sam@mail.example")
        self.assertEqual(self.commit("hello", "Add a note", "--no-verify").returncode, 0)
        self.assertStopped(self.git("push", "origin", "main"), "no-reply address")

    def test_pushing_checks_who_tagged(self):
        self.commit()
        self.identity("someone", "sam@mail.example")
        self.git("tag", "-a", "v1", "-m", "Version 1")
        self.assertStopped(self.git("push", "origin", "v1"), "no-reply address")


if __name__ == "__main__":
    unittest.main()
