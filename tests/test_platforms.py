"""Adapters against mocked platform APIs (no network)."""

from __future__ import annotations

import json

import pytest
import requests
import responses

from autopost.manifest import load_packages
from autopost.media import Media
from autopost.platforms import Context, PublishError
from autopost.platforms.facebook import Facebook
from autopost.platforms.instagram import Instagram
from autopost.platforms.tiktok import TikTokManual
from autopost.platforms.x import X
from autopost.platforms.youtube import YouTube

from .conftest import at, make_package

V = "v27.0"
GRAPH = f"https://graph.facebook.com/{V}"
META_ENV = {"META_PAGE_ID": "PAGE1", "META_PAGE_TOKEN": "page-token", "IG_USER_ID": "IG1"}
YT_ENV = {"YT_CLIENT_ID": "cid", "YT_CLIENT_SECRET": "secret", "YT_REFRESH_TOKEN": "refresh"}
X_ENV = {"X_API_KEY": "k", "X_API_SECRET": "s", "X_ACCESS_TOKEN": "t", "X_ACCESS_SECRET": "ts"}


def _ctx(repo, settings, media_dir, platform, video="short.mp4", cover=True, extra=None, notifier=None):
    data = {
        "title": "Test",
        "publish_at": "now",
        "video": video,
        "ai_generated": True,
        "caption": "नमस्ते #खुलस्त",
        platform: {"title": "शीर्षक", **(extra or {})},
    }
    files = [media_dir / video]
    if cover:
        data["cover"] = "cover.jpg"
        files.append(media_dir / "cover.jpg")
    make_package(repo, "pkg", data, files=files)
    (package,), _ = load_packages(settings.queue_dir, settings.tz)
    return Context(package, platform, settings, Media(package), notifier, at("2026-12-20T18:00"))


def _adapter(cls, settings, env):
    return cls(settings, env=env, http=requests.Session(), sleep=lambda *_: None, log=lambda *_: None)


# YouTube ----------------------------------------------------------------------------
def _yt_token(rsps):
    rsps.add(responses.POST, "https://oauth2.googleapis.com/token", json={"access_token": "at", "expires_in": 3600})


@responses.activate
def test_youtube_long_video_with_thumbnail_and_subtitles(repo, settings, media_dir):
    ctx = _ctx(repo, settings, media_dir, "youtube", video="long.mp4",
               extra={"description": "विवरण", "tags": ["खुलस्त"]})
    ctx.package.data["subtitles"] = [{"file": "subs.ne.srt", "language": "ne", "name": "नेपाली"}]
    (ctx.package.dir / "subs.ne.srt").write_text((media_dir / "subs.ne.srt").read_text(encoding="utf-8"), encoding="utf-8")
    _yt_token(responses)
    responses.add(responses.POST, "https://www.googleapis.com/upload/youtube/v3/videos",
                  headers={"Location": "https://upload.example/session1"})
    responses.add(responses.PUT, "https://upload.example/session1", json={"id": "VID1"})
    responses.add(responses.POST, "https://www.googleapis.com/upload/youtube/v3/thumbnails/set", json={})
    responses.add(responses.POST, "https://www.googleapis.com/upload/youtube/v3/captions", json={"id": "cap"})
    result = _adapter(YouTube, settings, YT_ENV).publish(ctx)
    assert result.url == "https://youtu.be/VID1" and not result.warnings
    body = json.loads(responses.calls[1].request.body)
    assert body["status"]["containsSyntheticMedia"] is True
    assert body["status"]["selfDeclaredMadeForKids"] is False
    assert body["snippet"]["defaultLanguage"] == "ne" and body["snippet"]["categoryId"] == "27"
    assert "notifySubscribers=true" in responses.calls[1].request.url
    caption_body = responses.calls[4].request.body
    assert b"multipart" not in caption_body and "नेपाली".encode() in caption_body


