# Khulasta autopost: notes for Claude

This repo posts Khulasta videos by itself: `.github/workflows/autopost.yml` runs `python -m autopost run` every hour and on every push. **Anything in `queue/` that is due gets published publicly, with no approval step.**

- To queue, check or retry posts, follow `.claude/skills/khulasta-autopost/SKILL.md`.
- Queue posts only when the user asks, at the times they gave. Never on your own initiative.
- Videos go to the release `media-<package>`, not into git (`*.mp4` is git-ignored).
- Never add secrets to any file. They live in GitHub Secrets, and the user manages them.

## Changing the code

- Run `python -m pytest -q` before every push. All platform APIs are mocked; tests never touch the network.
- Where things live:
  - `autopost/runner.py`: plans and records.
  - `autopost/platforms/`: one adapter per platform.
  - `autopost/status.py`: the state machine.
  - `autopost/gitops.py`: the push-before-post safety marker.
- An adapter raises `PublishError(retryable=True)` only when nothing can have gone public. It raises `uncertain=True` when the post might be live. Uncertain outcomes are never retried automatically.
