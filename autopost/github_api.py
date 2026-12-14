"""Minimal GitHub REST client: release assets (video storage) and issues (notifications)."""

from __future__ import annotations

import os
import re
from pathlib import Path
from urllib.parse import quote


class GitHubError(Exception):
    pass


def asset_name(name: str) -> str:
    """The name GitHub gives an uploaded release asset (spaces and odd characters become dots)."""
    cleaned = re.sub(r"[^A-Za-z0-9._+-]", ".", name)
    cleaned = re.sub(r"\.{2,}", ".", cleaned).strip(".")
    return cleaned


class GitHub:
    API = "https://api.github.com"

    def __init__(self, token: str, repo: str, http):
        self.token = token
        self.repo = repo
        self.http = http

    @classmethod
    def from_env(cls, http, env=None):
        env = os.environ if env is None else env
        token = env.get("GITHUB_TOKEN") or env.get("GH_TOKEN")
        repo = env.get("GITHUB_REPOSITORY")
        return cls(token, repo, http) if token and repo else None

    def _headers(self, accept: str = "application/vnd.github+json") -> dict:
        return {
            "Authorization": f"Bearer {self.token}",
            "Accept": accept,
            "X-GitHub-Api-Version": "2022-11-28",
        }

    def _call(self, method: str, path: str, **kwargs):
        return self.http.request(method, f"{self.API}{path}", headers=self._headers(), timeout=60, **kwargs)

    @staticmethod
    def _fail(response, what: str):
        raise GitHubError(f"GitHub {what} failed ({response.status_code}): {response.text[:300]}")

    # Releases ---------------------------------------------------------------
    def release_by_tag(self, tag: str) -> dict | None:
        response = self._call("GET", f"/repos/{self.repo}/releases/tags/{quote(tag, safe='')}")
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            self._fail(response, f"release lookup for {tag}")
        return response.json()

    def download_asset(self, asset: dict, dest: Path) -> None:
        part = dest.with_name(dest.name + ".part")
        with self.http.get(
            asset["url"], headers=self._headers("application/octet-stream"), stream=True, timeout=900
        ) as response:
            if response.status_code != 200:
                self._fail(response, f"download of {asset.get('name')}")
            with open(part, "wb") as handle:
                for chunk in response.iter_content(1 << 20):
                    handle.write(chunk)
        part.replace(dest)

    # Issues -----------------------------------------------------------------
    def open_issue_by_title(self, title: str) -> dict | None:
        for page in range(1, 6):
            response = self._call(
                "GET", f"/repos/{self.repo}/issues", params={"state": "open", "per_page": 100, "page": page}
            )
            if response.status_code != 200:
                self._fail(response, "issue list")
            items = response.json()
            for item in items:
                if item.get("title") == title and "pull_request" not in item:
                    return item
            if len(items) < 100:
                break
        return None

    def create_issue(self, title: str, body: str) -> dict:
        response = self._call("POST", f"/repos/{self.repo}/issues", json={"title": title, "body": body})
        if response.status_code not in (200, 201):
            self._fail(response, "issue creation")
        return response.json()

    def comment(self, number: int, body: str) -> dict:
        response = self._call("POST", f"/repos/{self.repo}/issues/{number}/comments", json={"body": body})
        if response.status_code not in (200, 201):
            self._fail(response, "issue comment")
        return response.json()

    def web_url(self, path: str = "") -> str:
        return f"https://github.com/{self.repo}{path}"
