from .base import Adapter, Context, PublishError, Result
from .facebook import Facebook
from .instagram import Instagram
from .tiktok import TikTokManual
from .x import X
from .youtube import YouTube

ADAPTERS = {
    "youtube": YouTube,
    "facebook": Facebook,
    "instagram": Instagram,
    "x": X,
    "tiktok": TikTokManual,
}


def build_adapters(settings, env=None, http=None, sleep=None, log=print) -> dict:
    kwargs = {"env": env, "http": http, "log": log}
    if sleep is not None:
        kwargs["sleep"] = sleep
    return {name: cls(settings, **kwargs) for name, cls in ADAPTERS.items()}


__all__ = ["ADAPTERS", "Adapter", "Context", "PublishError", "Result", "build_adapters"]
