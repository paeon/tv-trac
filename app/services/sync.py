"""
Scan → TVDB enrichment → Database persistence orchestrator.

Takes the output of the filesystem scanner, matches each show against
TheTVDB, fetches full metadata, and upserts everything into the database.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.show import Episode, Season, Show
from app.services.check import check_missing
from app.services.images import download_image, store_local_image
from app.services.metadata import country_name, language_name
from app.services import scan_progress
from app.services.scanner import ScannedShow, scan_media_root
from app.services.tvdb import tvdb

logger = logging.getLogger(__name__)

# TheTVDB v4 returns IDs like "series-393268" — extract the numeric portion
_TVDB_ID_RE = re.compile(r"[a-z]+-(\d+)", re.IGNORECASE)


def _parse_tvdb_id(raw: Any) -> int | None:
    """Parse a TheTVDB ID which may be a string like 'series-393268' or a plain int."""
    if raw is None:
        return None
    if isinstance(raw, int):
        return raw
    if isinstance(raw, str):
        m = _TVDB_ID_RE.match(raw)
        if m:
            return int(m.group(1))
        try:
            return int(raw)
        except (ValueError, TypeError):
            pass
    return None


def _extract_imdb_id(data: dict[str, Any]) -> str | None:
    """Pull the IMDb title ID from TheTVDB's `remoteIds` list."""
    for rid in data.get("remoteIds") or []:
        if rid.get("type") == 2 or "imdb" in str(rid.get("sourceName") or "").lower():
            return rid.get("id")
    return None


def _is_fully_synced(show: Show | None, scanned_show: ScannedShow) -> bool:
    """True if the show has its metadata and every scanned season/episode
    is already in the DB, so no TheTVDB call is needed."""
    if show is None:
        return False
    if not (show.overview and show.first_aired):
        return False
    # Metadata not yet backfilled (e.g. genres/network from smart groups)
    if show.genres is None:
        return False
    existing_seasons = {s.season_number: s for s in show.seasons}
    for season_num, scanned_season in scanned_show.seasons.items():
        season = existing_seasons.get(season_num)
        if season is None:
            return False
        existing_eps = {e.episode_number for e in season.episodes}
        for scanned_ep in scanned_season.episodes:
            if scanned_ep.episode_number not in existing_eps:
                return False
    return True


async def sync_shows(db: AsyncSession) -> dict[str, Any]:
    """Full scan-and-sync pipeline."""
    scan_progress.reset_cancel()

    scanned = scan_media_root()
    if not scanned:
        return {
            "status": "empty",
            "message": "No shows found in media root",
            "shows": [],
        }

    total_seasons = sum(len(s.seasons) for s in scanned.values())
    scan_progress.begin("shows", len(scanned) + total_seasons)

    # Pre-flight check — if TVDB is down, skip it for all shows
    tvdb_available = False
    try:
        await tvdb.authenticate()
        tvdb_available = True
    except Exception:
        logger.warning("TVDB is unreachable — proceeding with local data only")

    results = []
    try:
        for title, scanned_show in sorted(scanned.items()):
            if scan_progress.is_cancelled():
                raise scan_progress.ScanCancelled
            logger.info("Syncing show %r", title)
            scan_progress.set_current(title)
            scan_progress.increment()
            try:
                show_result = await _sync_one_show(db, title, scanned_show, tvdb_available)
                results.append(show_result)
            except scan_progress.ScanCancelled:
                raise
            except Exception as exc:
                logger.exception("Failed to sync show %r: %s", title, exc)
                results.append({"title": title, "status": "error", "error": str(exc)})
    except scan_progress.ScanCancelled:
        scan_progress.finish()
        return {"status": "cancelled", "shows": results}

    created = sum(1 for r in results if r.get("status") == "created")
    updated = sum(1 for r in results if r.get("status") == "updated")
    skipped = sum(1 for r in results if r.get("status") == "skipped")

    # ── Mark missing shows as deleted ─────────────────────────────────
    scanned_titles = set(scanned.keys())
    all_shows = await db.execute(
        select(Show).where(Show.deleted == False)  # noqa: E712
    )
    deleted_count = 0
    for show in all_shows.scalars().all():
        if show.title not in scanned_titles:
            show.deleted = True
            deleted_count += 1
    if deleted_count:
        await db.commit()
        logger.info("Soft-deleted %d show(s) no longer on disk", deleted_count)

    # ── Re-check missing episodes for changed shows only ───────────────
    # Newly-created or updated shows need their missing counts recomputed;
    # skipped (unchanged) shows keep their existing data so scans stay fast.
    scan_progress.set_current("Checking missing episodes...")
    changed_ids = [
        r["show_id"]
        for r in results
        if r.get("status") in ("created", "updated") and r.get("show_id")
    ]
    missing_report = None
    if changed_ids:
        if scan_progress.is_cancelled():
            scan_progress.finish()
            return {"status": "cancelled", "shows": results}
        try:
            missing_report = await check_missing(
                db, store=True, show_ids=changed_ids
            )
        except Exception:
            logger.warning("Failed to check missing episodes after scan")

    if missing_report and missing_report.get("status") == "cancelled":
        scan_progress.finish()
        return {"status": "cancelled", "shows": results}

    scan_progress.finish()

    return {
        "status": "ok",
        "shows_synced": len(results),
        "created": created,
        "updated": updated,
        "skipped": skipped,
        "deleted": deleted_count,
        "shows": results,
        "missing": missing_report.get("shows") if missing_report else None,
    }


