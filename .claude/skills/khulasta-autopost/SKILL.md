---
name: khulasta-autopost
description: Queue Khulasta videos for automatic posting to YouTube, Facebook, Instagram, X and TikTok through the khulasta-autopost GitHub repo, and report what was posted. Use when the user asks to post, schedule, queue or publish Khulasta content, or asks what was posted.
---

# Khulasta autopost

The repo `basantmote2080nepal/khulasta-autopost` posts by itself. GitHub Actions runs every hour, on the hour Nepal time, and on every push. It posts every package in `queue/` whose `publish_at` has passed. **There is no approval step.** Pushing a package whose time is "now" or in the past publishes it publicly within minutes.

## Rules

- Queue only what the user asked for, at the times they gave. If they gave no time, ask for one. Before pushing, repeat back the package, the platforms and the times.
- Videos never go into git. They go to the GitHub release `media-<package-id>`.
- File names: lowercase ASCII with hyphens, no spaces. GitHub renames asset files that contain spaces.
- Secrets never go into the repo. The user keeps them in GitHub Secrets; don't ask for them in chat.
- Captions and topics follow the channel rules:
  - Nepali in Devanagari, neutral documentary tone, no clickbait, nothing partisan.
  - Bikram Sambat dates first; AD dates written with सन्.
  - A source for every number.
  - Credit the voice when one is used (for example "आवाज: AI (Piper, OpenSLR 43, CC BY-SA 4.0)").
  - Set `ai_generated: true` whenever AI voice or visuals are used.
  - Nothing about the owner's employer, clients, or campaigns they advise.

## 1. Get the repo

If `/home/claude/khulasta-autopost` isn't a clone of the repo yet:

1. Attach `basantmote2080nepal/khulasta-autopost` with push access, using the add_repo tool.
2. Clone it to that path.
3. Run `pip install -r requirements.txt`.

Run `git pull` before every change.

## 2. Write the package

- Folder name: `queue/<YYYY-MM-DD>-<topic>-<format>`, for example `queue/2026-12-20-flag-short1`.
- Run `python -m autopost new <id>`, then fill in `post.yaml`. The template comments explain every field. `queue/_example/post.yaml` is a real, held example.
- Shorts usually go to every platform. Long landscape videos usually go to YouTube and Facebook only.
- Put the cover `.jpg` and any `.srt` subtitles in the package folder.
- Limits, which the validator checks:
  - YouTube title: 100 characters at most, no `<` or `>`.
  - Instagram caption: 2,200 characters and 30 hashtags at most.
  - X: 280 weighted characters (a Nepali letter counts 1, a link 23, an emoji 2).
  - Facebook: vertical videos of 3–90 s become Reels; others post as Page videos.
- X is off unless `settings.yaml` has `x: enabled: true`. TikTok always arrives as a ready-to-post task (a GitHub issue).

## 3. Check it locally

```bash
python -m autopost validate --only <id> --media-dir <folder holding the video>
```

Every line must start with ✓ before you continue.

## 4. Upload the media first, then push

```bash
gh release create media-<id> <video files> --repo basantmote2080nepal/khulasta-autopost \
  --prerelease --title "media <id>" --notes "Media for queue/<id>"
git add queue/<id> && git commit -m "queue: <id>" && git push
```

If the video is missing when the package comes due, the package waits and the user gets one notice. It posts once the file arrives.

## 5. Report back

After the run, or whenever the user asks what was posted:

1. Run `git pull`.
2. Read `queue/<id>/status.yaml` and report each platform by its state:
   - `done`: give the `url`.
   - `manual`: give the TikTok task link.
   - `waiting`, `blocked`, `invalid`, `failed` or `needs_check`: explain the `error` and how to fix it. The docstring in `autopost/status.py` explains each state.
3. To retry one platform:
   - Run `python -m autopost retry <id> <platform>`, then commit and push.
   - For `needs_check`, first make sure the post isn't already live. A retry would post it a second time.

## Controls

| To | Do |
|---|---|
| Pause everything | Set `paused: true` in `settings.yaml` |
| Hold one package | Set `hold: true` in its `post.yaml` |
| See the queue | Run `python -m autopost status` |
| Test credentials | Run the workflow with `command: check` (Actions tab) |
