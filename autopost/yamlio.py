"""YAML helpers.

Dates and times stay plain strings (PyYAML would otherwise turn
`2026-12-15 18:00:00` into a datetime and silently drop or shift the
time zone), so autopost.timeutil can interpret them in Nepal time.
"""

from __future__ import annotations

from pathlib import Path

import yaml

_TIMESTAMP = "tag:yaml.org,2002:timestamp"


class _Loader(yaml.SafeLoader):
    """SafeLoader that never converts values to dates."""


_Loader.yaml_implicit_resolvers = {
    key: [(tag, rx) for tag, rx in resolvers if tag != _TIMESTAMP]
    for key, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}


def loads(text: str):
    return yaml.load(text, Loader=_Loader)


def load(path: Path):
    with open(path, encoding="utf-8") as handle:
        data = yaml.load(handle, Loader=_Loader)
    return data if data is not None else {}


def dump(data, path: Path) -> None:
    """Write YAML atomically (temp file + rename)."""
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as handle:
        yaml.safe_dump(data, handle, allow_unicode=True, sort_keys=False, width=1000)
    tmp.replace(path)
