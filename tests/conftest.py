from __future__ import annotations

import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest

from autopost import yamlio
from autopost.config import load_settings

ROOT = Path(__file__).resolve().parents[1]


def _make_video(path: Path, size: str, seconds: int) -> Path:
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-y",
            "-f", "lavfi", "-i", f"testsrc=size={size}:rate=30",
            "-f", "lavfi", "-i", "sine=frequency=440",
            "-t", str(seconds), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
            str(path),
        ],
        check=True,
    )
    return path


@pytest.fixture(scope="session")
def media_dir(tmp_path_factory) -> Path:
    folder = tmp_path_factory.mktemp("media")
    _make_video(folder / "short.mp4", "270x480", 5)
    _make_video(folder / "long.mp4", "640x360", 6)
    (folder / "cover.jpg").write_bytes(b"\xff\xd8\xff\xe0fake-jpeg")
    (folder / "subs.ne.srt").write_text("1\n00:00:00,000 --> 00:00:02,000\nनमस्ते\n", encoding="utf-8")
    return folder


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    (tmp_path / "queue").mkdir()
    shutil.copy(ROOT / "settings.yaml", tmp_path / "settings.yaml")
    return tmp_path


@pytest.fixture
def settings(repo):
    return load_settings(repo)


def make_package(repo: Path, name: str, data: dict, files=()) -> Path:
    folder = repo / "queue" / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "post.yaml").write_text(yamlio_dumps(data), encoding="utf-8")
    for file in files:
        shutil.copy(file, folder / Path(file).name)
    return folder


def yamlio_dumps(data: dict) -> str:
    import yaml

    return yaml.safe_dump(data, allow_unicode=True, sort_keys=False)


def at(text: str) -> datetime:
    """A moment given in Nepal time."""
    from zoneinfo import ZoneInfo

    return datetime.fromisoformat(text).replace(tzinfo=ZoneInfo("Asia/Kathmandu")).astimezone(timezone.utc)


def read_status(repo: Path, name: str) -> dict:
    path = repo / "queue" / name / "status.yaml"
    return yamlio.load(path) if path.exists() else {}
