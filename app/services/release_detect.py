"""
Detect leftover download-client folders (e.g. SABnzbd/nzbget/torrent clients)
so the scanner can skip them instead of treating them as real shows/movies.

Release/download folders typically use scene naming (dots as word separators,
a quality/resolution tag, and a ``-GROUP`` suffix) and may contain unpack/parity
artifacts left behind after the media was copied to its final location.
"""

from __future__ import annotations

import re
from pathlib import Path

# Resolution/quality tokens commonly found in scene release names.
_QUALITY_TAG = re.compile(
    r"\b(1080p|720p|2160p|480p|4k|uhd|2160|web-dl|webrip|web|bluray|blu-ray|"
    r"brrip|bdrip|hdrip|hdtv|pdtv|dvdrip|remux|hevc|x264|x265|h\.?264|h\.?265|"
    r"10bit|hdr|dv|ddp|aac|ac3|amzn|nf|dsnp|atvp|hmax|proper|repack)\b",
    re.IGNORECASE,
)

# A trailing release-group suffix, e.g. "Show.Name.S01E01.1080p-GROUP".
_GROUP_SUFFIX = re.compile(r"-[A-Za-z0-9_.]+$")

# Files left behind by download clients.
_ARTIFACT_SUFFIXES = {
    ".part",
    ".par2",
    ".sfv",
    ".nzb",
    ".rar",
    ".srr",
    ".srs",
    ".ovb",
    ".001",
    ".002",
}
_ARTIFACT_DIRS = {"_unpack_", "_unpack", "sample"}


def looks_like_release_folder(name: str) -> bool:
    """Return True if a folder name looks like a scene/release download folder.

    Requires a quality/resolution tag **and** a second signal (dots used as
    word separators, or a trailing ``-GROUP`` suffix). This avoids flagging
    ordinary folders like ``Movie Name (2023)`` or ``Doctor.Who.2005``.
    """
    if not name:
        return False
    if not _QUALITY_TAG.search(name):
        return False
    if "." in name or _GROUP_SUFFIX.search(name):
        return True
    return False


def has_download_artifacts(path: Path) -> bool:
    """Return True if the directory contains leftover download-client artifacts."""
    try:
        entries = list(path.iterdir())
    except OSError:
        return False
    for entry in entries:
        if entry.name.lower() in _ARTIFACT_DIRS:
            return True
        if entry.suffix.lower() in _ARTIFACT_SUFFIXES:
            return True
    return False
