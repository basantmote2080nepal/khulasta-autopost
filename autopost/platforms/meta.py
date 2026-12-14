"""Graph API helper shared by Facebook and Instagram."""

from __future__ import annotations

import requests

from .base import PublishError, short

# Error codes Meta marks as temporary (rate limits, service hiccups).
_TRANSIENT_CODES = {1, 2, 4, 17, 32, 341, 613, 80001, 80004}


def meta_error(response, what: str) -> PublishError:
    try:
        error = (response.json() or {}).get("error") or {}
    except ValueError:
        error = {}
    message = error.get("error_user_msg") or error.get("message") or response.text
    code = error.get("code")
    transient = (
        bool(error.get("is_transient"))
        or code in _TRANSIENT_CODES
        or response.status_code == 429
        or response.status_code >= 500
    )
    return PublishError(
        f"{what} failed (HTTP {response.status_code}, code {code}): {short(message)}", retryable=transient
    )


class Graph:
    def __init__(self, http, version: str, token: str):
        self.http = http
        self.version = version
        self.token = token

    @property
    def base(self) -> str:
        return f"https://graph.facebook.com/{self.version}"

    @property
    def video_base(self) -> str:
        return f"https://graph-video.facebook.com/{self.version}"

    def rupload_video(self, video_id: str) -> str:
        return f"https://rupload.facebook.com/video-upload/{self.version}/{video_id}"

    def rupload_ig(self, container_id: str) -> str:
        return f"https://rupload.facebook.com/ig-api-upload/{self.version}/{container_id}"

    def call(self, method: str, path: str, what: str, *, params=None, data=None, json=None,
             files=None, timeout: int = 120, network_errors_raise: bool = False) -> dict:
        """Call the Graph API. Network errors become retryable PublishErrors unless
        network_errors_raise is set (then requests' exception is re-raised for the caller)."""
        url = path if path.startswith("http") else f"{self.base}{path}"
        params = dict(params or {})
        if json is None:
            params.setdefault("access_token", self.token)
        try:
            response = self.http.request(
                method, url, params=params, data=data, json=json, files=files, timeout=timeout
            )
        except requests.RequestException as exc:
            if network_errors_raise:
                raise
            raise PublishError(f"{what}: network error ({exc})", retryable=True) from exc
        if response.status_code == 200:
            return response.json() if response.content else {}
        raise meta_error(response, what)

    def upload(self, url: str, path, what: str, offset: int = 0) -> dict:
        """Send a file to rupload.facebook.com (Reels and Instagram resumable uploads)."""
        size = path.stat().st_size
        headers = {
            "Authorization": f"OAuth {self.token}",
            "offset": str(offset),
            "file_size": str(size),
            "Content-Type": "application/octet-stream",
        }
        with open(path, "rb") as handle:
            handle.seek(offset)
            response = self.http.post(url, headers=headers, data=handle, timeout=1800)
        if response.status_code == 200:
            return response.json() if response.content else {}
        raise meta_error(response, what)

    def permalink(self, object_id: str, field: str = "permalink_url") -> str | None:
        try:
            data = self.call("GET", f"/{object_id}", "permalink lookup", params={"fields": field})
        except PublishError:
            return None
        link = data.get(field)
        if link and link.startswith("/"):
            link = "https://www.facebook.com" + link
        return link
