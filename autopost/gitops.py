"""Commit and push status files from the workflow.

The "in_progress" marker is pushed BEFORE each upload. If that push fails,
nothing is posted, so a crash can never lead to a double post.
"""

from __future__ import annotations

import subprocess
import time
from pathlib import Path


class PushError(RuntimeError):
    pass


class Committer:
    def __init__(self, root: Path, enabled: bool, log=print, sleep=time.sleep):
        self.root = root
        self.enabled = enabled
        self.log = log
        self.sleep = sleep

    def _git(self, *args, check=True):
        return subprocess.run(
            ["git", *args], cwd=self.root, check=check, capture_output=True, text=True, timeout=180
        )

    def commit(self, paths: list[Path], message: str) -> None:
        if not self.enabled:
            return
        rel = [str(Path(p).resolve().relative_to(self.root.resolve())) for p in paths]
        self._git("add", "--", *rel)
        if self._git("diff", "--cached", "--quiet", check=False).returncode == 0:
            return  # nothing changed
        self._git("commit", "-m", message)
        for attempt in range(5):
            push = self._git("push", check=False)
            if push.returncode == 0:
                return
            self.log(f"git push failed (attempt {attempt + 1}): {push.stderr.strip()[:200]}")
            self._git("pull", "--rebase", "--autostash", check=False)
            self.sleep(2 * (attempt + 1))
        raise PushError("could not push the status update to GitHub")
