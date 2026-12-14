"""Post packages: queue/<package>/post.yaml."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from . import yamlio
from .timeutil import parse_when

PLATFORMS = ("youtube", "facebook", "instagram", "x", "tiktok")
PLATFORM_LABELS = {
    "youtube": "YouTube",
    "facebook": "Facebook",
    "instagram": "Instagram",
    "x": "X",
    "tiktok": "TikTok",
}


@dataclass
class Package:
    id: str
    dir: Path
    data: dict
    tz: ZoneInfo

    @property
    def title(self) -> str:
        return str(self.data.get("title") or self.id)

    @property
    def hold(self) -> bool:
        return bool(self.data.get("hold", False))

    @property
    def video(self) -> str | None:
        value = self.data.get("video")
        return str(value) if value else None

    @property
    def cover(self) -> str | None:
        value = self.data.get("cover")
        return str(value) if value else None

    @property
    def ai_generated(self) -> bool:
        return bool(self.data.get("ai_generated", True))

    @property
    def subtitles(self) -> list[dict]:
        subs = self.data.get("subtitles") or []
        return [s for s in subs if isinstance(s, dict)]

    @property
    def manifest_hash(self) -> str:
        path = self.dir / "post.yaml"
        return hashlib.sha256(path.read_bytes()).hexdigest()[:16] if path.exists() else ""

    def platforms(self) -> list[str]:
        """Platforms this package asks for, in a fixed order."""
        names = []
        for name in PLATFORMS:
            if name not in self.data:
                continue
            section = self.data.get(name)
            if isinstance(section, dict) and section.get("skip"):
                continue
            names.append(name)
        return names

    def options(self, platform: str) -> dict:
        section = self.data.get(platform) or {}
        if not isinstance(section, dict):
            raise ValueError(f"'{platform}:' must hold fields such as caption:, not a single value")
        merged = {}
        if self.data.get("caption"):
            merged["caption"] = self.data["caption"]
        merged.update(section)
        return merged

    def publish_at(self, platform: str | None = None) -> datetime:
        value = self.data.get("publish_at")
        if platform:
            section = self.data.get(platform)
            if isinstance(section, dict) and section.get("publish_at"):
                value = section["publish_at"]
        return parse_when(value, self.tz)


@dataclass
class LoadError:
    id: str
    dir: Path
    message: str


def load_packages(queue_dir: Path, tz: ZoneInfo) -> tuple[list[Package], list[LoadError]]:
    """Read every queue/<package>/post.yaml. Folders starting with _ or . are ignored."""
    packages: list[Package] = []
    errors: list[LoadError] = []
    if not queue_dir.is_dir():
        return packages, errors
    for folder in sorted(p for p in queue_dir.iterdir() if p.is_dir()):
        if folder.name.startswith((".", "_")):
            continue
        manifest = folder / "post.yaml"
        if not manifest.exists():
            errors.append(LoadError(folder.name, folder, "post.yaml is missing"))
            continue
        try:
            data = yamlio.load(manifest)
            if not isinstance(data, dict):
                raise ValueError("it must contain fields such as title:, publish_at: and video:")
        except Exception as exc:  # broken YAML must not stop other packages
            errors.append(LoadError(folder.name, folder, f"post.yaml could not be read: {exc}"))
            continue
        packages.append(Package(folder.name, folder, data, tz))
    return packages, errors