@responses.activate
def test_youtube_vertical_is_a_short_without_thumbnail(repo, settings, media_dir):
    ctx = _ctx(repo, settings, media_dir, "youtube")
    _yt_token(responses)
    responses.add(responses.POST, "https://www.googleapis.com/upload/youtube/v3/videos",
                  headers={"Location": "https://upload.example/s"})
    responses.add(responses.PUT, "https://upload.example/s", json={"id": "SHORT1"})
    result = _adapter(YouTube, settings, YT_ENV).publish(ctx)
    assert result.url == "https://youtube.com/shorts/SHORT1"
    assert len(responses.calls) == 3  # token, start, upload: no thumbnail for Shorts


@responses.activate
def test_youtube_recovers_when_last_part_loses_connection(repo, settings, media_dir):
    ctx = _ctx(repo, settings, media_dir, "youtube", cover=False)
    _yt_token(responses)
    responses.add(responses.POST, "https://www.googleapis.com/upload/youtube/v3/videos",
                  headers={"Location": "https://upload.example/s2"})
    responses.add(responses.PUT, "https://upload.example/s2", body=requests.ConnectionError("reset"))
    responses.add(responses.PUT, "https://upload.example/s2", json={"id": "VID2"}, status=200)
    result = _adapter(YouTube, settings, YT_ENV).publish(ctx)
    assert result.id == "VID2"
    assert responses.calls[-1].request.headers["Content-Range"].startswith("bytes */")


@responses.activate
def test_youtube_quota_is_a_temporary_error(repo, settings, media_dir):
    ctx = _ctx(repo, settings, media_dir, "youtube", cover=False)
    _yt_token(responses)
    responses.add(responses.POST, "https://www.googleapis.com/upload/youtube/v3/videos", status=403,
                  json={"error": {"message": "quota", "errors": [{"reason": "quotaExceeded"}]}})
    with pytest.raises(PublishError) as info:
        _adapter(YouTube, settings, YT_ENV).publish(ctx)
    assert info.value.retryable and not info.value.uncertain


def test_youtube_rejects_bad_titles(repo, settings, media_dir):
    ctx = _ctx(repo, settings, media_dir, "youtube", extra={"title": "<b>" + "क" * 120})
    errors, _ = _adapter(YouTube, settings, YT_ENV).validate(ctx)
    assert any("100" in e for e in errors) and any("<" in e for e in errors)


# Facebook ---------------------------------------------------------------------------
@responses.activate
def test_facebook_vertical_goes_out_as_reel_with_ai_label(repo, settings, media_dir):
    ctx = _ctx(repo, settings, media_dir, "facebook", extra={"title": None})
    responses.add(responses.POST, f"{GRAPH}/PAGE1/video_reels", json={"video_id": "R1"})
    responses.add(responses.POST, f"https://rupload.facebook.com/video-upload/{V}/R1", json={"success": True})
    responses.add(responses.POST, f"{GRAPH}/PAGE1/video_reels", json={"success": True})
    responses.add(responses.GET, f"{GRAPH}/R1", json={"status": {"video_status": "ready"}})
    responses.add(responses.GET, f"{GRAPH}/R1", json={"permalink_url": "/reel/R1"})
    result = _adapter(Facebook, settings, META_ENV).publish(ctx)
    assert result.url == "https://www.facebook.com/reel/R1"
    finish = responses.calls[2].request.url
    assert "is_ai_generated=true" in finish and "video_state=PUBLISHED" in finish
    upload = responses.calls[1].request
    assert upload.headers["Authorization"] == "OAuth page-token" and upload.headers["offset"] == "0"


@responses.activate
def test_facebook_reel_publish_without_answer_but_published(repo, settings, media_dir):
    ctx = _ctx(repo, settings, media_dir, "facebook")
    responses.add(responses.POST, f"{GRAPH}/PAGE1/video_reels", json={"video_id": "R2"})
    responses.add(responses.POST, f"https://rupload.facebook.com/video-upload/{V}/R2", json={"success": True})
    responses.add(responses.POST, f"{GRAPH}/PAGE1/video_reels", body=requests.ConnectionError("timeout"))
    responses.add(responses.GET, f"{GRAPH}/R2", json={"status": {"publishing_phase": {"publish_status": "published"}}})
    responses.add(responses.GET, f"{GRAPH}/R2", json={"status": {"video_status": "ready"}})
    responses.add(responses.GET, f"{GRAPH}/R2", json={"permalink_url": "https://www.facebook.com/reel/R2"})
    result = _adapter(Facebook, settings, META_ENV).publish(ctx)
    assert result.id == "R2"


