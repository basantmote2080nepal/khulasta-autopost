from __future__ import annotations

import os
import subprocess
from pathlib import Path

from autopost.__main__ import main
from autopost.gitops import Committer

from .conftest import make_package


def _git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


def test_committer_pushes_and_rebases(tmp_path):
    remote = tmp_path / "remote.git"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(remote))
    work = tmp_path / "work"
    other = tmp_path / "other"
    for clone in (work, other):
        _git(tmp_path, "clone", "-q", str(remote), str(clone))
        _git(clone, "config", "user.email", "t@example.com")
        _git(clone, "config", "user.name", "t")
    (work / "a.txt").write_text("1")
    _git(work, "add", "a.txt")
    _git(work, "commit", "-qm", "init")
    _git(work, "push", "-q", "origin", "main")
    _git(other, "pull", "-q", "origin", "main")
    # Someone else pushes first; the committer must rebase and still push.
    (other / "b.txt").write_text("2")
    _git(other, "add", "b.txt")
    _git(other, "commit", "-qm", "other change")
    _git(other, "push", "-q", "origin", "main")
    (work / "status.yaml").write_text("youtube: {state: done}\n")
    Committer(work, enabled=True, sleep=lambda *_: None, log=lambda *_: None).commit(
        [work / "status.yaml"], "autopost: test"
    )
    log = _git(remote, "log", "--oneline", "main")
    assert "autopost: test" in log and "other change" in log


def test_cli_new_validate_and_due(repo, media_dir, monkeypatch, capsys):
    monkeypatch.setenv("AUTOPOST_ROOT", str(repo))
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    assert main(["new", "2026-12-20-test"]) == 0
    # The template's placeholders point at files that don't exist yet.
    assert main(["validate", "--only", "2026-12-20-test"]) == 1
    make_package(repo, "2026-12-21-real", {
        "title": "Real",
        "publish_at": "2026-12-21 18:00",
        "video": "short.mp4",
        "caption": "नमस्ते",
        "youtube": {"title": "शीर्षक"},
        "facebook": {},
        "instagram": {},
        "tiktok": {},
    }, files=[media_dir / "short.mp4"])
    assert main(["validate", "--only", "2026-12-21-real"]) == 0
    out = capsys.readouterr().out
    assert "✓ 2026-12-21-real" in out
    # The template package is due "2026-12-20 18:00"; hold it so only the real one counts.
    (repo / "queue" / "2026-12-20-test" / "post.yaml").write_text("title: x\nhold: true\n", encoding="utf-8")
    assert main(["due", "--now", "2026-12-21 17:00"]) == 3
    assert main(["due", "--now", "2026-12-21 18:01"]) == 0
    assert main(["status"]) == 0
    assert "2026-12-21-real" in capsys.readouterr().out


def test_cli_dry_run_posts_nothing(repo, media_dir, monkeypatch, capsys):
    monkeypatch.setenv("AUTOPOST_ROOT", str(repo))
    for key in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN", "GITHUB_TOKEN"):
        monkeypatch.setenv(key, "x") if key.startswith("YT") else monkeypatch.delenv(key, raising=False)
    make_package(repo, "p", {
        "title": "P", "publish_at": "now", "video": "short.mp4",
        "youtube": {"title": "t", "description": "d"},
    }, files=[media_dir / "short.mp4"])
    assert main(["run", "--dry-run"]) == 0
    assert "would post p to YouTube" in capsys.readouterr().out
    assert not (repo / "queue" / "p" / "status.yaml").exists()
