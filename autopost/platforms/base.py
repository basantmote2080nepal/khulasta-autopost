"""Shared adapter pieces."""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import requests


class PublishError(Exception):
    """A posting failure.

    retryable: safe to try again later (nothing was published).
    uncertain: the outcome is unknown; never retried automatically.
    """

    def __init__(self, message: str, *, retryable: bool = False, uncertain: bool = False):
        super().__init__(message)
        self.retryable = retryable
        self.uncertain = uncertain


@dataclass
class Result:
    id: str | None
    url: str | None
    manual: bool = False
    warnings: list[str] = field(default_factory=list)


def short(text, limit: int = 400) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit] + "…"


class MediaUnavailable(FileNotFoundError):
    """Raised during a quick check (--no-media) instead of looking at the video."""


class Context:
    """Everything an adapter needs for one package on one platform."""

    def __init__(self, package, platform: str, settings, media, notifier, now: datetime, check_media: bool = True):
        self.package = package
        self.platform = platform
        self.settings = settings
        self.media = media
        self.notifier = notifier
        self.now = now
        self.check_media = check_media
        self.options = package.options(platform)

    def text(self, *keys: str, required: bool = True) -> str:
        for key in keys:
            value = self.options.get(key)
            if value is not None and str(value).strip():
                return str(value).strip()
        if required:
            raise ValueError(f"{self.platform}: add '{keys[0]}:' under {self.platform}: (or a top-level caption:)")
        return ""

    def video_path(self) -> Path:
        if not self.package.video:
            raise ValueError("post.yaml has no video:")
        return self.media.path(self.package.video)

    def video_info(self):
        if not self.check_media:
            raise MediaUnavailable("media checks skipped")
        if not self.package.video:
            raise ValueError("post.yaml has no video:")
        return self.media.info(self.package.video)

    def cover_path(self) -> Path | None:
        return self.media.path(self.package.cover) if self.package.cover else None


class Adapter:
    name = ""
    required_env: tuple[str, ...] = ()

    def __init__(self, settings, env=None, http=None, sleep=time.sleep, log=print):
        self.settings = settings
        self.env = os.environ if env is None else env
        self.http = http or requests.Session()
        self.sleep = sleep
        self.log = log

    @property
    def conf(self) -> dict:
        return self.settings.platform(self.name)

    def missing_env(self) -> list[str]:
        return [key for key in self.required_env if not self.env.get(key)]

    def validate(self, ctx: Context) -> tuple[list[str], list[str]]:
        return [], []

    def publish(self, ctx: Context) -> Result:
        raise NotImplementedError

    def check(self) -> str:
        """Confirm the credentials work; return the account name."""
        return "no check available"
