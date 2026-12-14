"""A whole workflow run: CLI → all platforms (mocked) → GitHub issues (mocked) → status pushed to a git remote."""

from __future__ import annotations

import json
import shutil
import subprocess

import responses

from autopost import yamlio
from autopost.__main__ import main

from .conftest import ROOT, make_package

V = "v27.0"
GRAPH = f"https://graph.facebook.com/{V}"
GH = "https://api.github.com/repos/khulasta/autopost"


def _git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


@responses.activate
def test_full_run_posts_everywhere_and_pushes_status(tmp_path, media_dir, monkeypatch, capsys):
    remote = tmp_path / "remote.git"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(remote))
    work = tmp_path / "work"
    _git(tmp_path, "clone", "-q", str(remote), str(work))
    _git(work, "config", "user.email", "bot@example.com")
    _git(work, "config", "user.name", "bot")
    shutil.copy(ROOT / "settings.yaml", work / "settings.yaml")
    make_package(work, "2026-12-20-flag-short1", {
        "title": "Flag Short 1",
        "publish_at": "2026-12-20 18:00",
        "video": "short.mp4",
        "cover": "cover.jpg",
        "caption": "झन्डाको कथा #खुलस्त",
        "youtube": {"title": "नेपालको झन्डा", "description": "स्रोत: संविधान"},
        "facebook": {},
        "instagram": {},
        "tiktok": {},
        "x": {"text": "झन्डा"},  # X is switched off in settings.yaml: must be skipped
    }, files=[media_dir / "short.mp4", media_dir / "cover.jpg"])
    _git(work, "add", ".")
    _git(work, "commit", "-qm", "queue flag short")
    _git(work, "push", "-q", "origin", "main")

    env = {
        "AUTOPOST_ROOT": str(work), "AUTOPOST_COMMIT": "1",
        "GITHUB_TOKEN": "gh-token", "GITHUB_REPOSITORY": "khulasta/autopost",
        "YT_CLIENT_ID": "c", "YT_CLIENT_SECRET": "s", "YT_REFRESH_TOKEN": "r",
        "META_PAGE_ID": "PAGE1", "META_PAGE_TOKEN": "pt", "IG_USER_ID": "IG1",
    }
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    for key in ("X_API_KEY", "IG_ACCESS_TOKEN"):
        monkeypatch.delenv(key, raising=False)

    responses.add_passthru("file://")
    # No release: files are in the folder.
    responses.add(responses.GET, f"{GH}/releases/tags/media-2026-12-20-flag-short1", status=404)
    # YouTube
    responses.add(responses.POST, "https://oauth2.googleapis.com/token", json={"access_token": "a", "expires_in": 3600})
    responses.add(responses.POST, "https://www.googleapis.com/upload/youtube/v3/videos",
                  headers={"Location": "https://upload.example/s"})
    responses.add(responses.PUT, "https://upload.example/s", json={"id": "YT1"})
    # Facebook Reel
    responses.add(responses.POST, f"{GRAPH}/PAGE1/video_reels", json={"video_id": "FB1"})
    responses.add(responses.POST, f"https://rupload.facebook.com/video-upload/{V}/FB1", json={"success": True})
    responses.add(responses.POST, f"{GRAPH}/PAGE1/video_reels", json={"success": True})
    responses.add(responses.GET, f"{GRAPH}/FB1", json={"status": {"video_status": "ready"}})
    responses.add(responses.GET, f"{GRAPH}/FB1", json={"permalink_url": "/reel/FB1"})
    # Instagram with cover
    responses.add(responses.POST, f"{GRAPH}/PAGE1/photos", json={"id": "PH"})
    responses.add(responses.GET, f"{GRAPH}/PH", json={"images": [{"width": 1080, "source": "https://cdn.example/c.jpg"}]})
    responses.add(responses.POST, f"{GRAPH}/IG1/media", json={"id": "C1"})
    responses.add(responses.POST, f"https://rupload.facebook.com/ig-api-upload/{V}/C1", json={"success": True})
    responses.add(responses.GET, f"{GRAPH}/C1", json={"status_code": "FINISHED"})
    responses.add(responses.POST, f"{GRAPH}/IG1/media_publish", json={"id": "IGM"})
    responses.add(responses.DELETE, f"{GRAPH}/PH", json={"success": True})
    responses.add(responses.GET, f"{GRAPH}/IGM", json={"permalink": "https://www.instagram.com/reel/xyz/"})
    # GitHub issues: TikTok task, then the Autopost log
    responses.add(responses.GET, f"{GH}/issues", json=[])
    responses.add(responses.POST, f"{GH}/issues", json={"number": 1, "html_url": "https://github.com/khulasta/autopost/issues/1"})
    responses.add(responses.GET, f"{GH}/issues", json=[])
    responses.add(responses.POST, f"{GH}/issues", json={"number": 2, "html_url": "https://github.com/khulasta/autopost/issues/2"})

    assert main(["run", "--now", "2026-12-20 18:05"]) == 0

    _git(tmp_path, "clone", "-q", str(remote), str(tmp_path / "check"))
    status = yamlio.load(tmp_path / "check" / "queue" / "2026-12-20-flag-short1" / "status.yaml")
    assert status["youtube"]["url"] == "https://youtube.com/shorts/YT1"
    assert status["facebook"]["url"] == "https://www.facebook.com/reel/FB1"
    assert status["instagram"]["url"] == "https://www.instagram.com/reel/xyz/"
    assert status["tiktok"]["state"] == "manual" and status["tiktok"]["url"].endswith("/issues/1")
    assert "x" not in status
    assert status["_package"]["logged"]

    issue_posts = [json.loads(c.request.body) for c in responses.calls
                   if c.request.method == "POST" and c.request.url == f"{GH}/issues"]
    assert issue_posts[0]["title"].startswith("📱 TikTok: Flag Short 1")
    assert "AI-generated content" in issue_posts[0]["body"] and "झन्डाको कथा" in issue_posts[0]["body"]
    assert issue_posts[1]["title"] == "Autopost log"
    assert "https://youtube.com/shorts/YT1" in issue_posts[1]["body"]

    history = _git(remote, "log", "--format=%s", "main")
    assert "autopost: posting 2026-12-20-flag-short1 to YouTube" in history
    assert "autopost: 2026-12-20-flag-short1 complete" in history

    # Run again an hour later: nothing new happens.
    calls_before = len(responses.calls)
    assert main(["run", "--now", "2026-12-20 19:05"]) == 0
    assert len(responses.calls) == calls_before
    assert "Nothing is due" in capsys.readouterr().out
