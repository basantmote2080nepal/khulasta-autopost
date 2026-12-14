"""Decide what is due, check it, post it, and record the result."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from .manifest import PLATFORM_LABELS, Package, load_packages
from .media import Media
from .platforms import Context, PublishError
from .status import FINAL_STATES, PackageStatus
from .timeutil import human, parse_stamp, stamp, utcnow

# A run is stopped by GitHub after 40 minutes, so an older "in_progress" means it died mid-post.
STALE_AFTER = timedelta(minutes=50)


@dataclass
class Action:
    package: Package
    platform: str
    kind: str  # post | stale | blocked | invalid
    detail: str = ""


def plan(settings, packages, adapters, now: datetime) -> list[Action]:
    """Everything that needs doing right now. Pure: reads files, changes nothing."""
    actions: list[Action] = []
    if settings.paused:
        return actions
    for package in packages:
        if package.hold:
            continue
        status = PackageStatus(package.dir / "status.yaml")
        for name in package.platforms():
            if not settings.enabled(name):
                continue
            entry = status.get(name)
            state = entry.get("state")
            if state in FINAL_STATES:
                continue
            if state == "in_progress":
                started = parse_stamp(entry.get("started_at"))
                if started is None or now - started > STALE_AFTER:
                    actions.append(Action(package, name, "stale"))
                continue
            if state == "failed":
                if not entry.get("retryable") or int(entry.get("attempts", 0)) >= settings.max_attempts:
                    continue
            if state == "invalid" and entry.get("manifest") == package.manifest_hash:
                continue  # unchanged since it was found invalid
            try:
                due = package.publish_at(name)
            except ValueError as exc:
                actions.append(Action(package, name, "invalid", str(exc)))
                continue
            if due > now:
                continue
            missing = adapters[name].missing_env()
            if missing:
                if state == "blocked" and entry.get("missing") == missing:
                    continue  # already reported
                actions.append(Action(package, name, "blocked", ", ".join(missing)))
                continue
            actions.append(Action(package, name, "post"))
    return actions


class Runner:
    def __init__(self, settings, adapters, notifier, committer, github=None, clock=utcnow, log=print,
                 dry_run: bool = False, cache_dir=None):
        self.settings = settings
        self.adapters = adapters
        self.notifier = notifier
        self.committer = committer
        self.github = github
        self.clock = clock
        self.log = log
        self.dry_run = dry_run
        self.cache_dir = cache_dir
        self.problems = 0
        self._waiting_told: set[str] = set()

    @property
    def tz(self):
        return self.settings.tz

    def run(self, only: str | None = None, platforms: list[str] | None = None) -> int:
        if self.settings.paused:
            self.log("Paused in settings.yaml: nothing will be posted.")
            return 0
        packages, load_errors = load_packages(self.settings.queue_dir, self.tz)
        for error in load_errors:
            self.log(f"Skipped {error.id}: {error.message}")
            self.problems += 1
        if only:
            packages = [p for p in packages if p.id == only]
        now = self.clock()
        actions = plan(self.settings, packages, self.adapters, now)
        if platforms:
            actions = [a for a in actions if a.platform in platforms]
        if not actions:
            self.log(f"Nothing is due ({human(now, self.tz)} Nepal time).")
            return 1 if self.problems else 0

        media_cache: dict[str, Media] = {}
        statuses: dict[str, PackageStatus] = {}
        for action in actions:
            package = action.package
            status = statuses.setdefault(package.id, PackageStatus(package.dir / "status.yaml"))
            media = media_cache.setdefault(package.id, Media(package, self.github, self.cache_dir))
            label = PLATFORM_LABELS[action.platform]
            if action.kind == "stale":
                self._stale(package, status, action.platform)
            elif action.kind == "blocked":
                self._blocked(package, status, action.platform, action.detail)
            elif action.kind == "invalid":
                self._invalid(package, status, action.platform, [action.detail])
            else:
                self.log(f"→ {package.id}: {label}")
                self._post(package, status, media, action.platform)

        if not self.dry_run:
            for package_id, status in statuses.items():
                package = next(a.package for a in actions if a.package.id == package_id)
                self._log_if_complete(package, status)
        return 1 if self.problems else 0

    # Recording ------------------------------------------------------------------------
    def _save(self, package: Package, status: PackageStatus, message: str) -> None:
        if self.dry_run:
            return
        status.save()
        self.committer.commit([status.path], message)

    def _record(self, package, status, platform, state, message=None, **fields) -> None:
        status.set(platform, state=state, at=stamp(self.clock(), self.tz), **fields)
        label = PLATFORM_LABELS[platform]
        self._save(package, status, message or f"autopost: {package.id} → {label}: {state}")

    def _stale(self, package, status, platform) -> None:
        entry = status.get(platform)
        message = (
            "A run stopped while posting this. Check the platform: if the post is there, set "
            "state: done and add url:; if not, delete this block to post it again."
        )
        self._record(package, status, platform, "needs_check", error=message, attempts=entry.get("attempts"))
        self.notifier.problem(package, platform, "needs_check", message)
        self.problems += 1

    def _blocked(self, package, status, platform, missing: str) -> None:
        names = [m.strip() for m in missing.split(",")]
        self._record(package, status, platform, "blocked", missing=names,
                     error=f"missing GitHub secrets: {missing}")
        self.notifier.problem(package, platform, "blocked", f"Missing GitHub secrets: {missing}")
        self.problems += 1

    def _invalid(self, package, status, platform, errors: list[str]) -> None:
        if self.dry_run:
            self.log(f"[dry run] {package.id} → {PLATFORM_LABELS[platform]} has problems: {'; '.join(errors)}")
            self.problems += 1
            return
        self._record(package, status, platform, "invalid", errors=errors, manifest=package.manifest_hash)
        self.notifier.problem(package, platform, "invalid", "\n".join(errors))
        self.problems += 1

    # Posting --------------------------------------------------------------------------
    def _files_ready(self, package, status, media, platform) -> bool:
        """Videos may be uploaded after the post.yaml is pushed: wait for them instead of failing."""
        names = [package.video, package.cover] + [str(s["file"]) for s in package.subtitles if s.get("file")]
        try:
            missing = [name for name in names if name and not media.exists(name)]
        except Exception as exc:  # GitHub unreachable: try again next run, change nothing
            self.log(f"   could not look for the files right now ({exc}); trying again next run")
            return False
        if not missing:
            return True
        previous = status.get(platform)
        if previous.get("state") != "waiting" or previous.get("missing") != missing:
            if self.dry_run:
                self.log(f"[dry run] {package.id} is waiting for: {', '.join(missing)}")
                return False
            self._record(package, status, platform, "waiting", missing=missing,
                         error=f"waiting for files: {', '.join(missing)}")
            if package.id not in self._waiting_told:
                self._waiting_told.add(package.id)
                self.notifier.waiting(package, missing)
        return False

    def _post(self, package, status, media, platform) -> None:
        adapter = self.adapters[platform]
        label = PLATFORM_LABELS[platform]
        if not self._files_ready(package, status, media, platform):
            return
        try:
            ctx = Context(package, platform, self.settings, media, self.notifier, self.clock())
            errors, warnings = adapter.validate(ctx)
        except Exception as exc:
            ctx, errors, warnings = None, [f"{platform}: {exc}"], []
        for warning in warnings:
            self.log(f"   note: {warning}")
        if errors:
            self._invalid(package, status, platform, errors)
            return
        if self.dry_run:
            self.log(f"[dry run] would post {package.id} to {label}")
            return

        previous = status.get(platform)
        attempts = int(previous.get("attempts", 0)) + 1
        status.set(platform, state="in_progress", started_at=stamp(self.clock(), self.tz), attempts=attempts)
        # Pushed before posting; if this push fails the run stops and nothing is posted.
        self._save(package, status, f"autopost: posting {package.id} to {label}")

        try:
            result = adapter.publish(ctx)
        except PublishError as exc:
            if exc.uncertain:
                self._record(package, status, platform, "needs_check", error=str(exc), attempts=attempts)
                self.notifier.problem(package, platform, "needs_check", str(exc))
                self.problems += 1
                return
            final = not exc.retryable or attempts >= self.settings.max_attempts
            self._record(package, status, platform, "failed", error=str(exc), retryable=exc.retryable,
                         attempts=attempts)
            self.log(f"   failed: {exc}" + ("" if final else " (will try again next run)"))
            if final:
                self.notifier.problem(package, platform, "failed", str(exc))
                self.problems += 1
            return
        except Exception as exc:  # unknown territory: never risk a double post
            message = f"Unexpected error while posting: {exc!r}"
            self._record(package, status, platform, "needs_check", error=message, attempts=attempts)
            self.notifier.problem(package, platform, "needs_check", message)
            self.problems += 1
            return

        state = "manual" if result.manual else "done"
        self._record(
            package, status, platform, state,
            message=f"autopost: {package.id} → {label}: {result.url or state}",
            url=result.url, id=result.id, attempts=attempts, warnings=result.warnings or None,
        )
        self.log(f"   {state}: {result.url or ''}")
        for warning in result.warnings:
            self.log(f"   note: {warning}")

    def _log_if_complete(self, package, status) -> None:
        if status.meta().get("logged"):
            return
        states = []
        for platform in package.platforms():
            if not self.settings.enabled(platform):
                continue
            entry = status.get(platform)
            state = entry.get("state")
            final_failure = state == "failed" and (
                not entry.get("retryable") or int(entry.get("attempts", 0)) >= self.settings.max_attempts
            )
            if state not in FINAL_STATES and not final_failure:
                return  # something is still pending
            states.append(state)
        if not any(s in ("done", "manual") for s in states):
            return
        self.notifier.package_done(package, status)
        status.set_meta(logged=stamp(self.clock(), self.tz))
        self._save(package, status, f"autopost: {package.id} complete")