@responses.activate
def test_facebook_reel_publish_without_answer_not_published_needs_check(repo, settings, media_dir):
    ctx = _ctx(repo, settings, media_dir, "facebook")
    responses.add(responses.POST, f"{GRAPH}/PAGE1/video_reels", json={"video_id": "R3"})
    responses.add(responses.POST, f"https://rupload.facebook.com/video-upload/{V}/R3", json={"success": True})
    responses.add(responses.POST, f"{GRAPH}/PAGE1/video_reels", body=requests.ConnectionError("timeout"))
    responses.add(responses.GET, f"{GRAPH}/R3", json={"status": {"video_status": "processing"}})
    with pytest.raises(PublishError) as info:
        _adapter(Facebook, settings, META_ENV).publish(ctx)
    assert info.value.uncertain


@responses.activate
def test_facebook_landscape_goes_out_as_page_video(repo, settings, media_dir):
    ctx = _ctx(repo, settings, media_dir, "facebook", video="long.mp4")
    responses.add(responses.POST, f"https://graph-video.facebook.com/{V}/PAGE1/videos", json={"id": "LV1"})
    responses.add(responses.GET, f"{GRAPH}/LV1", json={"permalink_url": "/khulastanp/videos/LV1/"})
    result = _adapter(Facebook, settings, META_ENV).publish(ctx)
    assert result.url == "https://www.facebook.com/khulastanp/videos/LV1/"
    assert b'name="source"' in responses.calls[0].request.body


# Instagram --------------------------------------------------------------------------
def _ig_common(rsps, container="C1"):
    rsps.add(responses.POST, f"https://rupload.facebook.com/ig-api-upload/{V}/{container}", json={"success": True})
    rsps.add(responses.GET, f"{GRAPH}/{container}", json={"status_code": "FINISHED"})
    rsps.add(responses.POST, f"{GRAPH}/IG1/media_publish", json={"id": "M1"})
    rsps.add(responses.GET, f"{GRAPH}/M1", json={"permalink": "https://www.instagram.com/reel/abc/"})


@responses.activate
def test_instagram_reel_with_hosted_cover(repo, settings, media_dir):
    ctx = _ctx(repo, settings, media_dir, "instagram")
    responses.add(responses.POST, f"{GRAPH}/PAGE1/photos", json={"id": "PH1"})
    responses.add(responses.GET, f"{GRAPH}/PH1", json={"images": [
        {"width": 320, "source": "https://cdn.example/small.jpg"},
        {"width": 1080, "source": "https://cdn.example/big.jpg"}]})
    responses.add(responses.POST, f"{GRAPH}/IG1/media", json={"id": "C1"})
    _ig_common(responses)
    responses.add(responses.DELETE, f"{GRAPH}/PH1", json={"success": True})
    result = _adapter(Instagram, settings, META_ENV).publish(ctx)
    assert result.url == "https://www.instagram.com/reel/abc/" and not result.warnings
    container_body = responses.calls[2].request.body
    assert "cover_url=https%3A%2F%2Fcdn.example%2Fbig.jpg" in container_body
    assert "media_type=REELS" in container_body and "upload_type=resumable" in container_body
    assert any(c.request.method == "DELETE" and c.request.url.startswith(f"{GRAPH}/PH1") for c in responses.calls)


@responses.activate
def test_instagram_falls_back_when_cover_refused(repo, settings, media_dir):
    ctx = _ctx(repo, settings, media_dir, "instagram")
    responses.add(responses.POST, f"{GRAPH}/PAGE1/photos", json={"id": "PH2"})
    responses.add(responses.GET, f"{GRAPH}/PH2", json={"images": [{"width": 1080, "source": "https://cdn.example/c.jpg"}]})
    responses.add(responses.POST, f"{GRAPH}/IG1/media", status=400,
                  json={"error": {"message": "The cover_url could not be downloaded", "code": 9004}})
    responses.add(responses.POST, f"{GRAPH}/IG1/media", json={"id": "C1"})
    _ig_common(responses)
    responses.add(responses.DELETE, f"{GRAPH}/PH2", json={"success": True})
    result = _adapter(Instagram, settings, META_ENV).publish(ctx)
    assert result.id == "M1"
    assert any("cover" in w for w in result.warnings)


