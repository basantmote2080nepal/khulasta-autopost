"""YouTube Data API v3: resumable upload, thumbnail, subtitles, playlist.

Since 2 November 2026, uploads from unaudited API projects are no longer
forced to private, so a personal Google Cloud project is enough.
"""

from __future__ import annotations

import json
import time

import requests

from .base import Adapter, PublishError, Result, short

TOKEN_URL = "https://oauth2.googleapis.com/token"
UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
THUMBNAIL_URL = "https://www.googleapis.com/upload/youtube/v3/thumbnails/set"
CAPTIONS_URL = "https://www.googleapis.com/upload/youtube/v3/captions"
PLAYLIST_ITEMS_URL = "https://www.googleapis.com/youtube/v3/playlistItems"
CHANNELS_URL = "https://www.googleapis.com/youtube/v3/channels"
CHUNK = 16 * 1024 * 1024  # must be a multiple of 256 KiB


def _error(response, what: str) -> PublishError:
    try:
        error = (response.json() or {}).get("error") or {}
        reasons = [e.get("reason") for e in error.get("errors", []) if isinstance(e, dict)]
        message = error.get("message") or response.text
    except ValueError:
        reasons, message = [], response.text
    retryable = response.status_code >= 500 or response.status_code == 429 or any(
        r in ("quotaExceeded", "rateLimitExceeded", "userRateLimitExceeded", "backendError") for r in reasons
    )
    hint = ""
    if "uploadLimitExceeded" in reasons:
        hint = " (the channel hit YouTube's daily upload limit)"
    if response.status_code in (401, 403) and "invalid_grant" in response.text:
        hint = " (sign-in expired: make a new YT_REFRESH_TOKEN, see SETUP.md)"
    return PublishError(
        f"{what} failed (HTTP {response.status_code} {','.join(filter(None, reasons))}){hint}: {short(message)}",
        retryable=retryable,
    )


