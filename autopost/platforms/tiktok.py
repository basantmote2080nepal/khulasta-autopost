"""TikTok: a ready-to-post task (GitHub issue) instead of an API post.

TikTok's audit rules exclude personal tools that post to your own
accounts, and unaudited apps can only post privately, so the video,
cover and caption are sent to your phone as a task.
"""

from __future__ import annotations

from .base import Adapter, Result


class TikTokManual(Adapter):
    name = "tiktok"

    def validate(self, ctx):
        errors, warnings = [], []
        mode = str(self.conf.get("mode", "manual"))
        if mode != "manual":
            errors.append(f"tiktok: mode '{mode}' isn't supported yet; use mode: manual")
        caption = ctx.text("caption", required=False)
        if not caption:
            errors.append("tiktok: add tiktok.caption (or a top-level caption)")
        elif len(caption) > 4000:
            errors.append(f"tiktok: caption is {len(caption)} characters; the limit is 4,000")
        return errors, warnings

    def check(self) -> str:
        return "manual mode: posting tasks arrive as GitHub issues"

    def publish(self, ctx) -> Result:
        issue = ctx.notifier.tiktok_task(ctx)
        if issue:
            return Result(id=f"issue-{issue['number']}", url=issue.get("html_url"), manual=True)
        return Result(id=None, url=None, manual=True, warnings=["no GitHub token: the task is only in the run log"])
