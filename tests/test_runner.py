from __future__ import annotations

from datetime import timedelta

import pytest

from autopost.gitops import PushError
from autopost.notify import Notifier
from autopost.platforms import Adapter, PublishError, Result, build_adapters
from autopost.runner import Runner, plan
from autopost.manifest import load_packages
from autopost import yamlio

from .conftest import at, make_package, read_status


class FakeCommitter:
    def __init__(self, fail=False):
        self.messages = []
        self.fail = fail

    def commit(self, paths, message):
        if self.fail:
            raise PushError("push refused")
        self.messages.append(message)


class FakeNotifier(Notifier):
    def __init__(self, settings):
        super().__init__(None, settings, log=lambda *_: None)
        self.problems = []
        self.done = []

    def problem(self, package, platform, state, message):
        self.problems.append((package.id, platform, state))

    def package_done(self, package, status):
        self.done.append(package.id)


class FakeAdapter(Adapter):
    def __init__(self, settings, name, outcomes, committer=None):
        super().__init__(settings, env={})
        self.name = name
        self.outcomes = list(outcomes)
        self.calls = 0
        self.committer = committer
        self.marker_seen = []

    def missing_env(self):
        return []

    def publish(self, ctx):
        self.calls += 1
        if self.committer is not None:
            self.marker_seen.append(any("posting" in m for m in self.committer.messages))
        outcome = self.outcomes.pop(0) if self.outcomes else "ok"
        if isinstance(outcome, Exception):
            raise outcome
        return Result(id="id1", url=f"https://example.com/{self.name}/1")


def _runner(settings, adapters, now, committer=None, notifier=None, dry_run=False):
    return Runner(settings, adapters, notifier or FakeNotifier(settings), committer or FakeCommitter(),
                  clock=lambda: now, log=lambda *_: None, dry_run=dry_run)


@pytest.fixture
def package(repo, media_dir):
    make_package(repo, "p1", {
        "title": "Test package",
        "publish_at": "2026-12-20 18:00",
        "video": "short.mp4",
        "caption": "क्याप्सन",
        "youtube": {"title": "Title"},
        "facebook": {},
    }, files=[media_dir / "short.mp4"])
    return "p1"


def _adapters(settings, committer=None, **outcomes):
    real = build_adapters(settings, env={})
    for name in ("youtube", "facebook"):
        real[name] = FakeAdapter(settings, name, outcomes.get(name, []), committer)
    return real


def test_nothing_before_time_then_posts_once(repo, settings, package):
    adapters = _adapters(settings)
    assert _runner(settings, adapters, at("2026-12-20T17:59")).run() == 0
    assert adapters["youtube"].calls == 0
    notifier = FakeNotifier(settings)
    assert _runner(settings, adapters, at("2026-12-20T18:05"), notifier=notifier).run() == 0
    status = read_status(repo, package)
    assert status["youtube"]["state"] == "done"
    assert status["youtube"]["url"] == "https://example.com/youtube/1"
    assert status["facebook"]["state"] == "done"
    assert notifier.done == ["p1"]
    # A later run never posts it again.
    _runner(settings, adapters, at("2026-12-21T09:00")).run()
    assert adapters["youtube"].calls == 1 and adapters["facebook"].calls == 1


def test_marker_is_pushed_before_posting(repo, settings, package):
    committer = FakeCommitter()
    adapters = _adapters(settings, committer)
    _runner(settings, adapters, at("2026-12-20T18:05"), committer=committer).run()
    assert adapters["youtube"].marker_seen == [True]


def test_no_post_when_marker_cannot_be_pushed(repo, settings, package):
    adapters = _adapters(settings)
    with pytest.raises(PushError):
        _runner(settings, adapters, at("2026-12-20T18:05"), committer=FakeCommitter(fail=True)).run()
    assert adapters["youtube"].calls == 0


def test_temporary_errors_retry_then_stop(repo, settings, package):
    temp = PublishError("rate limited", retryable=True)
    adapters = _adapters(settings, youtube=[temp, temp, temp, "ok"])
    notifier = FakeNotifier(settings)
    for hour in (18, 19, 20, 21):
        _runner(settings, adapters, at(f"2026-12-20T{hour}:05"), notifier=notifier).run()
    assert adapters["youtube"].calls == 3  # max_attempts
    status = read_status(repo, package)["youtube"]
    assert status["state"] == "failed" and status["attempts"] == 3
    assert notifier.problems == [("p1", "youtube", "failed")]


def test_permanent_error_is_not_retried(repo, settings, package):
    adapters = _adapters(settings, youtube=[PublishError("title rejected")])
    _runner(settings, adapters, at("2026-12-20T18:05")).run()
    _runner(settings, adapters, at("2026-12-20T19:05")).run()
    assert adapters["youtube"].calls == 1


@pytest.mark.parametrize("error", [PublishError("no answer", uncertain=True), RuntimeError("boom")])
def test_unknown_outcome_is_never_retried(repo, settings, package, error):
    adapters = _adapters(settings, youtube=[error])
    notifier = FakeNotifier(settings)
    _runner(settings, adapters, at("2026-12-20T18:05"), notifier=notifier).run()
    _runner(settings, adapters, at("2026-12-20T19:05"), notifier=notifier).run()
    assert adapters["youtube"].calls == 1
    assert read_status(repo, package)["youtube"]["state"] == "needs_check"
    assert ("p1", "youtube", "needs_check") in notifier.problems


