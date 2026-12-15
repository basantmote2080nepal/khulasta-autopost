"""Command line: python -m autopost <command>."""

from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime
from pathlib import Path

import requests

from . import auth
from .config import load_settings
from .github_api import GitHub
from .gitops import Committer, PushError
from .manifest import PLATFORM_LABELS, PLATFORMS, load_packages
from .notify import Notifier
from .platforms import build_adapters
from .runner import Runner, plan
from .status import PackageStatus
from .timeutil import human, parse_when, utcnow
from .validate import validate_all

TEMPLATE = Path(__file__).with_name("template_post.yaml")


def load_dotenv(root: Path) -> None:
    """Read KEY=value lines from <root>/.env into the environment (local runs, e.g. from n8n).

    Values already set in the environment win. The file is git-ignored."""
    path = root / ".env"
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _now(value: str | None, settings) -> datetime:
    return parse_when(value, settings.tz) if value else utcnow()


def _use_utf8_output() -> None:
    """Windows consoles default to cp1252, which cannot print the arrows and Nepali text in the log."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure:
            reconfigure(encoding="utf-8", errors="replace")


def main(argv=None) -> int:
    _use_utf8_output()
    parser = argparse.ArgumentParser(prog="python -m autopost", description="Khulasta scheduled posting")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("run", help="post everything that is due")
    p.add_argument("--dry-run", action="store_true", help="check and report, post nothing")
    p.add_argument("--only", help="only this package (folder name)")
    p.add_argument("--platform", action="append", choices=PLATFORMS)
    p.add_argument("--now", help="pretend it is this time (testing)")

    p = sub.add_parser("due", help="exit 0 if something needs doing, 3 if not")
    p.add_argument("--now")

    p = sub.add_parser("validate", help="check post.yaml files and their media")
    p.add_argument("--only")
    p.add_argument("--no-media", action="store_true", help="skip file and video checks")
    p.add_argument("--media-dir", action="append", default=[], help="also look for files here")

    sub.add_parser("status", help="show what is queued and what was posted")

    p = sub.add_parser("check", help="confirm each platform's secrets work")
    p.add_argument("--platform", action="append", choices=PLATFORMS)

    p = sub.add_parser("new", help="create queue/<id>/post.yaml from the template")
    p.add_argument("id", help="folder name, e.g. 2026-12-20-budget-short1")

    p = sub.add_parser("retry", help="forget a platform's result so it is posted again")
    p.add_argument("id")
    p.add_argument("platform", choices=PLATFORMS)

    p = sub.add_parser("auth", help="one-time sign-in helpers (run on your computer)")
    auth_sub = p.add_subparsers(dest="service", required=True)
    yt = auth_sub.add_parser("youtube")
    yt.add_argument("--client-id", required=True)
    yt.add_argument("--client-secret", required=True)
    yt.add_argument("--port", type=int, default=8765)
    yt.add_argument("--save", action="store_true", help="write the values into .env")
    mt = auth_sub.add_parser("meta")
    mt.add_argument("--app-id", required=True)
    mt.add_argument("--app-secret", required=True)
    mt.add_argument("--user-token", required=True)
    mt.add_argument("--save", action="store_true", help="write the values into .env")

    args = parser.parse_args(argv)
    root = Path(os.environ.get("AUTOPOST_ROOT") or Path.cwd()).resolve()
    load_dotenv(root)
    settings = load_settings(root)

    if args.command == "auth":
        if args.service == "youtube":
            refresh = auth.youtube(args.client_id, args.client_secret, args.port)
            if args.save:
                auth.save_env(root, {"YT_CLIENT_ID": args.client_id, "YT_CLIENT_SECRET": args.client_secret,
                                     "YT_REFRESH_TOKEN": refresh})
        else:
            pages = auth.meta(args.app_id, args.app_secret, args.user_token, settings.meta_api_version)
            if args.save:
                page = next((p for p in pages if "khulasta" in p["name"].lower() or "खुलस्त" in p["name"]), pages[0])
                values = {"META_PAGE_ID": page["id"], "META_PAGE_TOKEN": page["access_token"]}
                ig = page.get("instagram_business_account") or {}
                if ig.get("id"):
                    values["IG_USER_ID"] = ig["id"]
                auth.save_env(root, values)
        return 0

    http = requests.Session()
    http.headers["User-Agent"] = "khulasta-autopost/1.0"
    github = GitHub.from_env(http)
    adapters = build_adapters(settings, http=http)

    if args.command == "run":
        committer = Committer(root, enabled=os.environ.get("AUTOPOST_COMMIT") == "1" and not args.dry_run)
        clock = (lambda: _now(args.now, settings)) if args.now else utcnow
        runner = Runner(settings, adapters, Notifier(github, settings), committer, github=github,
                        clock=clock, dry_run=args.dry_run)
        try:
            return runner.run(only=args.only, platforms=args.platform)
        except PushError as exc:
            print(f"Stopped: {exc}. Nothing further was posted; the next run will sort it out.")
            return 2

    if args.command == "due":
        packages, errors = load_packages(settings.queue_dir, settings.tz)
        actions = plan(settings, packages, adapters, _now(args.now, settings))
        for action in actions:
            print(f"{action.kind}: {action.package.id} → {PLATFORM_LABELS[action.platform]}")
        if settings.paused:
            print("Paused in settings.yaml.")
        return 0 if actions else 3

    if args.command == "validate":
        return validate_all(settings, adapters, github, only=args.only, check_media=not args.no_media,
                            extra_dirs=args.media_dir)

    if args.command == "status":
        packages, errors = load_packages(settings.queue_dir, settings.tz)
        if settings.paused:
            print("⏸  Paused in settings.yaml\n")
        for package in packages:
            try:
                when = human(package.publish_at(), settings.tz)
            except ValueError:
                when = "invalid time"
            hold = "  (on hold)" if package.hold else ""
            print(f"{package.id}  ·  {when}{hold}\n  {package.title}")
            status = PackageStatus(package.dir / "status.yaml")
            for name in package.platforms():
                entry = status.get(name)
                state = entry.get("state") or ("waiting" if settings.enabled(name) else "switched off")
                print(f"    {PLATFORM_LABELS[name]:<10} {state:<12} {entry.get('url') or entry.get('error') or ''}")
        for error in errors:
            print(f"{error.id}: {error.message}")
        if not packages and not errors:
            print("The queue is empty.")
        return 0

    if args.command == "check":
        failed = 0
        for name in args.platform or PLATFORMS:
            label = PLATFORM_LABELS[name]
            if not settings.enabled(name):
                print(f"{label:<10} switched off")
                continue
            missing = adapters[name].missing_env()
            if missing:
                print(f"{label:<10} missing secrets: {', '.join(missing)}")
                failed += 1
                continue
            try:
                print(f"{label:<10} ok: {adapters[name].check()}")
            except Exception as exc:
                print(f"{label:<10} FAILED: {exc}")
                failed += 1
        return 1 if failed else 0

    if args.command == "new":
        folder = settings.queue_dir / args.id
        if folder.exists():
            print(f"{folder} already exists")
            return 1
        folder.mkdir(parents=True)
        (folder / "post.yaml").write_text(TEMPLATE.read_text(encoding="utf-8"), encoding="utf-8")
        print(f"Created {folder / 'post.yaml'}")
        return 0

    if args.command == "retry":
        status = PackageStatus(settings.queue_dir / args.id / "status.yaml")
        if status.clear(args.platform):
            status.data.get("_package", {}).pop("logged", None)
            status.save()
            print(f"{args.id} → {PLATFORM_LABELS[args.platform]} will be posted on the next run.")
        else:
            print("Nothing recorded for that platform yet.")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
