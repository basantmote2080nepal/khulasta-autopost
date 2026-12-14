"""Read duration and size of a video.

Uses ffprobe when it is installed; otherwise reads the MP4 boxes directly
(mvhd for duration, tkhd of the video track for width and height), so the
GitHub workflow doesn't need to install ffmpeg.
"""

from __future__ import annotations

import json
import shutil
import struct
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass
class MediaInfo:
    duration: float
    width: int
    height: int
    size: int

    @property
    def vertical(self) -> bool:
        return self.height > self.width


def probe(path: Path) -> MediaInfo:
    if shutil.which("ffprobe"):
        try:
            return _ffprobe(path)
        except Exception:
            pass
    return probe_mp4(path)


def _ffprobe(path: Path) -> MediaInfo:
    out = subprocess.run(
        [
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=width,height:format=duration",
            "-of", "json", str(path),
        ],
        check=True, capture_output=True, text=True, timeout=120,
    )
    data = json.loads(out.stdout)
    stream = (data.get("streams") or [{}])[0]
    return MediaInfo(
        duration=float(data["format"]["duration"]),
        width=int(stream["width"]),
        height=int(stream["height"]),
        size=path.stat().st_size,
    )


def _boxes(handle, start: int, end: int):
    pos = start
    while pos + 8 <= end:
        handle.seek(pos)
        header = handle.read(8)
        if len(header) < 8:
            return
        size, kind = struct.unpack(">I4s", header)
        header_size = 8
        if size == 1:
            size = struct.unpack(">Q", handle.read(8))[0]
            header_size = 16
        elif size == 0:
            size = end - pos
        if size < header_size:
            return
        yield kind.decode("latin-1"), pos + header_size, pos + size
        pos += size


def probe_mp4(path: Path) -> MediaInfo:
    size = path.stat().st_size
    with open(path, "rb") as handle:
        moov = next((b for b in _boxes(handle, 0, size) if b[0] == "moov"), None)
        if moov is None:
            raise ValueError(f"{path.name} is not an MP4 video (no 'moov' box)")
        duration = None
        width = height = None
        for kind, start, end in _boxes(handle, moov[1], moov[2]):
            if kind == "mvhd":
                handle.seek(start)
                version = handle.read(1)[0]
                handle.read(3)
                if version == 1:
                    handle.read(16)
                    timescale, length = struct.unpack(">IQ", handle.read(12))
                else:
                    handle.read(8)
                    timescale, length = struct.unpack(">II", handle.read(8))
                duration = length / timescale if timescale else None
            elif kind == "trak" and width is None:
                w, h, is_video = _track(handle, start, end)
                if is_video and w and h:
                    width, height = w, h
    if duration is None or width is None:
        raise ValueError(f"could not read the duration or size of {path.name}")
    return MediaInfo(duration=duration, width=width, height=height, size=size)


def _track(handle, start: int, end: int):
    width = height = None
    is_video = False
    for kind, box_start, box_end in _boxes(handle, start, end):
        if kind == "tkhd":
            handle.seek(box_end - 8)
            w_fixed, h_fixed = struct.unpack(">II", handle.read(8))
            width, height = w_fixed >> 16, h_fixed >> 16
        elif kind == "mdia":
            for inner, inner_start, _inner_end in _boxes(handle, box_start, box_end):
                if inner == "hdlr":
                    handle.seek(inner_start + 8)
                    is_video = handle.read(4) == b"vide"
    return width, height, is_video
