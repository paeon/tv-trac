"""
Transcoded video previews for in-browser playback.

The Files page has a direct "Play" button (raw streaming) and a "Preview" button
that guarantees the clip is playable by the browser. This module probes a file's
codecs with ffprobe and then either:

* serves the original (video is H.264 and audio is AAC/MP3/etc. — already safe),
* re-encodes only the audio to AAC (video is H.264 but audio is AC3/E-AC3/DTS),
  or
* fully re-encodes to H.264 + AAC (video is HEVC or otherwise unsupported).

Transcoded clips are limited to `settings.preview_duration` seconds and cached in
`settings.preview_dir` keyed by the source path + mtime + size, so a file is only
transcoded once until it changes.
"""

from __future__ import annotations

import hashlib
import json
import logging
import shutil
import subprocess
from pathlib import Path

from app.config import settings

logger = logging.getLogger(__name__)

PREVIEW_DIR = Path(settings.preview_dir).resolve()

# Codecs the HTML5 <video> element can generally play without transcoding.
BROWSER_SAFE_VIDEO = {"h264", "vp8", "vp9", "av1"}
BROWSER_SAFE_AUDIO = {"aac", "mp3", "opus", "vorbis", "flac", "pcm_s16le", "alac"}


def ensure_dir() -> None:
    PREVIEW_DIR.mkdir(parents=True, exist_ok=True)


def _probe(path: Path) -> dict | None:
    """Return the first video/audio codec names, or None if probing fails."""
    cmd = [
        "ffprobe",
        "-v", "error",
        "-show_entries", "stream=codec_type,codec_name",
        "-of", "json",
        str(path),
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError:
        return None
    video = audio = None
    for stream in data.get("streams", []):
        ctype = stream.get("codec_type")
        codec = stream.get("codec_name")
        if ctype == "video" and video is None:
            video = codec
        elif ctype == "audio" and audio is None:
            audio = codec
    return {"video": video, "audio": audio}


def _mode(info: dict | None) -> str:
    """Decide how to produce a playable preview."""
    if info is None:
        return "full"  # couldn't probe — be safe and fully transcode
    video = info.get("video")
    audio = info.get("audio")
    video_safe = video in BROWSER_SAFE_VIDEO
    audio_safe = audio is None or audio in BROWSER_SAFE_AUDIO
    if video_safe and audio_safe:
        return "direct"
    if video_safe and not audio_safe:
        return "audio"
    return "full"


def _cache_path(src: Path) -> Path:
    stat = src.stat()
    key = f"{src.resolve()}|{stat.st_mtime_ns}|{stat.st_size}"
    digest = hashlib.sha256(key.encode()).hexdigest()[:16]
    return PREVIEW_DIR / f"{digest}.mp4"


def _run_ffmpeg(mode: str, src: Path, dst: Path) -> None:
    duration = settings.preview_duration
    common = [
        "-map", "0:v:0", "-map", "0:a:0?",
        "-c:a", "aac", "-b:a", "192k",
        "-t", str(duration),
        "-f", "mp4",
        "-movflags", "+faststart",
    ]
    if mode == "audio":
        cmd = ["ffmpeg", "-y", "-i", str(src), "-c:v", "copy", *common, str(dst)]
    else:  # full
        cmd = [
            "ffmpeg", "-y", "-i", str(src),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            *common,
            str(dst),
        ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
    if result.returncode != 0:
        raise RuntimeError(result.stderr[-500:] if result.stderr else "ffmpeg failed")


def _transcode(mode: str, src: Path, dst: Path) -> None:
    if mode == "audio":
        try:
            _run_ffmpeg("audio", src, dst)
            return
        except RuntimeError:
            logger.warning("audio-only remux failed for %s; falling back to full transcode", src)
            dst.unlink(missing_ok=True)
    _run_ffmpeg("full", src, dst)


def get_or_create(src: Path) -> Path:
    """Return a playable preview path for `src`, transcoding (and caching) if needed."""
    ensure_dir()
    mode = _mode(_probe(src))
    if mode == "direct":
        return src

    cache = _cache_path(src)
    if cache.exists() and cache.stat().st_size > 0:
        return cache

    tmp = cache.with_suffix(".part")
    tmp.unlink(missing_ok=True)
    try:
        _transcode(mode, src, tmp)
        tmp.replace(cache)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return cache
