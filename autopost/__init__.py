"""Khulasta autopost: scheduled posting to YouTube, Facebook, Instagram, X and TikTok.

Posts live in queue/<package>/post.yaml. A GitHub Actions workflow runs
`python -m autopost run` every hour and on every push; anything whose
publish time has passed is posted, and the result is written back to
queue/<package>/status.yaml so nothing is ever posted twice.
"""

__version__ = "1.0.0"