@responses.activate
def test_instagram_processing_error_is_retryable(repo, settings, media_dir):
    ctx = _ctx(repo, settings, media_dir, "instagram", cover=False)
    responses.add(responses.POST, f"{GRAPH}/IG1/media", json={"id": "C9"})
    responses.add(responses.POST, f"https://rupload.facebook.com/ig-api-upload/{V}/C9", json={"success": True})
    responses.add(responses.GET, f"{GRAPH}/C9", json={"status_code": "ERROR", "status": "Error: video too short"})
    with pytest.raises(PublishError) as info:
        _adapter(Instagram, settings, META_ENV).publish(ctx)
    assert info.value.retryable


def test_instagram_caption_limits(repo, settings, media_dir):
    ctx = _ctx(repo, settings, media_dir, "instagram", extra={"caption": " ".join(f"#t{i}" for i in range(31))})
    errors, _ = _adapter(Instagram, settings, META_ENV).validate(ctx)
    assert any("30 hashtags" in e for e in errors)


# X ----------------------------------------------------------------------------------
@responses.activate
def test_x_video_post(repo, settings, media_dir):
    ctx = _ctx(repo, settings, media_dir, "x", extra={"text": "नयाँ भिडियो"})
    api = "https://api.x.com/2"
    responses.add(responses.POST, f"{api}/media/upload/initialize", json={"data": {"id": "MID"}})
    responses.add(responses.POST, f"{api}/media/upload/MID/append", status=204)
    responses.add(responses.POST, f"{api}/media/upload/MID/finalize",
                  json={"data": {"id": "MID", "processing_info": {"state": "pending", "check_after_secs": 1}}})
    responses.add(responses.GET, f"{api}/media/upload", json={"data": {"processing_info": {"state": "succeeded"}}})
    responses.add(responses.POST, f"{api}/tweets", json={"data": {"id": "T1"}})
    result = _adapter(X, settings, X_ENV).publish(ctx)
    assert result.url == "https://x.com/i/status/T1"
    tweet = json.loads(responses.calls[-1].request.body)
    assert tweet == {"text": "नयाँ भिडियो", "media": {"media_ids": ["MID"]}}
    auth_header = responses.calls[0].request.headers["Authorization"]
    assert (auth_header.decode() if isinstance(auth_header, bytes) else auth_header).startswith("OAuth ")


@responses.activate
def test_x_without_credits_explains(repo, settings, media_dir):
    ctx = _ctx(repo, settings, media_dir, "x", extra={"text": "hi", "media": False})
    responses.add(responses.POST, "https://api.x.com/2/tweets", status=402, json={"title": "CreditsDepleted"})
    with pytest.raises(PublishError) as info:
        _adapter(X, settings, X_ENV).publish(ctx)
    assert "credits" in str(info.value) and not info.value.retryable


def test_x_length_check(repo, settings, media_dir):
    ctx = _ctx(repo, settings, media_dir, "x", extra={"text": "क" * 281})
    errors, _ = _adapter(X, settings, X_ENV).validate(ctx)
    assert any("281 of 280" in e for e in errors)


# TikTok -----------------------------------------------------------------------------
class IssueNotifier:
    def __init__(self):
        self.tasks = []

    def tiktok_task(self, ctx):
        self.tasks.append(ctx.text("caption"))
        return {"number": 7, "html_url": "https://github.com/o/r/issues/7"}


def test_tiktok_becomes_a_task(repo, settings, media_dir):
    notifier = IssueNotifier()
    ctx = _ctx(repo, settings, media_dir, "tiktok", notifier=notifier)
    result = _adapter(TikTokManual, settings, {}).publish(ctx)
    assert result.manual and result.url.endswith("/issues/7")
    assert notifier.tasks == ["नमस्ते #खुलस्त"]
