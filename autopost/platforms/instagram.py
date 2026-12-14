"""Instagram Reels through the Graph API (needs a professional account linked to the Facebook Page).

Covers: Instagram only accepts a cover image by public URL. The image is
uploaded to the Facebook Page as an unpublished photo (never shown on the
Page), its CDN address is passed to Instagram, and the photo is deleted
afterwards. If Instagram refuses it, the Reel is posted with a frame from
the video instead, and a warning is recorded.
"""

from __future__ import annotations

import requests

from ..textcheck import hashtags, mentions
from .base import MediaUnavailable, Adapter, PublishError, Result
from .meta import Graph


class _CoverRejected(Exception):
    pass


class Instagram(Adapter):
    name = "instagram"
    required_env = ("META_PAGE_TOKEN",)
    poll_every = 10
    poll_times = 90  # up to 15 minutes of processing

    def missing_env(self) -> list[str]:
        missing = super().missing_env()
        if not self.env.get("IG_USER_ID") and not self.env.get("META_PAGE_ID"):
            missing.append("IG_USER_ID (or META_PAGE_ID)")
        return missing

    def _graph(self) -> Graph:
        token = self.env.get("IG_ACCESS_TOKEN") or self.env["META_PAGE_TOKEN"]
        return Graph(self.http, self.settings.meta_api_version, token)

    def _page_graph(self) -> Graph:
        return Graph(self.http, self.settings.meta_api_version, self.env["META_PAGE_TOKEN"])

    def _ig_id(self, graph: Graph) -> str:
        if self.env.get("IG_USER_ID"):
            return self.env["IG_USER_ID"]
        data = graph.call(
            "GET", f"/{self.env['META_PAGE_ID']}", "Instagram account lookup",
            params={"fields": "instagram_business_account"},
        )
        ig_id = (data.get("instagram_business_account") or {}).get("id")
        if not ig_id:
            raise PublishError(
                "The Facebook Page has no linked Instagram professional account (see SETUP.md, step 3)."
            )
        return str(ig_id)

    def validate(self, ctx):
        errors, warnings = [], []
        caption = ctx.text("caption", required=False)
        if not caption:
            errors.append("instagram: add instagram.caption (or a top-level caption)")
        if len(caption) > 2200:
            errors.append(f"instagram: caption is {len(caption)} characters; the limit is 2,200")
        if len(hashtags(caption)) > 30:
            errors.append("instagram: more than 30 hashtags")
        if len(mentions(caption)) > 20:
            errors.append("instagram: more than 20 @mentions")
        try:
            info = ctx.video_info()
            if not 3 <= info.duration <= 900:
                errors.append(f"instagram: Reels must be 3 s to 15 min; this video is {info.duration:.0f} s")
            elif not info.vertical:
                warnings.append("instagram: the video isn't vertical; it will post as a Reel with bars")
        except MediaUnavailable:
            pass
        except FileNotFoundError as exc:
            errors.append(f"instagram: {exc}")
        return errors, warnings

    def check(self) -> str:
        graph = self._graph()
        ig_id = self._ig_id(graph)
        data = graph.call("GET", f"/{ig_id}", "Instagram profile lookup", params={"fields": "username"})
        return f"@{data.get('username')} (id {ig_id})"

    def publish(self, ctx) -> Result:
        graph = self._graph()
        ig_id = self._ig_id(graph)
        caption = ctx.text("caption")
        warnings: list[str] = []
        cover_url = photo_id = None
        if ctx.package.cover and ctx.options.get("cover", True) is not False and self.env.get("META_PAGE_ID"):
            try:
                cover_url, photo_id = self._host_cover(ctx)
            except (PublishError, requests.RequestException, KeyError, IndexError) as exc:
                warnings.append(f"cover not used: {exc}")
        try:
            try:
                media_id = self._attempt(graph, ig_id, ctx, caption, cover_url)
            except _CoverRejected as exc:
                warnings.append(f"Instagram refused the cover image, so a video frame was used ({exc})")
                media_id = self._attempt(graph, ig_id, ctx, caption, None)
        finally:
            if photo_id:
                try:
                    self._page_graph().call("DELETE", f"/{photo_id}", "cover clean-up")
                except PublishError:
                    warnings.append("the temporary cover photo could not be deleted from the Page")
        url = graph.permalink(media_id, field="permalink") or f"https://www.instagram.com/reel/{media_id}/"
        return Result(id=media_id, url=url, warnings=warnings)

    def _host_cover(self, ctx) -> tuple[str, str]:
        page_graph = self._page_graph()
        path = ctx.cover_path()
        with open(path, "rb") as handle:
            photo = page_graph.call(
                "POST", f"/{self.env['META_PAGE_ID']}/photos", "cover upload",
                data={"published": "false", "access_token": page_graph.token},
                files={"source": (path.name, handle, "image/jpeg")},
            )
        photo_id = str(photo["id"])
        data = page_graph.call("GET", f"/{photo_id}", "cover address", params={"fields": "images"})
        images = sorted(data.get("images") or [], key=lambda i: i.get("width", 0), reverse=True)
        return images[0]["source"], photo_id

    def _attempt(self, graph: Graph, ig_id: str, ctx, caption: str, cover_url: str | None) -> str:
        share = ctx.options.get("share_to_feed", self.conf.get("share_to_feed", True))
        data = {
            "media_type": "REELS",
            "upload_type": "resumable",
            "caption": caption,
            "share_to_feed": "true" if share else "false",
        }
        if cover_url:
            data["cover_url"] = cover_url
        elif ctx.options.get("cover_frame_ms") is not None:
            data["thumb_offset"] = str(int(ctx.options["cover_frame_ms"]))
        try:
            container = graph.call("POST", f"/{ig_id}/media", "Instagram container", data=data)
        except PublishError as exc:
            if cover_url and "cover" in str(exc).lower():
                raise _CoverRejected(str(exc)) from exc
            raise
        container_id = str(container["id"])

        path = ctx.video_path()
        for attempt in range(3):
            try:
                graph.upload(graph.rupload_ig(container_id), path, "Instagram video upload")
                break
            except requests.RequestException as exc:
                if attempt == 2:
                    raise PublishError(f"Instagram video upload kept failing ({exc})", retryable=True) from exc
                self.sleep(5 * (attempt + 1))

        self._wait(graph, container_id, cover_url)

        try:
            published = graph.call(
                "POST", f"/{ig_id}/media_publish", "Instagram publish",
                data={"creation_id": container_id}, network_errors_raise=True,
            )
            return str(published["id"])
        except requests.RequestException as exc:
            found = self._find_published(graph, ig_id, container_id, caption)
            if found:
                return found
            raise PublishError(
                f"Instagram publish got no answer ({exc}); check Instagram before retrying.", uncertain=True
            ) from exc
        except PublishError:
            found = self._find_published(graph, ig_id, container_id, caption)
            if found:
                return found
            raise

    def _wait(self, graph: Graph, container_id: str, cover_url: str | None) -> None:
        for _ in range(self.poll_times):
            data = graph.call(
                "GET", f"/{container_id}", "Instagram processing status", params={"fields": "status_code,status"}
            )
            code = data.get("status_code")
            if code in ("FINISHED", "PUBLISHED"):
                return
            if code in ("ERROR", "EXPIRED"):
                detail = data.get("status") or code
                if cover_url and "cover" in str(detail).lower():
                    raise _CoverRejected(str(detail))
                raise PublishError(f"Instagram could not process the video: {detail}", retryable=True)
            self.sleep(self.poll_every)
        raise PublishError("Instagram was still processing after 15 minutes; it will try again", retryable=True)

    def _find_published(self, graph: Graph, ig_id: str, container_id: str, caption: str) -> str | None:
        try:
            status = graph.call("GET", f"/{container_id}", "Instagram status", params={"fields": "status_code"})
            if status.get("status_code") != "PUBLISHED":
                return None
            recent = graph.call(
                "GET", f"/{ig_id}/media", "Instagram recent posts",
                params={"fields": "id,caption", "limit": 5},
            )
        except PublishError:
            return None
        for item in recent.get("data") or []:
            if (item.get("caption") or "").strip()[:120] == caption.strip()[:120]:
                return str(item["id"])
        return None
