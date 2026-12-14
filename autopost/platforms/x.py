"""X (Twitter) API v2 with OAuth 1.0a user keys.

X charges per post (pay-per-use since February 2026): about $0.015 for a
post and $0.20 for a post containing a link. It is switched off in
settings.yaml until credits are added in the X developer console.
"""

from __future__ import annotations

import requests

from ..textcheck import has_link, x_length
from .base import MediaUnavailable, Adapter, PublishError, Result, short

API = "https://api.x.com/2"
CHUNK = 4 * 1024 * 1024


def _error(response, what: str) -> PublishError:
    text = response.text or ""
    if response.status_code == 402 or "credit" in text.lower():
        return PublishError(
            f"{what}: X refused because the API credits are empty. Add credits in the X developer "
            "console, or switch X off in settings.yaml.",
            retryable=False,
        )
    retryable = response.status_code == 429 or response.status_code >= 500
    return PublishError(f"{what} failed (HTTP {response.status_code}): {short(text)}", retryable=retryable)


class X(Adapter):
    name = "x"
    required_env = ("X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_SECRET")

    def _auth(self):
        from requests_oauthlib import OAuth1

        return OAuth1(
            self.env["X_API_KEY"], self.env["X_API_SECRET"], self.env["X_ACCESS_TOKEN"], self.env["X_ACCESS_SECRET"]
        )

    def validate(self, ctx):
        errors, warnings = [], []
        text = ctx.text("text", "caption", required=False)
        if not text:
            errors.append("x: add x.text")
        else:
            length = x_length(text)
            if length > 280:
                errors.append(f"x: text counts {length} of 280 (Nepali letters count 1, links 23, emoji 2)")
            if has_link(text):
                warnings.append("x: a post with a link costs $0.20 instead of $0.015")
        if ctx.options.get("media", True):
            try:
                if ctx.video_info().duration > 20 * 60:
                    errors.append("x: videos over 20 minutes need X Premium")
            except MediaUnavailable:
                pass
            except FileNotFoundError as exc:
                errors.append(f"x: {exc}")
        return errors, warnings

    def check(self) -> str:
        response = self.http.get(f"{API}/users/me", auth=self._auth(), timeout=30)
        if response.status_code != 200:
            raise _error(response, "X account lookup")
        return "@" + response.json()["data"]["username"]

    def publish(self, ctx) -> Result:
        auth = self._auth()
        body = {"text": ctx.text("text", "caption")}
        if ctx.options.get("media", True):
            body["media"] = {"media_ids": [self._upload(ctx, auth)]}
        try:
            response = self.http.post(f"{API}/tweets", json=body, auth=auth, timeout=60)
        except requests.RequestException as exc:
            raise PublishError(f"X post got no answer ({exc}); check X before retrying.", uncertain=True) from exc
        if response.status_code not in (200, 201):
            raise _error(response, "X post")
        post_id = response.json()["data"]["id"]
        return Result(id=post_id, url=f"https://x.com/i/status/{post_id}")

    def _upload(self, ctx, auth) -> str:
        path = ctx.video_path()
        try:
            response = self.http.post(
                f"{API}/media/upload/initialize",
                json={"media_type": "video/mp4", "total_bytes": path.stat().st_size, "media_category": "tweet_video"},
                auth=auth, timeout=60,
            )
            if response.status_code not in (200, 201, 202):
                raise _error(response, "X video upload start")
            media_id = str(response.json()["data"]["id"])
            with open(path, "rb") as handle:
                index = 0
                while chunk := handle.read(CHUNK):
                    response = self.http.post(
                        f"{API}/media/upload/{media_id}/append",
                        data={"segment_index": str(index)},
                        files={"media": ("chunk", chunk, "application/octet-stream")},
                        auth=auth, timeout=300,
                    )
                    if response.status_code not in (200, 201, 202, 204):
                        raise _error(response, "X video upload")
                    index += 1
            response = self.http.post(f"{API}/media/upload/{media_id}/finalize", auth=auth, timeout=60)
            if response.status_code not in (200, 201, 202):
                raise _error(response, "X video upload finish")
            info = (response.json().get("data") or {}).get("processing_info")
            for _ in range(120):
                if not info or info.get("state") not in ("pending", "in_progress"):
                    break
                self.sleep(max(1, int(info.get("check_after_secs") or 5)))
                response = self.http.get(
                    f"{API}/media/upload", params={"command": "STATUS", "media_id": media_id}, auth=auth, timeout=60
                )
                if response.status_code != 200:
                    raise _error(response, "X video processing status")
                info = (response.json().get("data") or {}).get("processing_info")
        except requests.RequestException as exc:
            # Nothing is public until the post itself is created, so this is safe to retry.
            raise PublishError(f"X video upload: network error ({exc})", retryable=True) from exc
        if info and info.get("state") == "failed":
            raise PublishError(f"X could not process the video: {info.get('error')}", retryable=False)
        return media_id