def test_run_that_died_mid_post_becomes_needs_check(repo, settings, package):
    yamlio.dump({"youtube": {"state": "in_progress", "started_at": "2026-12-20T18:05:00+05:45", "attempts": 1}},
                repo / "queue" / package / "status.yaml")
    adapters = _adapters(settings)
    _runner(settings, adapters, at("2026-12-20T18:30")).run()  # still within the window: leave it
    assert read_status(repo, package)["youtube"]["state"] == "in_progress"
    _runner(settings, adapters, at("2026-12-20T19:05")).run()
    assert read_status(repo, package)["youtube"]["state"] == "needs_check"
    assert adapters["youtube"].calls == 0


def test_hold_and_pause(repo, settings, package):
    adapters = _adapters(settings)
    settings.raw["paused"] = True
    _runner(settings, adapters, at("2026-12-20T18:05")).run()
    settings.raw["paused"] = False
    data = yamlio.load(repo / "queue" / package / "post.yaml")
    data["hold"] = True
    (repo / "queue" / package / "post.yaml").write_text(yamlio_dump(data), encoding="utf-8")
    _runner(settings, adapters, at("2026-12-20T18:05")).run()
    assert adapters["youtube"].calls == 0


def yamlio_dump(data):
    import yaml

    return yaml.safe_dump(data, allow_unicode=True, sort_keys=False)


def test_missing_secrets_reported_once_then_posts_when_added(repo, settings, package):
    adapters = build_adapters(settings, env={})
    adapters["youtube"] = FakeAdapter(settings, "youtube", [])
    notifier = FakeNotifier(settings)
    _runner(settings, adapters, at("2026-12-20T18:05"), notifier=notifier).run()
    _runner(settings, adapters, at("2026-12-20T19:05"), notifier=notifier).run()
    assert notifier.problems == [("p1", "facebook", "blocked")]
    assert read_status(repo, package)["facebook"]["state"] == "blocked"
    adapters["facebook"] = FakeAdapter(settings, "facebook", [])
    _runner(settings, adapters, at("2026-12-20T20:05"), notifier=notifier).run()
    assert read_status(repo, package)["facebook"]["state"] == "done"


def test_invalid_time_reported_once_until_fixed(repo, settings, package):
    path = repo / "queue" / package / "post.yaml"
    data = yamlio.load(path)
    data["publish_at"] = "next friday"
    path.write_text(yamlio_dump(data), encoding="utf-8")
    adapters = _adapters(settings)
    notifier = FakeNotifier(settings)
    _runner(settings, adapters, at("2026-12-20T18:05"), notifier=notifier).run()
    _runner(settings, adapters, at("2026-12-20T19:05"), notifier=notifier).run()
    assert notifier.problems.count(("p1", "youtube", "invalid")) == 1
    data["publish_at"] = "2026-12-20 18:00"
    path.write_text(yamlio_dump(data), encoding="utf-8")
    _runner(settings, adapters, at("2026-12-20T20:05"), notifier=notifier).run()
    assert read_status(repo, package)["youtube"]["state"] == "done"


def test_dry_run_changes_nothing(repo, settings, package):
    adapters = _adapters(settings)
    _runner(settings, adapters, at("2026-12-20T18:05"), dry_run=True).run()
    assert adapters["youtube"].calls == 0
    assert not (repo / "queue" / package / "status.yaml").exists()


def test_platform_switched_off_is_ignored(repo, settings, package):
    settings.raw["platforms"]["facebook"]["enabled"] = False
    adapters = _adapters(settings)
    _runner(settings, adapters, at("2026-12-20T18:05")).run()
    status = read_status(repo, package)
    assert "facebook" not in status and status["youtube"]["state"] == "done"


def test_waits_for_video_uploaded_later(repo, settings, media_dir):
    make_package(repo, "late", {
        "title": "Late upload", "publish_at": "now", "video": "short.mp4",
        "caption": "c", "youtube": {"title": "t"}, "facebook": {},
    })
    adapters = _adapters(settings)
    notifier = FakeNotifier(settings)
    told = []
    notifier.waiting = lambda package, missing: told.append((package.id, missing))
    _runner(settings, adapters, at("2026-12-20T18:05"), notifier=notifier).run()
    _runner(settings, adapters, at("2026-12-20T19:05"), notifier=notifier).run()
    assert told == [("late", ["short.mp4"])]  # told once, not every hour
    assert read_status(repo, "late")["youtube"]["state"] == "waiting"
    import shutil
    shutil.copy(media_dir / "short.mp4", repo / "queue" / "late" / "short.mp4")
    _runner(settings, adapters, at("2026-12-20T20:05"), notifier=notifier).run()
    assert read_status(repo, "late")["youtube"]["state"] == "done"
    assert adapters["youtube"].calls == 1


def test_plan_is_read_only(repo, settings, package):
    packages, _ = load_packages(settings.queue_dir, settings.tz)
    actions = plan(settings, packages, _adapters(settings), at("2026-12-20T18:05"))
    assert [(a.platform, a.kind) for a in actions] == [("youtube", "post"), ("facebook", "post")]
    assert not (repo / "queue" / package / "status.yaml").exists()
