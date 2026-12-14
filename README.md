# Khulasta autopost

Scheduled, hands-off posting for **खुलस्त (Khulasta)** to YouTube, Facebook, Instagram, X and TikTok, run free on GitHub Actions.

```
queue/<package>/post.yaml  ──►  GitHub Actions (every hour + on every push)
video in release media-<package>      │
                                      ├─► YouTube    (free API)        ✅ automatic
                                      ├─► Facebook   (free API)        ✅ automatic
                                      ├─► Instagram  (free API)        ✅ automatic
                                      ├─► X          (paid per post)   ⏸ off until you add credits
                                      └─► TikTok     (no API for us)   📱 ready-to-post task on your phone
                                      ▼
queue/<package>/status.yaml  ◄── links, ids and any problems, committed back
GitHub issues                ◄── "Autopost log" with links, problems, TikTok tasks
```

First time? Follow **[SETUP.md](SETUP.md)** (about 30–45 minutes, once).

## Queue a post

The easy way: ask Claude, for example *"queue the flag Short for tomorrow 6 pm on all platforms"*. Claude writes the post package, uploads the video and pushes it. Read **[CLAUDE.md](CLAUDE.md)** to see exactly what it does.

By hand:

1. `python -m autopost new 2026-12-20-flag-short1` creates `queue/2026-12-20-flag-short1/post.yaml` from the template.
2. Fill it in. Remove the sections for platforms you don't want.
3. Small files (cover `.jpg`, subtitles `.srt`) go in the same folder. Videos go to a GitHub release tagged `media-2026-12-20-flag-short1`: **Releases → Draft a new release → tag `media-…` → attach the video → Publish**, or run `gh release create media-2026-12-20-flag-short1 video.mp4 --prerelease`. Use file names without spaces.
4. Commit and push. The `validate` workflow checks the package right away. At the `publish_at` time (Nepal time) the next hourly run posts it.

`publish_at: now` posts on the next run, which starts as soon as you push.

## What a post package looks like

```yaml
title: "Flag history – Short 1"
publish_at: "2026-12-20 18:00"        # Nepal time
video: "flag-short1.mp4"
cover: "flag-short1-cover.jpg"
ai_generated: true                    # AI label on YouTube and Facebook; reminder on the TikTok task
caption: |
  Default caption for any platform without its own.
youtube:
  title: "नेपालको झन्डा किन यस्तो आकारको?"
  description: |
    …sources and credits…
  tags: ["खुलस्त", "नेपाल"]
facebook: {}
instagram:
  caption: |
    …
tiktok: {}
```

The full template with every option is in [`autopost/template_post.yaml`](autopost/template_post.yaml). Each platform section can have its own `publish_at`, so you can stagger posts.

## Everyday controls

| You want to… | Do this |
|---|---|
| Stop everything | `paused: true` in `settings.yaml`, push |
| Keep one package queued but not posted | `hold: true` in its `post.yaml` |
| See what happened | `queue/<package>/status.yaml`, the **Autopost log** issue, or **Actions** |
| Retry a platform | delete its block in `status.yaml` (or `python -m autopost retry <package> <platform>`) |
| Post right now | `publish_at: now`, push; or **Actions → autopost → Run workflow** |
| Test without posting | **Actions → autopost → Run workflow → dry-run** |
| Check the logins still work | **Actions → autopost → Run workflow → check** |
| Turn on X | add credits and secrets (SETUP.md, step 4), set `x: enabled: true` |

## Safety

- **Never posts twice.** Before each upload, an `in_progress` marker is pushed to GitHub. If that push fails, nothing is posted. If a run dies mid-upload, the next run marks it `needs_check` and asks you to look, instead of posting again.
- **Uncertain means stop.** When a platform doesn't answer at the moment of publishing, the tool first checks whether the post went live. If it can't tell, it marks the post `needs_check` and opens an issue.
- **Temporary errors are retried.** Rate limits and outages are retried up to 3 times, one hour apart. Permanent errors, like a title that's too long, are reported once.
- **Files late? It waits.** If the video isn't uploaded yet, the package waits and posts once the file arrives.
- **Secrets stay in GitHub.** The workflow reads them from GitHub Secrets. They never appear in the repo.

## Limits and costs

| | Limit (per platform's docs, Dec 2026) | Cost |
|---|---|---|
| YouTube | 100 uploads a day per API project | free |
| Facebook | 30 Reels a day through the API; Reels 3–90 s | free |
| Instagram | 100 posts a day; needs a professional account linked to the Page | free |
| X | videos up to 20 min | $0.015 a post, $0.20 with a link |
| TikTok | manual task | free |
| GitHub Actions | 2,000 free minutes a month on private repos; this uses about 750 | free |

Run times are on the hour, Nepal time. GitHub can start a run a few minutes late, so set `publish_at` on the hour (18:00, not 18:20).

## Development

```bash
pip install -r requirements-dev.txt
python -m pytest -q                 # 46 tests, all platform APIs mocked
python -m autopost validate         # check the queue
python -m autopost run --dry-run    # see what would be posted now
```

Code map: `autopost/runner.py` decides and records, `autopost/platforms/*.py` talk to each platform, `autopost/status.py` explains every state.
