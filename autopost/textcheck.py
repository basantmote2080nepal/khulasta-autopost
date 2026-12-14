"""Caption checks.

x_length() follows X's counting rules (twitter-text v3): characters in the
ranges below count as 1 (this includes Devanagari, U+0900-U+097F), all other
characters count as 2, every link counts as 23, and an emoji counts as 2.
"""

from __future__ import annotations

import re
import unicodedata

_LIGHT_RANGES = ((0x0000, 0x10FF), (0x2000, 0x200D), (0x2010, 0x201F), (0x2032, 0x2037))
_URL = re.compile(r"https?://[^\s]+|(?<![\w@])(?:www\.)?[a-z0-9-]+\.(?:com|org|net|np|be|ly|io|co|me)(?:/[^\s]*)?", re.I)
_HASHTAG = re.compile(r"(?<!\w)#[\wऀ-ॿ]+")
_MENTION = re.compile(r"(?<![\w@])@[A-Za-z0-9_.]+")
_EMOJI_JOINERS = {0x200D, 0xFE0F, 0xFE0E}


def _char_weight(code: int) -> int:
    return 1 if any(lo <= code <= hi for lo, hi in _LIGHT_RANGES) else 2


def _is_emoji(code: int) -> bool:
    return code >= 0x1F000 or 0x2600 <= code <= 0x27BF


def x_length(text: str) -> int:
    text = unicodedata.normalize("NFC", text or "")
    total = 0
    pos = 0
    for match in _URL.finditer(text):
        total += _plain_length(text[pos:match.start()]) + 23
        pos = match.end()
    return total + _plain_length(text[pos:])


def _plain_length(text: str) -> int:
    total = 0
    in_emoji = False
    for char in text:
        code = ord(char)
        if code in _EMOJI_JOINERS or 0x1F3FB <= code <= 0x1F3FF:
            continue  # part of the previous emoji
        if _is_emoji(code):
            if not in_emoji:
                total += 2
            in_emoji = True
            continue
        in_emoji = False
        total += _char_weight(code)
    return total


def has_link(text: str) -> bool:
    return bool(_URL.search(text or ""))


def hashtags(text: str) -> list[str]:
    return _HASHTAG.findall(text or "")


def mentions(text: str) -> list[str]:
    return _MENTION.findall(text or "")
