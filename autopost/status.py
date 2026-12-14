"""Per-package results: queue/<package>/status.yaml (written by the workflow).

States per platform:
  in_progress  posting has started (written and pushed BEFORE the upload)
  done         posted; url and id recorded
  manual       a manual task was created (TikTok)
  failed       failed; retried later only if retryable and attempts remain
  needs_check  the outcome is unknown; never retried automatically
  invalid      the post.yaml has a problem; retried when post.yaml changes
  blocked      a secret is missing; retried once the secret exists
  waiting      the video or cover isn't uploaded yet; checked again every run
"""

from __future__ import annotations

from pathlib import Path

from . import yamlio

FINAL_STATES = {"done", "manual", "needs_check", "skipped"}
META_KEY = "_package"


class PackageStatus:
    def __init__(self, path: Path):
        self.path = path
        data = yamlio.load(path) if path.exists() else {}
        self.data: dict = data if isinstance(data, dict) else {}

    def get(self, platform: str) -> dict:
        entry = self.data.get(platform)
        return dict(entry) if isinstance(entry, dict) else {}

    def set(self, platform: str, **fields) -> None:
        self.data[platform] = {k: v for k, v in fields.items() if v is not None}

    def clear(self, platform: str) -> bool:
        return self.data.pop(platform, None) is not None

    def meta(self) -> dict:
        entry = self.data.get(META_KEY)
        return dict(entry) if isinstance(entry, dict) else {}

    def set_meta(self, **fields) -> None:
        entry = self.meta()
        entry.update(fields)
        self.data[META_KEY] = entry

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        yamlio.dump(self.data, self.path)
