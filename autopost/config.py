"""settings.yaml, merged over sensible defaults."""

from __future__ import annotations

import copy
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

from . import yamlio

DEFAULTS = {
    "paused": False,
    "timezone": "Asia/Kathmandu",
    "max_attempts": 3,
    "meta_api_version": "v27.0",
    "platforms": {
        "youtube": {
            "enabled": True,
            "category_id": "27",
            "privacy": "public",
            "language": "ne",
            "made_for_kids": False,
            "notify_subscribers": True,
        },
        "facebook": {"enabled": True, "format": "auto"},
        "instagram": {"enabled": True, "share_to_feed": True},
        "x": {"enabled": False},
        "tiktok": {"enabled": True, "mode": "manual"},
    },
    "notify": {"issues": True, "log_issue": "Autopost log"},
}


def _merge(base: dict, extra: dict | None) -> dict:
    out = copy.deepcopy(base)
    for key, value in (extra or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


@dataclass
class Settings:
    root: Path
    raw: dict

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(str(self.raw.get("timezone") or "Asia/Kathmandu"))

    @property
    def paused(self) -> bool:
        return bool(self.raw.get("paused"))

    @property
    def max_attempts(self) -> int:
        return max(1, int(self.raw.get("max_attempts") or 3))

    @property
    def meta_api_version(self) -> str:
        return str(self.raw.get("meta_api_version") or "v27.0")

    @property
    def queue_dir(self) -> Path:
        return self.root / "queue"

    @property
    def notify(self) -> dict:
        return self.raw.get("notify") or {}

    def platform(self, name: str) -> dict:
        return (self.raw.get("platforms") or {}).get(name) or {}

    def enabled(self, name: str) -> bool:
        return bool(self.platform(name).get("enabled", False))


def load_settings(root: Path) -> Settings:
    path = root / "settings.yaml"
    data = yamlio.load(path) if path.exists() else {}
    if not isinstance(data, dict):
        raise ValueError("settings.yaml must contain fields such as paused: and platforms:")
    return Settings(root=root, raw=_merge(DEFAULTS, data))