async def _sync_one_show(
    db: AsyncSession, title: str, scanned_show: ScannedShow, tvdb_available: bool = True
) -> dict[str, Any]:
    """Sync a single scanned show against TVDB and the database."""

    # ── 0. Skip the API if this show is already fully synced ──────────────
    conditions = [Show.title == title]
    if scanned_show.tvdb_id:
        conditions.append(Show.tvdb_id == scanned_show.tvdb_id)
    existing = await db.execute(
        select(Show)
        .options(selectinload(Show.seasons).selectinload(Season.episodes))
        .where(or_(*conditions))
    )
    existing_show = existing.scalar_one_or_none()
    if _is_fully_synced(existing_show, scanned_show):
        logger.info("Skipping %r — already fully synced", title)
        # Count the skipped show's seasons as done so the progress bar
        # reflects that they were handled (skipped) immediately.
        for _ in scanned_show.seasons:
            scan_progress.increment()
        return {
            "title": title,
            "show_id": existing_show.id,
            "status": "skipped",
        }

    # ── 1. Try to find a TVDB match ─────────────────────────────────────
    tvdb_id: int | None = None
    tvdb_overview: str | None = None
    tvdb_poster: str | None = None
    tvdb_first_aired: str | None = None
    tvdb_slug: str | None = None
    tvdb_imdb_id: str | None = None
    tvdb_status: str | None = None
    tvdb_last_aired: str | None = None
    tvdb_genres: list[str] | None = None
    tvdb_network: str | None = None
    tvdb_country: str | None = None
    tvdb_language: str | None = None
    tvdb_seasons: dict[int, int] = {}  # season_number -> tvdb_season_id

    if tvdb_available:
        try:
            extended = None
            # If .nfo provided a TVDB ID, use it directly
            if scanned_show.tvdb_id:
                tvdb_id = scanned_show.tvdb_id
                extended = await tvdb.get_show_extended(tvdb_id)
                tvdb_overview = extended.get("overview") or extended.get("description")
                tvdb_poster = (
                    extended.get("image")
                    or extended.get("image_url")
                    or extended.get("poster")
                )
                tvdb_first_aired = extended.get("firstAired") or extended.get(
                    "first_aired"
                )
                tvdb_slug = extended.get("slug")
            else:
                search_results = await tvdb.search_show(title)
                if search_results:
                    # Pick the first result — could be improved with fuzzy matching
                    best_match = search_results[0]
                    tvdb_id = _parse_tvdb_id(
                        best_match.get("id") or best_match.get("tvdb_id")
                    )
                    tvdb_overview = best_match.get("overview") or best_match.get(
                        "description"
                    )
                    tvdb_poster = (
                        best_match.get("image_url")
                        or best_match.get("image")
                        or best_match.get("poster")
                    )

                    if tvdb_id:
                        # Get extended show data (overview, poster, season IDs)
                        extended = await tvdb.get_show_extended(tvdb_id)
                        tvdb_overview = (
                            tvdb_overview
                            or extended.get("overview")
                            or extended.get("description")
                        )
                        tvdb_poster = (
                            tvdb_poster
                            or extended.get("image")
                            or extended.get("image_url")
                            or extended.get("poster")
                        )
                        tvdb_first_aired = extended.get("firstAired") or extended.get(
                            "first_aired"
                        )
                        tvdb_slug = extended.get("slug")

            # Build season_number -> tvdb_season_id map from the extended response
            # Prefer Aired Order / official seasons over alternate orders
            if extended:
                tvdb_imdb_id = _extract_imdb_id(extended)
                status = extended.get("status") or {}
                tvdb_status = status.get("name")
                tvdb_last_aired = extended.get("lastAired") or extended.get(
                    "last_aired"
                )
                genres = extended.get("genres") or []
                tvdb_genres = [
                    g.get("name")
                    for g in genres
                    if isinstance(g, dict) and g.get("name")
                ]
                network = (
                    extended.get("originalNetwork")
                    or extended.get("latestNetwork")
                    or {}
                )
                tvdb_network = network.get("name") if isinstance(network, dict) else None
                tvdb_country = country_name(extended.get("originalCountry"))
                tvdb_language = language_name(extended.get("originalLanguage"))
                for s in extended.get("seasons") or []:
                    sn = s.get("number")
                    sid = s.get("id")
                    stype = (s.get("type") or {}).get("type", "")
                    if sn is not None and sid is not None:
                        sn = int(sn)
                        # Only overwrite if this is official, or no entry yet
                        if sn not in tvdb_seasons or stype == "official":
                            tvdb_seasons[sn] = int(sid)
        except Exception:
            logger.warning(
                "TVDB lookup failed for %r, proceeding with local data only", title
            )

    # ── 2. Upsert the Show ──────────────────────────────────────────────
    conditions = [Show.title == title]
    if tvdb_id:
        conditions.append(Show.tvdb_id == tvdb_id)
    result = await db.execute(select(Show).where(or_(*conditions)))
    show = result.scalar_one_or_none()

    is_new = show is None
    if is_new:
        show = Show(
            title=title,
            tvdb_id=tvdb_id,
            overview=tvdb_overview,
            first_aired=tvdb_first_aired,
            last_aired=tvdb_last_aired,
            tvdb_slug=tvdb_slug,
            imdb_id=tvdb_imdb_id,
            ended=(tvdb_status == "Ended"),
            genres=json.dumps(tvdb_genres) if tvdb_genres is not None else None,
            network=tvdb_network,
            country=tvdb_country,
            language=tvdb_language,
            status=tvdb_status,
        )
        db.add(show)
        await db.flush()
    else:
        # Update metadata if we got TVDB data
        if show.deleted:
            show.deleted = False  # show is back on disk
        if tvdb_id and not show.tvdb_id:
            show.tvdb_id = tvdb_id
        if tvdb_overview and not show.overview:
            show.overview = tvdb_overview
        if tvdb_first_aired and not show.first_aired:
            show.first_aired = tvdb_first_aired
        if tvdb_slug and not show.tvdb_slug:
            show.tvdb_slug = tvdb_slug
        if tvdb_imdb_id and not show.imdb_id:
            show.imdb_id = tvdb_imdb_id
        if tvdb_status == "Ended" and not show.ended:
            show.ended = True
        if tvdb_last_aired and not show.last_aired:
            show.last_aired = tvdb_last_aired
        if tvdb_genres is not None and show.genres is None:
            show.genres = json.dumps(tvdb_genres)
        if tvdb_network and not show.network:
            show.network = tvdb_network
        if tvdb_country and not show.country:
            show.country = tvdb_country
        if tvdb_language and not show.language:
            show.language = tvdb_language
        if tvdb_status and not show.status:
            show.status = tvdb_status

    # Prefer local artwork, then fall back to the API
    if scanned_show.poster_path:
        local_poster = store_local_image(scanned_show.poster_path, "show", show.id)
        if local_poster:
            show.poster_path = local_poster
    elif tvdb_poster and (
        not show.poster_path or show.poster_path.startswith(("http://", "https://"))
    ):
        local_poster = await download_image(tvdb_poster, "show", show.id)
        if local_poster:
            show.poster_path = local_poster
        elif not show.poster_path:
            show.poster_path = tvdb_poster

    # ── 3. Upsert Seasons and Episodes ──────────────────────────────────
    season_summaries = []
    for season_num, scanned_season in sorted(scanned_show.seasons.items()):
        if scan_progress.is_cancelled():
            raise scan_progress.ScanCancelled
        scan_progress.increment(f"Season {season_num}")
        # Find or create the season
        result = await db.execute(
            select(Season).where(
                Season.show_id == show.id, Season.season_number == season_num
            )
        )
        season = result.scalar_one_or_none()

        if season is None:
            season = Season(show_id=show.id, season_number=season_num)
            db.add(season)
            await db.flush()
            # Bump show updated_at when a new season is discovered
            show.updated_at = datetime.now(timezone.utc)

        # Try to get TVDB metadata for this season's episodes
        # Use get_season_extended for full episode details including overview
        tvdb_episodes: dict[int, dict[str, Any]] = {}
        tvdb_season_poster: str | None = None
        tvdb_season_id = tvdb_seasons.get(season_num)
        if tvdb_season_id:
            try:
                season_ext = await tvdb.get_season_extended(tvdb_season_id)
                tvdb_season_poster = season_ext.get("image") or season_ext.get(
                    "image_url"
                )
                for ep in season_ext.get("episodes") or []:
                    ep_num = ep.get("number")
                    if ep_num is not None:
                        tvdb_episodes[int(ep_num)] = ep
            except Exception:
                logger.warning(
                    "Failed to get season extended for season %d", season_num
                )

        # Prefer a local season poster, then fall back to the API
        if scanned_season.poster_path:
            local_poster = store_local_image(scanned_season.poster_path, "season", season.id)
            if local_poster:
                season.poster_path = local_poster
        elif tvdb_season_poster and (
            not season.poster_path
            or season.poster_path.startswith(("http://", "https://"))
        ):
            local_poster = await download_image(tvdb_season_poster, "season", season.id)
            if local_poster:
                season.poster_path = local_poster
            elif not season.poster_path:
                season.poster_path = tvdb_season_poster

        # Upsert each scanned episode
        ep_count = 0
        for scanned_ep in scanned_season.episodes:
            if scan_progress.is_cancelled():
                raise scan_progress.ScanCancelled
            ep_num = scanned_ep.episode_number
            result = await db.execute(
                select(Episode).where(
                    Episode.season_id == season.id,
                    Episode.episode_number == ep_num,
                )
            )
            episode = result.scalar_one_or_none()

            tvdb_ep = tvdb_episodes.get(ep_num, {})

            if episode is None:
                episode = Episode(
                    season_id=season.id,
                    episode_number=ep_num,
                    title=tvdb_ep.get("name")
                    or tvdb_ep.get("title")
                    or tvdb_ep.get("episodeName")
                    or scanned_ep.filename,
                    overview=tvdb_ep.get("overview") or tvdb_ep.get("description"),
                    air_date=tvdb_ep.get("aired")
                    or tvdb_ep.get("airDate")
                    or tvdb_ep.get("firstAired")
                    or tvdb_ep.get("air_date"),
                    runtime=tvdb_ep.get("runtime"),
                    file_path=scanned_ep.file_path,
                )
                db.add(episode)
                await db.flush()
            else:
                # Enrich existing episodes with TVDB metadata
                if not episode.file_path:
                    episode.file_path = scanned_ep.file_path
                if not episode.title:
                    ep_name = (
                        tvdb_ep.get("name")
                        or tvdb_ep.get("title")
                        or tvdb_ep.get("episodeName")
                    )
                    if ep_name:
                        episode.title = ep_name
                if not episode.overview:
                    ep_overview = tvdb_ep.get("overview") or tvdb_ep.get("description")
                    if ep_overview:
                        episode.overview = ep_overview
                if not episode.air_date:
                    ad = (
                        tvdb_ep.get("aired")
                        or tvdb_ep.get("airDate")
                        or tvdb_ep.get("firstAired")
                        or tvdb_ep.get("air_date")
                    )
                    if ad:
                        episode.air_date = ad
                if episode.runtime is None and tvdb_ep.get("runtime"):
                    episode.runtime = tvdb_ep["runtime"]

            # Prefer a local screenshot, then fall back to the API
            screencap = tvdb_ep.get("image")
            if scanned_ep.thumb_path:
                local_image = store_local_image(scanned_ep.thumb_path, "episode", episode.id)
                if local_image:
                    episode.image_path = local_image
            elif screencap and (
                not episode.image_path
                or episode.image_path.startswith(("http://", "https://"))
            ):
                local_image = await download_image(screencap, "episode", episode.id)
                if local_image:
                    episode.image_path = local_image
                elif not episode.image_path:
                    episode.image_path = screencap

            ep_count += 1

        season_summaries.append(
            {"season_number": season_num, "episodes_synced": ep_count}
        )

    await db.flush()

    # ── 4. Recalculate part_watched flags ──────────────────────────────
    await _recalc_flags(db, show.id)

    await db.commit()

    return {
        "title": title,
        "show_id": show.id,
        "tvdb_id": tvdb_id,
        "status": "created" if is_new else "updated",
        "seasons": season_summaries,
    }


async def _recalc_flags(db: AsyncSession, show_id: int) -> None:
    """Recalculate watch status for all seasons and the show."""
    result = await db.execute(select(Season).where(Season.show_id == show_id))
    seasons = result.scalars().all()

    for season in seasons:
        ep_result = await db.execute(
            select(Episode).where(Episode.season_id == season.id)
        )
        episodes = ep_result.scalars().all()
        if episodes:
            watched_count = sum(1 for ep in episodes if ep.watched)
            if watched_count == 0:
                season.part_watched = "unwatched"
            elif watched_count == len(episodes):
                season.part_watched = "watched"
            else:
                season.part_watched = "partial"

    show_result = await db.execute(select(Show).where(Show.id == show_id))
    show = show_result.scalar_one()
    statuses = {s.part_watched for s in seasons}
    if statuses == {"unwatched"}:
        show.part_watched = "unwatched"
    elif statuses == {"watched"}:
        show.part_watched = "watched"
    else:
        show.part_watched = "partial"