class YouTube(Adapter):
    name = "youtube"
    required_env = ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._access_token = None
        self._expires = 0.0

    # Auth ---------------------------------------------------------------------
    def _token(self) -> str:
        if self._access_token and time.time() < self._expires - 60:
            return self._access_token
        try:
            response = self.http.post(
                TOKEN_URL,
                data={
                    "client_id": self.env["YT_CLIENT_ID"],
                    "client_secret": self.env["YT_CLIENT_SECRET"],
                    "refresh_token": self.env["YT_REFRESH_TOKEN"],
                    "grant_type": "refresh_token",
                },
                timeout=30,
            )
        except requests.RequestException as exc:
            raise PublishError(f"YouTube sign-in: network error ({exc})", retryable=True) from exc
        if response.status_code != 200:
            raise PublishError(
                "YouTube sign-in failed. If it says invalid_grant, the refresh token expired or was revoked: "
                f"make a new one (SETUP.md, step 1). Details: {short(response.text)}",
                retryable=response.status_code >= 500,
            )
        data = response.json()
        self._access_token = data["access_token"]
        self._expires = time.time() + float(data.get("expires_in", 3600))
        return self._access_token

    def _auth(self) -> dict:
        return {"Authorization": f"Bearer {self._token()}"}

    # Checks -------------------------------------------------------------------
    def validate(self, ctx):
        errors, warnings = [], []
        title = ctx.text("title", required=False)
        description = ctx.text("description", "caption", required=False)
        if not title:
            errors.append("youtube: add youtube.title")
        elif len(title) > 100:
            errors.append(f"youtube: title is {len(title)} characters; the limit is 100")
        if len(description.encode("utf-8")) > 5000:
            errors.append("youtube: description is over YouTube's 5,000-byte limit")
        for field, value in (("title", title), ("description", description)):
            if "<" in value or ">" in value:
                errors.append(f"youtube: remove < and > from the {field}; YouTube rejects them")
        tags = [str(t) for t in (ctx.options.get("tags") or [])]
        tag_length = sum(len(t) + (2 if " " in t else 0) for t in tags) + max(0, len(tags) - 1)
        if tag_length > 500:
            errors.append(f"youtube: tags add up to {tag_length} characters; the limit is 500")
        for sub in ctx.package.subtitles:
            if not sub.get("file") or not sub.get("language"):
                errors.append("youtube: each subtitles entry needs file: and language:")
        return errors, warnings

    def check(self) -> str:
        response = self.http.get(CHANNELS_URL, params={"part": "snippet", "mine": "true"}, headers=self._auth(), timeout=30)
        if response.status_code != 200:
            raise _error(response, "YouTube channel lookup")
        items = response.json().get("items") or []
        if not items:
            return "signed in, but this Google account has no YouTube channel"
        return f"{items[0]['snippet']['title']} (channel {items[0]['id']})"

    # Posting ------------------------------------------------------------------
    def publish(self, ctx) -> Result:
        conf = self.conf
        opts = ctx.options
        path = ctx.video_path()
        info = ctx.video_info()
        size = path.stat().st_size
        language = opts.get("language") or conf.get("language") or "ne"
        body = {
            "snippet": {
                "title": ctx.text("title"),
                "description": ctx.text("description", "caption", required=False),
                "tags": [str(t) for t in (opts.get("tags") or [])],
                "categoryId": str(opts.get("category_id") or conf.get("category_id") or "27"),
                "defaultLanguage": language,
                "defaultAudioLanguage": language,
            },
            "status": {
                "privacyStatus": opts.get("privacy") or conf.get("privacy") or "public",
                "selfDeclaredMadeForKids": bool(opts.get("made_for_kids", conf.get("made_for_kids", False))),
                "containsSyntheticMedia": bool(ctx.package.ai_generated),
                "embeddable": True,
                "license": "youtube",
            },
        }
        notify = opts.get("notify_subscribers", conf.get("notify_subscribers", True))
        try:
            response = self.http.post(
                UPLOAD_URL,
                params={"uploadType": "resumable", "part": "snippet,status", "notifySubscribers": str(bool(notify)).lower()},
                headers={
                    **self._auth(),
                    "Content-Type": "application/json; charset=UTF-8",
                    "X-Upload-Content-Length": str(size),
                    "X-Upload-Content-Type": "video/mp4",
                },
                data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                timeout=60,
            )
        except requests.RequestException as exc:
            raise PublishError(f"YouTube upload start: network error ({exc})", retryable=True) from exc
        if response.status_code != 200 or "Location" not in response.headers:
            raise _error(response, "YouTube upload start")
        video = self._send(response.headers["Location"], path, size)
        video_id = video["id"]

        warnings: list[str] = []
        if ctx.package.cover and opts.get("thumbnail", not info.vertical):
            self._extra(warnings, "thumbnail", self._thumbnail, video_id, ctx.cover_path())
        for sub in ctx.package.subtitles:
            self._extra(warnings, f"subtitles {sub.get('file')}", self._captions, video_id, ctx, sub)
        if opts.get("playlist_id"):
            self._extra(warnings, "playlist", self._playlist, video_id, str(opts["playlist_id"]))

        is_short = info.vertical and info.duration <= 180
        url = f"https://youtube.com/shorts/{video_id}" if is_short else f"https://youtu.be/{video_id}"
        return Result(id=video_id, url=url, warnings=warnings)

    def _send(self, session_url: str, path, size: int) -> dict:
        """Upload in chunks; if a connection drops, ask YouTube how much arrived and resume."""
        offset = 0
        recoveries = 0
        with open(path, "rb") as handle:
            while True:
                handle.seek(offset)
                chunk = handle.read(CHUNK)
                end = offset + len(chunk) - 1
                try:
                    response = self.http.put(
                        session_url,
                        headers={
                            **self._auth(),
                            "Content-Length": str(len(chunk)),
                            "Content-Range": f"bytes {offset}-{end}/{size}",
                        },
                        data=chunk,
                        timeout=600,
                    )
                except requests.RequestException as exc:
                    response = None
                    error = exc
                if response is not None and response.status_code in (200, 201):
                    return response.json()
                if response is not None and response.status_code == 308:
                    offset = self._next_offset(response)
                    continue
                if response is not None and response.status_code < 500:
                    raise _error(response, "YouTube upload")
                # Network error or 5xx: find out what YouTube received, then resume.
                recoveries += 1
                if recoveries > 5:
                    final = end + 1 >= size
                    raise PublishError(
                        "YouTube upload kept failing"
                        + (" on the last part, so it may or may not have posted" if final else ""),
                        retryable=not final,
                        uncertain=final,
                    )
                self.sleep(min(60, 2 ** recoveries))
                state = self._query(session_url, size)
                if state is None:
                    continue  # couldn't ask; resend the same part (YouTube ignores bytes it already has)
                if isinstance(state, dict):
                    return state  # it finished after all
                offset = state

    def _query(self, session_url: str, size: int):
        """Ask YouTube how much arrived: the finished video, the next byte offset, or None if unreachable."""
        try:
            response = self.http.put(
                session_url,
                headers={**self._auth(), "Content-Length": "0", "Content-Range": f"bytes */{size}"},
                timeout=60,
            )
        except requests.RequestException:
            return None
        if response.status_code in (200, 201):
            return response.json()
        if response.status_code == 308:
            return self._next_offset(response)
        if response.status_code == 404:
            raise PublishError("YouTube upload session expired before finishing; it will start again", retryable=True)
        raise _error(response, "YouTube upload status")

    @staticmethod
    def _next_offset(response) -> int:
        received = response.headers.get("Range")  # e.g. "bytes=0-16777215"
        return int(received.split("-")[-1]) + 1 if received else 0

    @staticmethod
    def _extra(warnings: list, what: str, func, *args) -> None:
        try:
            func(*args)
        except PublishError as exc:
            warnings.append(f"{what}: {exc}")
        except Exception as exc:  # extras must never undo a successful post
            warnings.append(f"{what}: {exc!r}")

    def _thumbnail(self, video_id: str, cover_path) -> None:
        mime = "image/png" if cover_path.suffix.lower() == ".png" else "image/jpeg"
        response = self.http.post(
            THUMBNAIL_URL,
            params={"videoId": video_id, "uploadType": "media"},
            headers={**self._auth(), "Content-Type": mime},
            data=cover_path.read_bytes(),
            timeout=120,
        )
        if response.status_code != 200:
            raise _error(response, "YouTube thumbnail")

    def _captions(self, video_id: str, ctx, sub: dict) -> None:
        path = ctx.media.path(str(sub["file"]))
        meta = {
            "snippet": {
                "videoId": video_id,
                "language": str(sub["language"]),
                "name": str(sub.get("name") or ""),
                "isDraft": False,
            }
        }
        boundary = "autopost-caption-boundary"
        body = (
            f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n".encode()
            + json.dumps(meta, ensure_ascii=False).encode("utf-8")
            + f"\r\n--{boundary}\r\nContent-Type: application/octet-stream\r\n\r\n".encode()
            + path.read_bytes()
            + f"\r\n--{boundary}--\r\n".encode()
        )
        response = self.http.post(
            CAPTIONS_URL,
            params={"uploadType": "multipart", "part": "snippet"},
            headers={**self._auth(), "Content-Type": f"multipart/related; boundary={boundary}"},
            data=body,
            timeout=120,
        )
        if response.status_code != 200:
            raise _error(response, "YouTube subtitles")

    def _playlist(self, video_id: str, playlist_id: str) -> None:
        response = self.http.post(
            PLAYLIST_ITEMS_URL,
            params={"part": "snippet"},
            headers=self._auth(),
            json={"snippet": {"playlistId": playlist_id, "resourceId": {"kind": "youtube#video", "videoId": video_id}}},
            timeout=60,
        )
        if response.status_code != 200:
            raise _error(response, "YouTube playlist")
