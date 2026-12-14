"""Find a package's files: in queue/<package>/ or as assets of the GitHub release media-<package>."""

from __future__ import annotations

import tempfile
from pathlib import Path
from urllib.parse import quote

from .github_api import asset_name
from .mp4info import MediaInfo, probe


class Media:
    def __init__(self, package, github=None, cache_dir: Path | None = None, extra_dirs=()):
        self.package = package
        self.github = github
        self.extra_dirs = [Path(d) for d in extra_dirs]
        self.cache_dir = cache_dir or Path(tempfile.gettempdir()) / "autopost-media"
        self._assets: dict | None = None
        self._info: dict[str, MediaInfo] = {}

    @property
    def tag(self) -> str:
        return f"media-{self.package.id}"

    def _local(self, name: str) -> Path | None:
        folder = self.package.dir.resolve()
        path = (self.package.dir / name).resolve()
        try:
            path.relative_to(folder)
        except ValueError as exc:
            raise ValueError(f"{name!r} must be a file inside queue/{self.package.id}/") from exc
        if path.is_file():
            return path
        for extra in self.extra_dirs:  # files not uploaded yet (local checks before pushing)
            candidate = extra / Path(name).name
            if candidate.is_file():
                return candidate
        return None

    def _release_assets(self) -> dict:
        if self._assets is None:
            self._assets = {}
            if self.github is not None:
                release = self.github.release_by_tag(self.tag)
                for asset in (release or {}).get("assets", []):
                    self._assets[asset["name"]] = asset
        return self._assets

    def _asset(self, name: str) -> dict | None:
        assets = self._release_assets()
        return assets.get(name) or assets.get(asset_name(name))

    def exists(self, name: str) -> bool:
        return self._local(name) is not None or self._asset(name) is not None

    def path(self, name: str) -> Path:
        local = self._local(name)
        if local:
            return local
        asset = self._asset(name)
        if asset is None:
            raise FileNotFoundError(
                f"{name} is not in queue/{self.package.id}/ or in the GitHub release '{self.tag}'"
            )
        dest = self.cache_dir / self.package.id / asset["name"]
        if not (dest.is_file() and dest.stat().st_size == asset.get("size")):
            dest.parent.mkdir(parents=True, exist_ok=True)
            self.github.download_asset(asset, dest)
        return dest

    def info(self, name: str) -> MediaInfo:
        if name not in self._info:
            self._info[name] = probe(self.path(name))
        return self._info[name]

    def link(self, name: str) -> str:
        """A link a person can open (needs GitHub sign-in for a private repo)."""
        if self._local(name) and self.github is not None:
            return self.github.web_url(f"/raw/HEAD/queue/{quote(self.package.id)}/{quote(name)}")
        asset = self._asset(name)
        if asset is not None:
            return asset.get("browser_download_url") or name
        return name
