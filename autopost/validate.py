"""Check packages before anything is posted (used by `validate` and the PR workflow)."""

from __future__ import annotations

from .manifest import PLATFORM_LABELS, load_packages
from .media import Media
from .platforms import Context
from .timeutil import utcnow


def validate_package(package, settings, adapters, media, check_media: bool = True):
    errors: list[str] = []
    warnings: list[str] = []
    try:
        package.publish_at()
    except ValueError as exc:
        errors.append(str(exc))
    names = package.platforms()
    if not names:
        errors.append("add at least one platform section: youtube:, facebook:, instagram:, x: or tiktok:")
    for name in names:
        try:
            package.options(name)
            package.publish_at(name)
        except ValueError as exc:
            errors.append(f"{name}: {exc}")

    files = []
    if package.video:
        files.append(("video", package.video))
    else:
        errors.append("add video: with the video's file name")
    if package.cover:
        files.append(("cover", package.cover))
    for sub in package.subtitles:
        if sub.get("file"):
            files.append(("subtitles", str(sub["file"])))
    if check_media:
        for kind, name in files:
            try:
                if not media.exists(name):
                    errors.append(
                        f"{kind} file {name} is not in queue/{package.id}/ or the release media-{package.id}"
                    )
            except Exception as exc:
                errors.append(f"could not look for {name}: {exc}")

    if errors:
        return errors, warnings  # platform checks would only repeat these problems
    for name in names:
        label = PLATFORM_LABELS[name]
        if not settings.enabled(name):
            warnings.append(f"{label} is switched off in settings.yaml, so it will be skipped")
            continue
        try:
            ctx = Context(package, name, settings, media, None, utcnow(), check_media=check_media)
            platform_errors, platform_warnings = adapters[name].validate(ctx)
        except Exception as exc:
            platform_errors, platform_warnings = [f"{name}: {exc}"], []
        errors += platform_errors
        warnings += platform_warnings
    return errors, warnings


def validate_all(settings, adapters, github=None, only=None, check_media=True, extra_dirs=(), log=print) -> int:
    packages, load_errors = load_packages(settings.queue_dir, settings.tz)
    failed = 0
    for error in load_errors:
        if only and error.id != only:
            continue
        log(f"✗ {error.id}: {error.message}")
        failed += 1
    for package in packages:
        if only and package.id != only:
            continue
        media = Media(package, github, extra_dirs=extra_dirs)
        errors, warnings = validate_package(package, settings, adapters, media, check_media)
        mark = "✗" if errors else "✓"
        log(f"{mark} {package.id}: {package.title}")
        for message in errors:
            log(f"    error: {message}")
        for message in warnings:
            log(f"    note: {message}")
        failed += bool(errors)
    if not packages and not load_errors:
        log("The queue is empty.")
    return 1 if failed else 0
