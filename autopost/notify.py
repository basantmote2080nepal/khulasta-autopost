"""Notifications through GitHub issues (GitHub's app sends them to your phone)."""

from __future__ import annotations

from .manifest import PLATFORM_LABELS

_PROBLEM_TEXT = {
    "failed": "Posting failed and will not be retried automatically.",
    "needs_check": (
        "I can't tell whether this was posted. Check the platform first so nothing goes out twice."
    ),
    "invalid": "post.yaml has a problem, so this was not posted. Fix it and push; it will be tried again.",
    "blocked": "A secret is missing, so this was not posted. Add it under Settings → Secrets → Actions.",
}


class Notifier:
    def __init__(self, github, settings, log=print):
        self.github = github
        self.settings = settings
        self.log = log

    @property
    def active(self) -> bool:
        return self.github is not None and bool(self.settings.notify.get("issues", True))

    def issue(self, title: str, body: str) -> dict | None:
        """Comment on the open issue with this title, or open a new one."""
        if not self.active:
            self.log(f"[notice] {title}\n{body}\n")
            return None
        try:
            existing = self.github.open_issue_by_title(title)
            if existing:
                self.github.comment(existing["number"], body)
                return existing
            return self.github.create_issue(title, body)
        except Exception as exc:  # a notification problem must never stop posting
            self.log(f"Could not write the GitHub issue '{title}': {exc}")
            return None

    def problem(self, package, platform: str, state: str, message: str) -> None:
        label = PLATFORM_LABELS.get(platform, platform)
        body = (
            f"**{package.title}** → {label}\n\n{_PROBLEM_TEXT.get(state, state)}\n\n"
            f"```text\n{message}\n```\n\n"
            f"- To try again: delete the `{platform}:` block in `queue/{package.id}/status.yaml`, "
            f"or ask Claude to retry it.\n"
            f"- If it did post: set `state: done` there and add `url:`."
        )
        self.issue(f"⚠️ Autopost: {package.id} → {label}", body)

    def waiting(self, package, missing: list[str]) -> None:
        body = (
            f"**{package.title}** is due, but these files aren't uploaded yet:\n\n"
            + "\n".join(f"- `{name}`" for name in missing)
            + f"\n\nPut them in `queue/{package.id}/` (small files) or attach them to the GitHub release "
            f"`media-{package.id}` (videos). It will post automatically on the next run after that."
        )
        self.issue(f"⏳ Autopost: {package.id} is waiting for files", body)

    def tiktok_task(self, ctx) -> dict | None:
        package = ctx.package
        caption = ctx.text("caption")
        lines = [
            f"**Ready to post on TikTok:** {package.title}",
            "",
            f"1. Download the video: [{package.video}]({ctx.media.link(package.video)})",
        ]
        if package.cover:
            lines.append(f"2. Download the cover: [{package.cover}]({ctx.media.link(package.cover)})")
        lines += [
            "3. In TikTok: **+** → Upload → choose the video. Edit cover → upload the cover image.",
            "4. Paste this caption:",
            "",
            "```text",
            caption,
            "```",
            "",
        ]
        if package.ai_generated:
            lines.append("5. More options → turn on **AI-generated content**.")
        lines.append("6. Post, then paste the TikTok link here and close this issue.")
        return self.issue(f"📱 TikTok: {package.title} ({package.id})", "\n".join(lines))

    def package_done(self, package, status) -> None:
        lines = [f"**{package.title}** (`{package.id}`)", ""]
        for platform in package.platforms():
            entry = status.get(platform)
            label = PLATFORM_LABELS.get(platform, platform)
            state = entry.get("state", "not posted")
            if state == "done":
                lines.append(f"- ✅ {label}: {entry.get('url') or entry.get('id')}")
            elif state == "manual":
                lines.append(f"- 📱 {label}: posting task {entry.get('url') or ''}".rstrip())
            elif state:
                lines.append(f"- ⚠️ {label}: {state}")
        title = self.settings.notify.get("log_issue") or "Autopost log"
        self.issue(title, "\n".join(lines))
