"""Facebook Page: vertical videos of 3–90 s go out as Reels, everything else as Page videos."""

from __future__ import annotations

import requests

from .base import MediaUnavailable, Adapter, PublishError, Result
from .meta import Graph, meta_error


class Facebook(Adapter):
    name = "facebook"
    required_env = ("META_PAGE_ID", "META_PAGE_TOKEN")
    poll_every = 10
    poll_times = 60  # up to 10 minutes of processing

    def _graph(self) -> Graph:
        return Graph(self.http, self.settings.meta_api_version, self.env["META_PAGE_TOKEN"])

    @property
    def page(self) -> str:
        return self.env["META_PAGE_ID"]

    def _format(self, ctx) -> str:
        wanted = str(ctx.options.get("format") or self.conf.get("format") or "auto").lower()
        if wanted in ("reel", "video"):
            return wanted
        info = ctx.video_info()
        return "reel" if info.vertical and 3 <= info.duration <= 90 else "video"

    def validate(self, ctx):
        errors, warnings = [], []
        if not ctx.text("caption", "description", required=False):
            errors.append("facebook: add facebook.caption (or a top-level caption)")
        try:
            info = ctx.video_info()
            fmt = self._format(ctx)
            if fmt == "reel" and not 3 <= info.duration <= 90:
                errors.append(f"facebook: Reels must be 3–90 seconds; this video is {info.duration:.0f} s")
            if fmt == "video" and info.duration > 20 * 60:
                errors.append("facebook: videos longer than 20 minutes aren't supported by this tool yet")
        except MediaUnavailable:
            pass
        except FileNotFoundError as exc:
            errors.append(f"facebook: {exc}")
        return errors, warnings

    def check(self) -> str:
        data = self._graph().call("GET", f"/{self.page}", "Facebook Page lookup", params={"fields": "name,link"})
        return f"{data.get('name')} ({data.get('link') or self.page})"

    def publish(self, ctx) -> Result:
        return self._reel(ctx) if self._format(ctx) == "reel" else self._video(ctx)

    # Reels ----------------------------------------------------------------------
    def _reel(self, ctx) -> Result:
        graph = self._graph()
        path = ctx.video_path()
        start = graph.call(
            "POST", f"/{self.page}/video_reels", "Facebook Reel start",
            json={"upload_phase": "start", "access_token": graph.token},
        )
        video_id = str(start.get("video_id") or "")
        if not video_id:
            raise PublishError(f"Facebook Reel start returned no video_id: {start}", retryable=True)
        self._upload(graph, video_id, path)

        params = {
            "video_id": video_id,
            "upload_phase": "finish",
            "video_state": "PUBLISHED",
            "description": ctx.text("caption", "description"),
            "is_ai_generated": "true" if ctx.package.ai_generated else "false",
        }
        title = ctx.text("title", required=False)
        if title:
            params["title"] = title
        try:
            graph.call("POST", f"/{self.page}/video_reels", "Facebook Reel publish", params=params,
                       network_errors_raise=True)
        except requests.RequestException as exc:
            if not self._published(graph, video_id):
                raise PublishError(
                    f"Facebook Reel publish got no answer ({exc}); check the Page before retrying.", uncertain=True
                ) from exc
        except PublishError:
            if not self._published(graph, video_id):
                raise
        warnings = self._wait(graph, video_id)
        url = graph.permalink(video_id) or f"https://www.facebook.com/reel/{video_id}"
        return Result(id=video_id, url=url, warnings=warnings)

    def _upload(self, graph: Graph, video_id: str, path) -> None:
        url = graph.rupload_video(video_id)
        offset = 0
        for attempt in range(3):
            try:
                reply = graph.upload(url, path, "Facebook video upload", offset=offset)
            except requests.RequestException:
                offset = self._received(graph, video_id)
                self.sleep(5 * (attempt + 1))
                continue
            if reply.get("success", True):
                return
            raise PublishError(f"Facebook video upload was not accepted: {reply}", retryable=True)
        raise PublishError("Facebook video upload kept losing its connection", retryable=True)

    def _status(self, graph: Graph, video_id: str) -> dict:
        try:
            data = graph.call("GET", f"/{video_id}", "Facebook video status", params={"fields": "status"})
        except PublishError:
            return {}
        return data.get("status") or {}

    def _received(self, graph: Graph, video_id: str) -> int:
        phase = self._status(graph, video_id).get("uploading_phase") or {}
        try:
            return int(phase.get("bytes_transfered") or 0)
        except (TypeError, ValueError):
            return 0

    def _published(self, graph: Graph, video_id: str) -> bool:
        phase = self._status(graph, video_id).get("publishing_phase") or {}
        return phase.get("publish_status") == "published" or phase.get("status") == "complete"

    def _wait(self, graph: Graph, video_id: str) -> list[str]:
        for _ in range(self.poll_times):
            status = self._status(graph, video_id)
            video_status = status.get("video_status")
            publishing = (status.get("publishing_phase") or {}).get("status")
            if video_status == "error" or publishing == "error":
                raise PublishError(f"Facebook could not process the Reel: {status}", retryable=True)
            if video_status == "ready" or publishing == "complete":
                return []
            self.sleep(self.poll_every)
        return ["Facebook was still processing the Reel when the check stopped; it should appear shortly"]

    # Long / landscape videos -------------------------------------------------------
    def _video(self, ctx) -> Result:
        graph = self._graph()
        path = ctx.video_path()
        description = ctx.text("caption", "description")
        data = {"access_token": graph.token, "description": description, "published": "true"}
        title = ctx.text("title", required=False)
        if title:
            data["title"] = title
        try:
            with open(path, "rb") as handle:
                response = self.http.post(
                    f"{graph.video_base}/{self.page}/videos",
                    data=data,
                    files={"source": (path.name, handle, "video/mp4")},
                    timeout=1800,
                )
        except requests.RequestException as exc:
            found = self._find_recent(graph, description)
            if found:
                return found
            raise PublishError(
                f"Facebook video upload got no answer ({exc}); check the Page before retrying.", uncertain=True
            ) from exc
        if response.status_code != 200:
            error = meta_error(response, "Facebook video upload")
            if response.status_code >= 500:
                found = self._find_recent(graph, description)
                if found:
                    return found
            raise error
        video_id = str(response.json().get("id"))
        url = graph.permalink(video_id) or f"https://www.facebook.com/{self.page}/videos/{video_id}"
        return Result(id=video_id, url=url)

    def _find_recent(self, graph: Graph, description: str) -> Result | None:
        try:
            data = graph.call(
                "GET", f"/{self.page}/videos", "Facebook recent videos",
                params={"fields": "id,description,permalink_url", "limit": 5},
            )
        except PublishError:
            return None
        for item in data.get("data") or []:
            if (item.get("description") or "").strip()[:120] == description.strip()[:120]:
                link = item.get("permalink_url") or ""
                if link.startswith("/"):
                    link = "https://www.facebook.com" + link
                return Result(id=str(item["id"]), url=link or None)
        return None
