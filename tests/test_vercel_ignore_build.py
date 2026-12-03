"""Exercise the configured ignore command against real Git histories (no network)."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
LEGACY = "git diff HEAD^ HEAD --quiet -- remote api vercel.json package.json"

class VercelIgnoreBuildTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name)
        self.git("init", "-q")
        self.git("config", "user.email", "fixture@example.invalid")
        self.git("config", "user.name", "fixture")
        script = ROOT / "scripts/vercel-ignore-build.sh"
        if script.exists():
            (self.repo / "scripts").mkdir()
            shutil.copyfile(script, self.repo / "scripts/vercel-ignore-build.sh")
        self.commit("remote/brief.json", "deployed")
        self.deployed = self.git("rev-parse", "HEAD").stdout.strip()

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.repo, text=True,
                              capture_output=True, check=True)

    def commit(self, path, body):
        file = self.repo / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(body)
        self.git("add", ".")
        self.git("commit", "-qm", "fixture")

    def decision(self, previous):
        env = os.environ.copy()
        env.pop("VERCEL_GIT_PREVIOUS_SHA", None)
        if previous is not None:
            env["VERCEL_GIT_PREVIOUS_SHA"] = previous
        command = json.loads((ROOT / "vercel.json").read_text()).get("ignoreCommand", LEGACY)
        return subprocess.run(["sh", "-c", command], cwd=self.repo, env=env,
                              text=True, capture_output=True).returncode

    def test_pending_public_change_survives_later_docs_commit(self):
        self.commit("remote/brief.json", "new published brief")
        self.commit("docs/note.md", "unrelated latest commit")
        self.assertEqual(self.decision(self.deployed), 1)

    def test_latest_public_change_builds(self):
        self.commit("remote/line_status.json", "new receipt")
        self.assertEqual(self.decision(self.deployed), 1)

    def test_docs_only_since_success_skips(self):
        self.commit("docs/note.md", "docs only")
        self.assertEqual(self.decision(self.deployed), 0)

    def test_missing_previous_builds_even_for_docs(self):
        self.commit("docs/note.md", "docs only")
        self.assertEqual(self.decision(None), 1)

    def test_unavailable_or_invalid_previous_builds(self):
        self.commit("docs/note.md", "docs only")
        for previous in ("f" * 40, "--help", "HEAD^", ""):
            with self.subTest(previous=previous):
                self.assertEqual(self.decision(previous), 1)

    def test_lockfile_change_builds(self):
        self.commit("package-lock.json", "dependency lock changed")
        self.assertEqual(self.decision(self.deployed), 1)
