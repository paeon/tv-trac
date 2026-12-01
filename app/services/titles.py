"""
Find and fix show/movie folders that are missing their year.

Renames a folder like ``Citadel`` to ``Citadel (2023)`` on disk, and keeps the
stored episode/movie file paths in sync. Folders that already contain the year
(e.g. ``Deceit (2021)``) are left untouched.

The current folder is resolved from the live filesystem (not just the stored
file path), so folders renamed outside the app are still detected correctly.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import settings
from app.models.movie import Movie
from app.models.show import Episode, Season, Show

logger = logging.getLogger(__name__)

VIDEO_EXTENSIONS = {".mkv", ".mp4", ".avi", ".m4v", ".mov", ".wmv", ".flv", ".webm"}

_YEAR_SUFFIX = re.compile(r"\s*\(\d{4}\)\s*$")


@dataclass
class RenameCandidate:
    kind: str  # "show" | "movie"
    id: int
    title: str
    year: str
    current_path: Path
    new_path: Path

    @property
    def current_name(self) -> str:
        return self.current_path.name

    @property
    def new_name(self) -> str:
        return self.new_path.name


def _strip_year(name: str) -> str:
    """Normalize a folder/title name by removing a trailing (YYYY) and casing."""
    return _YEAR_SUFFIX.sub("", name or "").strip().lower()


def _folder_map(root: Path) -> dict[str, Path]:
    """Map normalized top-level folder name -> path."""
    mapping: dict[str, Path] = {}
    if not root.is_dir():
        return mapping
    for entry in root.iterdir():
        if entry.is_dir():
            mapping[_strip_year(entry.name)] = entry
    return mapping


def _show_folder(show: Show) -> Path | None:
    """Derive the show's folder from the first episode file path (may be stale)."""
    for season in sorted(show.seasons, key=lambda s: s.season_number):
        for ep in sorted(season.episodes, key=lambda e: e.episode_number):
            if ep.file_path:
                return Path(ep.file_path).parent.parent
    return None


def _resolve_folder(
    stored: Path | None, title: str, folder_map: dict[str, Path]
) -> Path | None:
    """Return the current on-disk folder, preferring a valid stored path."""
    if stored is not None and stored.is_dir():
        return stored
    return folder_map.get(_strip_year(title))


async def compute_renames(db: AsyncSession) -> list[RenameCandidate]:
    """Return proposed folder renames for shows/movies missing their year."""
    candidates: list[RenameCandidate] = []
    show_map = _folder_map(Path(settings.media_root))
    movie_map = _folder_map(Path(settings.media_root_movies))

    result = await db.execute(
        select(Show)
        .options(selectinload(Show.seasons).selectinload(Season.episodes))
        .where(Show.deleted == False)  # noqa: E712
    )
    for show in result.scalars().all():
        if not show.first_aired:
            continue
        year = show.first_aired[:4]
        folder = _resolve_folder(_show_folder(show), show.title, show_map)
        base = folder.name.strip() if folder else ""
        if not folder or year in base:
            continue
        new_path = folder.parent / f"{base} ({year})"
        if new_path.exists():
            continue
        candidates.append(
            RenameCandidate("show", show.id, show.title, year, folder, new_path)
        )

    result = await db.execute(select(Movie).where(Movie.deleted == False))  # noqa: E712
    for movie in result.scalars().all():
        if not movie.first_aired:
            continue
        year = movie.first_aired[:4]
        stored = Path(movie.file_path).parent if movie.file_path else None
        folder = _resolve_folder(stored, movie.title, movie_map)
        base = folder.name.strip() if folder else ""
        if not folder or year in base:
            continue
        new_path = folder.parent / f"{base} ({year})"
        if new_path.exists():
            continue
        candidates.append(
            RenameCandidate("movie", movie.id, movie.title, year, folder, new_path)
        )

    return candidates


async def apply_renames(db: AsyncSession) -> dict:
    """Rename candidate folders on disk and update stored file paths."""
    candidates = await compute_renames(db)
    results: dict = {"renamed": [], "skipped": [], "errors": []}

    for c in candidates:
        old_prefix = str(c.current_path)
        new_prefix = str(c.new_path)

        try:
            c.current_path.rename(c.new_path)
        except OSError as exc:
            logger.warning(
                "Rename failed %s -> %s: %s", c.current_path, c.new_path, exc
            )
            results["errors"].append(
                {
                    "title": c.title,
                    "from": c.current_name,
                    "to": c.new_name,
                    "error": str(exc),
                }
            )
            continue

        if c.kind == "show":
            show = (
                await db.execute(
                    select(Show)
                    .options(selectinload(Show.seasons).selectinload(Season.episodes))
                    .where(Show.id == c.id)
                )
            ).scalar_one_or_none()
            if show:
                for season in show.seasons:
                    for ep in season.episodes:
                        if ep.file_path and ep.file_path.startswith(old_prefix):
                            ep.file_path = new_prefix + ep.file_path[len(old_prefix) :]
        else:
            movie = (
                await db.execute(select(Movie).where(Movie.id == c.id))
            ).scalar_one_or_none()
            if movie:
                # Re-derive the movie's file path from the renamed folder.
                for f in sorted(c.new_path.iterdir()):
                    if f.is_file() and f.suffix.lower() in VIDEO_EXTENSIONS:
                        movie.file_path = str(f)
                        break

        results["renamed"].append(
            {
                "kind": c.kind,
                "title": c.title,
                "from": c.current_name,
                "to": c.new_name,
                "year": c.year,
            }
        )

    await db.commit()
    return results
