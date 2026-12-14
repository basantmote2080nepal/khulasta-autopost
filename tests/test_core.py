from __future__ import annotations

from zoneinfo import ZoneInfo

import pytest

from autopost import yamlio
from autopost.github_api import asset_name
from autopost.manifest import load_packages
from autopost.mp4info import _ffprobe, probe_mp4
from autopost.textcheck import hashtags, has_link, x_length
from autopost.timeutil import NOW, parse_when

from .conftest import make_package

NPT = ZoneInfo("Asia/Kathmandu")


def test_times_are_read_in_nepal_time():
    local = parse_when("2026-12-15 18:00", NPT)
    assert local.utcoffset().total_seconds() == 5 * 3600 + 45 * 60
    assert local.hour == 18
    explicit = parse_when("2026-12-15T12:15:00+00:00", NPT)
    assert explicit == local
    assert parse_when("now", NPT) == NOW


@pytest.mark.parametrize("bad", ["", None, "2026-12-15", "tomorrow evening"])
def test_bad_times_explain_themselves(bad):
    with pytest.raises(ValueError):
        parse_when(bad, NPT)


def test_yaml_keeps_times_as_text():
    data = yamlio.loads("publish_at: 2026-12-15 18:00:00\nday: 2026-12-15\n")
    assert data == {"publish_at": "2026-12-15 18:00:00", "day": "2026-12-15"}


def test_x_counting_rules():
    assert x_length("नमस्ते") == 6  # Devanagari counts 1 per character
    assert x_length("abc https://youtu.be/abc123") == 4 + 23
    assert x_length("youtu.be/abc") == 23
    assert x_length("👍🏽") == 2
    assert x_length("中") == 2
    assert has_link("पूरा भिडियो: youtu.be/RGI3dtFyp24")
    assert hashtags("#खुलस्त #Nepal test#no") == ["#खुलस्त", "#Nepal"]


def test_mp4_reader_matches_ffprobe(media_dir):
    for name, (w, h) in (("short.mp4", (270, 480)), ("long.mp4", (640, 360))):
        mine = probe_mp4(media_dir / name)
        ref = _ffprobe(media_dir / name)
        assert (mine.width, mine.height) == (w, h) == (ref.width, ref.height)
        assert abs(mine.duration - ref.duration) < 0.15


def test_github_renames_assets_like_this():
    assert asset_name("Civics short1 upload.mp4") == "Civics.short1.upload.mp4"
    assert asset_name("cover (final).jpg") == "cover.final.jpg"


def test_manifest_platforms_caption_fallback_and_own_time(repo):
    make_package(repo, "2026-12-20-a", {
        "title": "Test",
        "publish_at": "2026-12-20 18:00",
        "video": "short.mp4",
        "caption": "default caption",
        "youtube": {"title": "T"},
        "facebook": {"caption": "own caption"},
        "instagram": {},
        "x": {"skip": True},
        "tiktok": {"publish_at": "2026-12-20 19:00"},
    })
    (package,), errors = load_packages(repo / "queue", NPT)
    assert not errors
    assert package.platforms() == ["youtube", "facebook", "instagram", "tiktok"]
    assert package.options("instagram")["caption"] == "default caption"
    assert package.options("facebook")["caption"] == "own caption"
    assert package.publish_at("tiktok").hour == 19
    assert package.publish_at("youtube").hour == 18


def test_broken_manifest_does_not_hide_others(repo):
    make_package(repo, "good", {"publish_at": "now", "video": "a.mp4", "youtube": {"title": "x"}})
    bad = repo / "queue" / "bad"
    bad.mkdir()
    (bad / "post.yaml").write_text("title: [unclosed\n", encoding="utf-8")
    (repo / "queue" / "_drafts").mkdir()
    packages, errors = load_packages(repo / "queue", NPT)
    assert [p.id for p in packages] == ["good"]
    assert [e.id for e in errors] == ["bad"]
