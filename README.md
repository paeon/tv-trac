# TV-Trac

A self-hosted **TV show and movie tracker** that scans your local media folders, enriches them with metadata from [TheTVDB](https://thetvdb.com) (TV) and [TMDB](https://www.themoviedb.org) (movies), and gives you a clean, filterable web UI to track what you've watched, what you're watching, and what's coming next.

It runs as a single Docker container, stores everything in a local SQLite database, and works fine offline — it just skips metadata enrichment when the API isn't reachable.

---

## Table of contents

- [Features](#features)
- [How it works](#how-it-works)
- [Prerequisites](#prerequisites)
- [Media organisation](#media-organisation)
- [Environment variables](#environment-variables)
- [Quick start — Docker](#quick-start--docker)
- [Setup — Dockge](#setup--dockge)
- [Using the app](#using-the-app)
- [Video playback (VLC)](#video-playback-vlc)
- [Data & storage](#data--storage)
- [Backup & restore](#backup--restore)
- [Backing up to a Kodi/SMB share](#backing-up-to-a-kodi--smb-share)
- [Bringing drives online (helper script)](#bringing-drives-online-helper-script)
- [Updating](#updating)
- [Logging](#logging)
- [API endpoints](#api-endpoints)
- [Tech stack](#tech-stack)
- [Attribution & license](#attribution--license)

---

## Features

### Media scanning

- Recursively scans your TV and movie directories.
- **Live scan progress** — the Scan button shows the current item being scanned and an approximate percentage (e.g. `Shows 8/13 (62%) — The Gulf`).
- Supports `Show/Season 01/S01E01.mkv` and `Movie (2023)/Movie (2023).mkv` folder layouts.
- Detects `S01E01`, `s01e01`, and `1x01` filename patterns.
- Video extensions: `.mkv` `.mp4` `.avi` `.m4v` `.mov` `.wmv` `.flv` `.webm`.
- Reads `tvshow.nfo` / `movie.nfo` files when present to get exact titles and TheTVDB/TMDB IDs (useful for ambiguous names).
- Skips leftover download-client folders (scene/release names like `Show.Name.S01E01.1080p-GROUP`, and movie folders with no video file) so SABnzbd/nzbget leftovers aren't imported as shows/movies. Toggle with `SKIP_RELEASE_FOLDERS`.
- **Fix Titles** — checks for folders missing the year and can rename them on disk (e.g. `Citadel` → `Citadel (2023)`), keeping stored file paths in sync. Run from the header button.
- Items removed from disk are **soft-deleted** — hidden from listings but kept in the database so history isn't lost.

### Metadata enrichment

- **TheTVDB v4** — show overviews, posters, first-air dates, runtimes, seasons, and full episode details (title, overview, air date, runtime).
- **TMDB v3** — movie overviews, posters, release dates, runtimes, and IMDb IDs.
- **IMDb ID auto-fill** — extracted from TheTVDB's `remoteIds` for shows and TMDB's `imdb_id` for movies; you can also set it manually and the manual value takes precedence.
- **Missing-episode check** — compares your library against TheTVDB and flags shows with missing seasons/episodes (`season 1 missing, 6 episodes` etc.).
- Built-in **rate limiting** to stay within TheTVDB and TMDB API limits (roughly 10 req/s and 4 req/s respectively).
- **Offline-safe** — if the APIs are unreachable, the app still works using only local data.

### Local artwork caching

- Artwork is **preferred from local files first**, then downloaded from TheTVDB/TMDB as a fallback — reducing API load on large libraries.
- Local posters/thumbnails are recognised by Kodi/Plex/Emby conventions: `poster.*`, `folder.*`, `cover.*`, `show.*`, `movie.*`, and episode `{filename}-thumb.*` files next to the video.
- Everything is copied/downloaded to `data/images/{show|movie|season|episode}/` and served locally rather than hot-linked.
- Cached files are reused on subsequent scans.

### Tracking & organisation

- **Watch tracking** — mark episodes and movies watched/unwatched with timestamps.
- **Calendar picker** — set a custom watched date (e.g. if you watched it earlier).
- **Status badges** — Unwatched / Part watched / Watched at the show, season, and movie level.
- **Notes** — editable per show and per movie, with a visual indicator when a note exists.
- **Watchlist** — toggle shows/movies onto a watchlist, with a quick filter and a `WL` badge.
- **Star ratings** — 0–5 stars per show/movie, with per-rating filters and high/low sorting.
- **Hide/unhide** — keep a show/movie in the database but hide it from the main listings (e.g. dropped shows).
- **Ended flag** — auto-set from TheTVDB's show `status` (and also settable manually). The **Ended** and **Continuing** filters show the count and let you filter by status. Ended shows still have their missing seasons/episodes reported.
- **Groups** — create your own named groups (e.g. "Harlan Coben", "Mission Impossible"), assign shows and movies to them, and filter the Shows/Movies listings by group.
- **Smart groups** — create rule-based groups from metadata (TV: Genre, Network, Country, Language, Status, Year; Movies: Genre, Studio, Country, Language, Year). Pick a field and a value (auto-suggested from your library) and the group auto-populates dynamically on every scan.
- **Backed up marker** — mark a show/movie as backed up (files offloaded to a backup drive). Marking a show backed up also adds it to a shared **Backed Up** group (auto-created) and jumps to the Files page with that show's folder **pre-checked** in the source pane, ready to copy/move the whole folder (uncheck and drill in for a partial backup). Un-marking removes it from the group. It shows a `💾 backup` badge in listings but stays fully searchable, so you know not to re-download it.

### Backup & file transfer

- **Copy (backup) and Move (cut & paste)** — a dual-pane file browser where both panes can browse any drive (media libraries, backups, or extra drives), so you can copy/move files between any two drives (e.g. backup → Kodi, Kodi → main media). Select **multiple files/folders at once** with checkboxes, with live progress and cancellation.
- **Separate backup drives** — three built-in destinations (TV, Movies, Dockge) plus an auto-discovered list of **extra drives**: any subdirectory of a configured parent directory becomes a destination, labelled by its folder name (e.g. `data1`, `koditv`), pointing at that drive's root. Add/remove a drive by mounting it under the parent and restarting.
- **In-folder search** — a search box on each pane filters the listing so you don't have to scroll a long directory.
- **Refresh & sortable columns** — a 🔄 button re-fetches the current folder, and clickable **Name** / **Size** column headings sort the listing A–Z / Z–A (or by size).
- **Video preview** — a ▶ button next to video files streams them in a built-in HTML5 player (with seeking), so you can quickly check language, subtitles and quality. Direct-streamed (no transcode): `.mp4` plays everywhere; `.mkv`/`.avi` play in Chrome/Edge/Firefox when the codecs are browser-compatible.
- **Play in VLC** — a ▶ VLC button next to video files tells a companion [jlesage/vlc](https://github.com/jlesage/docker-vlc) container to play the file, then opens its web player. Because VLC decodes everything server-side (HEVC, AC3/E-AC3/DTS, etc.), this is the reliable fallback for files the browser can't play natively.
- **Delete, rename & new folder** — a 🗑 button deletes each entry (with confirmation), a ✏️ button renames files/folders in place, and a ➕ Folder button creates a new directory in either pane.
- **Link back to the detail page** — after a copy/move finishes, the Files page offers a direct link to the matching show/movie detail page (so you can mark it as backed up without searching again).
- **Dockge backup** — a one-click snapshot of the Dockge `stacks` + `config` directories into a timestamped folder on the Dockge backup drive (e.g. `dockge-20261220-131234/`).
- **Mount detection** — the Files page checks whether each drive lives on a separate filesystem (i.e. actually mounted) versus an empty auto-created directory, and reports `mounted`, `mounted (empty)`, or `not mounted`.
- **Configurable drives** — the media libraries act as sources; backup and Dockge paths, plus a parent directory for extra drives, are set via `.env` and mounted into the container by `docker-compose.yml`.

### UI & browsing

- **Four pages** — Shows, Movies, Recently Aired Episodes, and Files (file transfer).
- **Grid (default) and list views**, toggleable, with larger poster-centric grid cards.
- **Search-as-you-type** on all pages (with a clear-field button).
- **Filters** — status (watched/partial/unwatched), watchlist, hidden, ended, continuing, rating (1–5 stars), first-aired/release-date (Upcoming, Last month, Last six months, 1/3/5/10 years, and older), and a "New Content" filter (days since added). Each filter button shows a live **count** of how many items it would return, visible even when inactive.
- **Sorting** — A–Z, Z–A, Recently Added, First Aired (newest/oldest), Rating (high/low). When a first-aired/release-date filter is active (and no explicit sort is chosen), results are listed **by date** (soonest first for Upcoming, newest first otherwise).
- **Pagination** — 10 / 25 / 50 / 100 items per page.
- **Recently Aired Episodes** — a dedicated page listing episodes across all shows, with a toggle between **Recently Aired** (by air date, the default) and **Recently Added** (by when the episode was scanned in), an "Added in" date filter (last 1/3/7/30 days), a "Show" depth selector (last 10/20/30/50/100/200/500/All), pagination, search, hide-watched, hidden-show detection, and deep links back to the show/season/episode.
- **Per-show stats** — each show card shows season counts (available · watched · missing) and episode counts (available · watched · missing) at a glance, with missing highlighted, plus the date it was added.
- **Show & movie detail pages** — full metadata, poster, collapsible seasons (expand/collapse all), per-episode watched state, notes, IMDb links, rating, watchlist, hide toggles, and group management (add to/remove from groups, create new groups).
- **Group filter** — a dropdown on the Shows and Movies pages lists **non-empty** groups (with their show/movie count) and filters the listing to a single group; a `🗑 Delete empty groups (N)` option in the same dropdown removes empty groups. Groups are created and assigned from the show/movie detail pages (where empty groups still appear so they can be populated).
- **Filter summary banner** — a red banner above the listing shows the currently active filters (group, status, search, date, aired, rating, sort) and the current result count, e.g. `Filter: Group: Harlan Coben (4) · Partial (1)`.
- **Overview popovers** — click the ⓘ icon to read a show/movie/episode overview without cluttering the screen.
- **External links** — to TheTVDB (series), TMDB (movie), and IMDb.
- **Configurable date/time format** — a flag button in the header opens a picker to switch between Default, US, UK, and ISO formats; the choice is remembered in the browser.
- **Configurable content width** — a header toggle switches the layout width between Normal (960px), Wide (1400px), and Full (100%); remembered in the browser.
- **Back to top** — a floating button appears when you scroll down and returns you to the top.
- **Persistent UI state** — filter/search/view selections are remembered in the browser.

---

## How it works

1. **Scan** walks the configured media roots and builds a list of shows/movies, seasons, and episodes from the folder/file structure (using `.nfo` files where available).
2. **Enrich** matches each item against TheTVDB (TV) or TMDB (movies) and fetches metadata + artwork.
3. **Persist** upserts everything into SQLite and downloads artwork into a local image cache.
4. **Serve** exposes a FastAPI backend and a Jinja2/vanilla-JS web UI at `http://localhost:8000`.

Scans are **incremental**: items that already have their metadata and whose seasons/episodes are already in the database are **skipped** on subsequent scans (the API is only hit for new or changed items). The first scan is the slow one; later scans are much faster.

The scan is triggered from the **🔍 Scan** button (scans TV then movies). After a scan, the missing-episode check runs automatically for any **newly-created or updated** shows; the **⚠️ Check Missing** button re-checks the entire TV library against TheTVDB for missing seasons/episodes (including ended shows).

---

## Prerequisites

- **Docker** and **Docker Compose** (or Dockge).
- A **TheTVDB API key** — [subscribe](https://www.thetvdb.com/subscribe) (TheTVDB v4 requires a paid subscription for API access), then generate a key at [your dashboard](https://www.thetvdb.com/dashboard/account/apikey).
- A **TMDB API key** — free at [themoviedb.org/settings/api](https://www.themoviedb.org/settings/api).
- Local media organised as described below.

---

## Media organisation

```
TV:
  /media/tv/                          Movies:
    Show Name/                          /media/movies/
      Season 01/                          Movie Name (2023)/
        S01E01 - Episode.mkv                Movie Name (2023).mkv
        S01E02 - Episode.mkv              Another Movie/
      Season 02/                            Another Movie.mp4
        S01E01 - Episode.mkv
```

- TV shows are expected in a `Show Name/Season NN/` structure.
- Movies are expected in a `Movie Name (Year)/` folder (or directly as files).

> **Tip — most compatible media format:** for the smoothest experience (including the Files-page video preview), prefer **H.264 video + AAC audio in an MP4 container**. `.mp4` with H.264/AAC plays in every browser; `.mkv` with AC3/E-AC3 audio will show picture but no sound in browsers, and HEVC/H.265 video is not universally supported. Kodi/Plex/Emby handle all of these fine — the browser is the picky one.

---

## Environment variables

All settings are read from the `.env` file. Values marked **"set by compose"** are overridden inside `docker-compose.yml` and do not need to be changed.

| Variable | Required | Default | Description |
|---|---|---|---|
| `TVDB_API_KEY` | Yes | — | TheTVDB v4 API key |
| `TVDB_PIN` | No | — | Optional TheTVDB subscriber PIN |
| `TMDB_API_KEY` | Yes | — | TMDB API key (movie metadata) |
| `MEDIA_HOST_TV_PATH` | Yes (Docker) | `/media/tv` | **Host** path to your TV library (mounted into the container) |
| `MEDIA_HOST_MOVIES_PATH` | Yes (Docker) | `/media/movies` | **Host** path to your movie library (mounted into the container) |
| `TV_BACKUP_HOST_PATH` | No (Docker) | `/mnt/backup-tv` | **Host** path to the TV backup drive (mounted at `/mnt/backup-tv`) |
| `MOVIE_BACKUP_HOST_PATH` | No (Docker) | `/mnt/backup-movies` | **Host** path to the movie backup drive (mounted at `/mnt/backup-movies`) |
| `DOCKGE_BACKUP_HOST_PATH` | No (Docker) | `/mnt/backup-dockge` | **Host** path to the Dockge backup drive (mounted at `/mnt/backup-dockge`) |
| `EXTRA_DRIVES_HOST_PATH` | No (Docker) | `/mnt/extra-drives` | **Host** parent directory whose subdirectories are each an extra backup drive (mounted at `/mnt/extra-drives`) |
| `DOCKGE_STACKS_HOST_PATH` | No (Docker) | `/opt/stacks` | **Host** path to Dockge stacks (mounted read-only at `/mnt/dockge-stacks`) |
| `DOCKGE_CONFIG_HOST_PATH` | No (Docker) | `/opt/dockge` | **Host** path to Dockge config (mounted read-only at `/mnt/dockge-config`) |
| `MEDIA_ROOT` | No | `/media/tv` | **Container** path to TV media (set by compose) |
| `MEDIA_ROOT_MOVIES` | No | `/media/movies` | **Container** path to movie media (set by compose) |
| `DATABASE_URL` | No | `sqlite+aiosqlite:///./data/tvtrac.db` | SQLAlchemy database URL |
| `IMAGE_DIR` | No | `./data/images` | Local artwork cache directory |
| `APP_HOST` | No | `0.0.0.0` | Bind address |
| `APP_PORT` | No | `8000` | Bind port |
| `LOG_LEVEL` | No | `INFO` | Log verbosity: `DEBUG`, `INFO`, `WARNING`, `ERROR` |
| `SKIP_RELEASE_FOLDERS` | No | `true` | Skip scene/release-named download folders (and movie folders with no video) during scanning |
| `VLC_PORT` | No | `5800` | **Host** port for the companion VLC web player (the `vlc` service) |
| `VLC_PASSWORD` | No | `tvtrac` | Password for VLC's internal HTTP control interface (must match `vlc/startapp.sh`) |

> **Permissions for folder renaming:** `docker-compose.yml` mounts the media libraries read-write and runs the container as `user: "1000:1000"` so the **Fix Titles** feature can rename folders. Make sure this UID/GID matches the owner of your media directories (run `id` on the host). If your media is owned by a different user, change the `user:` line to match, and ensure the `data/` folder is writable by that user (`sudo chown -R <uid>:<gid> data/`).

> **Note:** `MEDIA_HOST_TV_PATH` and `MEDIA_HOST_MOVIES_PATH` are used only by Docker Compose for the volume mounts. Inside the container the media is always at `/media/tv` and `/media/movies` (see `MEDIA_ROOT` / `MEDIA_ROOT_MOVIES`).

> **File transfer permissions:** the media libraries act as the **source** drive (read-write), and the backup drives are mounted read-write; all must be writable by the container's `user: "1000:1000"` (same as **Fix Titles**). A removable backup drive that is switched off will be auto-created as an empty directory — the Files page warns when it is empty/not mounted, and `sudo chown -R <uid>:<gid>` the mount points if you get permission errors.

---

## Quick start — Docker

```bash
git clone https://github.com/paeon/tv-trac.git
cd tv-trac
cp .env.example .env
nano .env     # add your API keys and host media paths
docker compose up -d --build
```

Open `http://localhost:8000`, then click **🔍 Scan**. The companion VLC web player is at `http://localhost:5800` (see [Video playback (VLC)](#video-playback-vlc)).

### `.env` example

```env
# TheTVDB API credentials
TVDB_API_KEY=your_tvdb_api_key_here
TVDB_PIN=

# TMDB API key for movie metadata
TMDB_API_KEY=your_tmdb_api_key_here

# Host paths to your media (mounted inside the container at /media/tv and /media/movies)
# These double as the file-transfer SOURCE drives (TV / Movies).
MEDIA_HOST_TV_PATH=/home/tony/server
MEDIA_HOST_MOVIES_PATH=/home/tony/server/movies

# Backup drives (one per destination, mounted at /mnt/backup-*)
TV_BACKUP_HOST_PATH=/mnt/backup-tv
MOVIE_BACKUP_HOST_PATH=/mnt/backup-movies
DOCKGE_BACKUP_HOST_PATH=/mnt/backup-dockge

# Extra backup drives: a parent dir whose subdirs are each a drive (auto-discovered)
EXTRA_DRIVES_HOST_PATH=/media/tony

# Dockge backup: host paths to back up (read-only in the container)
DOCKGE_STACKS_HOST_PATH=/opt/stacks
DOCKGE_CONFIG_HOST_PATH=/opt/dockge

# Inside the container — docker-compose sets these automatically
MEDIA_ROOT=/media/tv
MEDIA_ROOT_MOVIES=/media/movies

# Database (SQLite by default)
DATABASE_URL=sqlite+aiosqlite:///./data/tvtrac.db

# Optional local artwork cache location
IMAGE_DIR=./data/images

# Application settings
APP_HOST=0.0.0.0
APP_PORT=8000

# Logging verbosity (DEBUG, INFO, WARNING, ERROR)
LOG_LEVEL=INFO
```

---

## Setup — Dockge

Dockge stores its own data under `/opt/dockge` and each stack under `/opt/stacks/<stack-name>`. TV-Trac will live in `/opt/stacks/tv-trac`.

### 1. Get the files into the stacks directory

Clone the repository (recommended — makes updating via `git pull` easy):

```bash
cd /opt/stacks
sudo git clone https://github.com/paeon/tv-trac.git
cd tv-trac
```

> Cloning into `/opt/stacks` normally needs `sudo`. Root-owned source files are fine — the container only needs write access to `data/` and (for **Fix Titles**) your media paths, which you set up in step 4.

> Not using git? Download and extract a release into `/opt/stacks/tv-trac` instead — the remaining steps are identical.

### 2. Create and edit the environment file

```bash
sudo cp .env.example .env
sudo nano .env
```

Set at minimum:

- `TVDB_API_KEY` and `TMDB_API_KEY`
- `MEDIA_HOST_TV_PATH` — **host** path to your TV library (e.g. `/home/tony/server`)
- `MEDIA_HOST_MOVIES_PATH` — **host** path to your movie library

### 3. Make the compose file visible to Dockge

Dockge only recognises a file named `compose.yaml` (or `compose.yml`). The repo ships `docker-compose.yml`, so create a symlink:

```bash
ln -s docker-compose.yml compose.yaml
```

### 4. Set directory permissions

The container runs as `user: "1000:1000"` and bind-mounts three host paths. If the ownership doesn't match, you'll get errors like `[Errno 30] Read-only file system` or `Permission denied` when scanning or writing the database.

First, find your UID/GID on the host:

```bash
id
```

Then `chown` each path to that UID/GID (shown below as `1000:1000` — change it to match your `id`, **or** change the `user:` line in `docker-compose.yml` to your UID/GID instead):

```bash
# The app's data directory (database + cached artwork) — must be WRITABLE
sudo mkdir -p data
sudo chown -R 1000:1000 data/

# Your TV library — read access is enough to scan; write is also required
# for the "Fix Titles" (rename folders) feature
sudo chown -R 1000:1000 /home/tony/server

# Your movie library
sudo chown -R 1000:1000 /home/tony/server/movies
```

> Replace `/home/tony/server` and `/home/tony/server/movies` with your actual `MEDIA_HOST_TV_PATH` and `MEDIA_HOST_MOVIES_PATH` from `.env`.

### 5. Build and start

In the Dockge UI, open the `tv-trac` stack and click **Start** — this runs `docker compose up -d`, building the image from the `Dockerfile` on first run. To force a rebuild after updating the code, use the command line:

```bash
cd /opt/stacks/tv-trac
sudo docker compose up -d --build
```

Then open `http://<host-ip>:8000` and click **🔍 Scan**.

### Troubleshooting (Dockge)

| Symptom | Check / fix |
|---|---|
| Scan fails with `Read-only file system` or `Permission denied` | The bind-mounted paths aren't writable by the container's `1000:1000` user — re-run step 4. |
| Database / artwork isn't being saved | Ensure `data/` is owned by `1000:1000`: `sudo chown -R 1000:1000 /opt/stacks/tv-trac/data`. |
| Scan finds nothing / empty library | Confirm `MEDIA_HOST_TV_PATH` and `MEDIA_HOST_MOVIES_PATH` point to the **host** paths, and check what the container sees: `docker compose exec tvtrac ls -la /media/tv`. |
| Dockge can't see the stack's compose file | Make sure the `compose.yaml` symlink from step 3 exists and points at `docker-compose.yml`. |
| Wrong UID/GID inside the container | Run `docker compose exec tvtrac id` — it should print `uid=1000 gid=1000`. If your media is owned by a different user, edit the `user:` line in `docker-compose.yml` and re-deploy. |

---

## Using the app

| Page | What you can do |
|---|---|
| **Shows** | Search, filter, sort, switch grid/list, mark watched status, add notes, rate, watchlist, hide/unhide, mark ended, open the detail page |
| **Movies** | Same as shows, but for movies |
| **Recently Aired Episodes** | Toggle between Recently Aired (default) and Recently Added, filter by "added in" date range, set the list depth (last N), search, sort, hide watched, paginate, and jump to a show/season/episode |
| **Files** | Browse any two drives, multi-select files/folders, copy/move, rename, create folders, delete, play videos in VLC, and snapshot the Dockge stacks + config — all with live progress and cancel |
| **Show detail** | Poster, overview, IMDb/TVDB links, notes, rating, watchlist/hide/ended/backed-up toggles, first-aired + last-aired/ended + added dates, collapsible seasons, per-episode watched + calendar dates, groups |
| **Movie detail** | Poster, overview, IMDb/TMDB links, notes, rating, watchlist/hide/backed-up toggles, released + added dates, watched + calendar date, groups |

**Common actions:**

- **Scan** — the `🔍 Scan` button in the header scans TV shows then movies, with a live "Scanning shows… / Scanning movies…" status, an elapsed timer, and a **Cancel scan** button. The button is disabled while scanning, and the status filter resets to All. The page header switches to "Scanning shows and movies…" during the scan and is restored on refresh.
- **Check Missing** — the `⚠️ Check Missing` button re-checks TV shows against TheTVDB (with an elapsed timer), flags missing seasons/episodes, and persists the results. It also backfills the `ended` flag and `last_aired` date from TheTVDB.
- **Mark watched** — click an episode/movie watched badge; use the calendar link to set a custom date.
- **Change date/time format** — click the flag button in the header to switch between Default, US, UK, and ISO formats.
- **Change content width** — click the `← 960px →` button in the header to cycle between Normal, Wide, and Full widths.
- **Hide a show/movie** — from its detail page ("Hide from listings"). Hidden items still appear when searching under **All**, labelled `hidden`, and can be unhidden from there or the detail page.
- **Hide a group** — choose "👁 Manage groups…" from the group filter dropdown (or use the **Hide/Show** button on a group chip on the detail page). Hiding a group removes it from the filter dropdown **and** hides its member shows/movies from the main grid/list — they still show up when searched (labelled `hidden`).
- **Mark as backed up** — on a show detail page, toggle "💾 Mark as backed up" after moving its files to a backup drive; it adds the show to the **Backed Up** group and opens the Files page with the show's folder pre-checked, ready to copy/move. Un-marking removes it from the group.
- **Backup / move / organise files** — open the **📁 Files** page to copy or move files between any two drives (multi-select supported), rename files/folders, create new folders, delete, and play videos in VLC; click "🗄 Backup Dockge" to snapshot the Dockge stacks + config into a timestamped folder.
- **Play a video in VLC** — click the **▶ VLC** button next to a video file; VLC (a companion container) opens it in a new tab already playing. Click the player once to allow audio (browser autoplay policy).

---

## Video playback (VLC)

The Files page includes a **▶ VLC** button next to video files. It tells a companion [jlesage/vlc](https://github.com/jlesage/docker-vlc) container to play the file and opens its web player, so **any codec plays** (HEVC, AC3/E-AC3/DTS, etc.) even when the browser can't decode it natively.

- The VLC web player runs at `http://<host>:5800` (published by the `vlc` service).
- The player opens in a new tab. **Audio stays muted until you click the player once** — this is the browser's autoplay policy (a new tab can't start audio without a user interaction). Click anywhere on the player to unmute, or set the site's **Sound → Allow** permission in your browser to skip the click.
- **Screen sleep:** the video is decoded and rendered on the server (the Pi), so the server itself shouldn't sleep. If your *viewing* computer (desktop/laptop) goes to sleep mid-playback, use a browser extension such as **"Keep Awake"** (Chrome/Brave/Firefox) to keep the screen on while media is playing — TV-Trac can't request a wake lock for the separate VLC tab.

> The VLC container is a small custom image (`vlc/Dockerfile`) built on top of `jlesage/vlc` to enable VLC's HTTP control interface (used for auto-play). Its runtime data lives in the gitignored `vlc-config/` directory.

---

## Data & storage

- **Database** — a single SQLite file at `data/tvtrac.db` (persisted via the `./data:/app/data` volume).
- **Artwork** — downloaded to `data/images/{show|movie|season|episode}/` and served by the app under `/images/...`.

The data model:

| Table | Key fields |
|---|---|
| `shows` | `title`, `tvdb_id`, `tvdb_slug`, `overview`, `poster_path`, `first_aired`, `last_aired`, `notes`, `imdb_id`, `genres`, `network`, `country`, `language`, `status`, `missing_count`, `missing_details`, `missing_season_count`, `ended`, `hidden`, `watchlist`, `backed_up`, `rating`, `part_watched`, `deleted`, `created_at`, `updated_at` |
| `seasons` | `show_id`, `season_number`, `poster_path`, `part_watched`, `created_at` |
| `episodes` | `season_id`, `episode_number`, `title`, `overview`, `air_date`, `runtime`, `watched`, `watched_at`, `file_path`, `image_path`, `created_at` |
| `movies` | `title`, `tmdb_id`, `overview`, `poster_path`, `first_aired`, `runtime`, `notes`, `imdb_id`, `genres`, `studio`, `country`, `language`, `hidden`, `watchlist`, `backed_up`, `rating`, `watched`, `watched_at`, `file_path`, `deleted`, `created_at`, `updated_at` |
| `groups` | `id`, `name` (unique), `created_at`, `kind` (`manual`/`smart`), `smart_field`, `smart_value` |
| `show_groups` | `show_id`, `group_id` (join table) |
| `movie_groups` | `movie_id`, `group_id` (join table) |

> **Schema changes:** the app uses `create_all` plus a small startup migration that applies *additive* column changes automatically (e.g. `episodes.created_at`) without touching your data. Destructive changes still require a wipe and rescan: `docker compose down && rm -rf data/ && docker compose up -d --build`, then scan again.

---

## Backup & restore

The entire state is the SQLite database (and optionally the cached images). To back up:

```bash
# Simple file copy
cp data/tvtrac.db data/tvtrac.db.bak

# Daily cron example (Dockge path)
0 3 * * * cp /opt/stacks/tv-trac/data/tvtrac.db /opt/stacks/tv-trac/data/tvtrac.db.$(date +\%Y\%m\%d)
```

To restore, stop the container, replace `data/tvtrac.db`, and start again:

```bash
docker compose down
cp data/tvtrac.db.bak data/tvtrac.db
docker compose up -d
```

---

## Backing up to a Kodi/SMB share

The Files page can copy/move to any drive you mount on the host, including SMB/CIFS shares (e.g. a Kodi box). The recommended approach is to mount the share on the **host** and point an `.env` path at it — do **not** run an SMB client inside the container.

1. Install the client and create a credentials file:

   ```bash
   sudo apt install -y cifs-utils
   sudo tee /root/.smbcredentials >/dev/null <<'EOF'
   username=YOUR_SMB_USER
   password=YOUR_SMB_PASSWORD
   EOF
   sudo chmod 600 /root/.smbcredentials
   ```

2. Create mount points and add to `/etc/fstab` (use the IP, not the mDNS `.local` name, to avoid boot-time resolution issues):

   ```bash
   sudo mkdir -p /media/tony/koditv /media/tony/kodimovies
   sudo nano /etc/fstab
   ```

   ```
   //192.168.0.57/koditv      /media/tony/koditv      cifs  credentials=/root/.smbcredentials,uid=1000,gid=1000,iocharset=utf8,vers=3.0,nofail,x-systemd.automount,_netdev  0 0
   //192.168.0.57/kodimovies   /media/tony/kodimovies   cifs  credentials=/root/.smbcredentials,uid=1000,gid=1000,iocharset=utf8,vers=3.0,nofail,x-systemd.automount,_netdev  0 0
   ```

3. Mount and verify:

   ```bash
   sudo systemctl daemon-reload
   sudo mount -a
   ls -la /media/tony/koditv
   ```

   If mounting fails with `Operation not supported`, test the share with `smbclient -L //192.168.0.57 -U YOUR_SMB_USER` to confirm the share name and protocol, and check that the password in `/root/.smbcredentials` is the **SMB** user's password (not the Pi login password).

4. Point the app at the shares. If `/media/tony` is set as `EXTRA_DRIVES_HOST_PATH`, the shares are auto-discovered as `koditv` / `kodimovies`; otherwise assign them directly:

   ```env
   EXTRA_DRIVES_HOST_PATH=/media/tony
   # or:
   # TV_BACKUP_HOST_PATH=/media/tony/koditv
   # MOVIE_BACKUP_HOST_PATH=/media/tony/kodimovies
   ```

   ```bash
   docker compose down && docker compose up -d --build --force-recreate
   ```

> `nofail` keeps the Pi booting cleanly when the SMB host is off; `x-systemd.automount` mounts the share lazily on first access. The Files page reports the share as `mounted` or `not mounted`.

---

## Bringing drives online (helper script)

Because the Pi boots cleanly with drives switched off (`nofail`), a removable drive that's powered on **after** boot needs two things: the host must mount it (`sudo mount -a`) **and** the container must be recreated so its bind mounts see it. The helper script `scripts/bring-up.sh` does both in one step.

1. Edit the `MOUNTS` array (and `STACK_DIR`) at the top of `scripts/bring-up.sh` to match your drives.
2. Run it after powering on your drives:

   ```bash
   chmod +x scripts/bring-up.sh
   ./scripts/bring-up.sh
   ```

It runs `sudo mount -a`, reports which drives are mounted/missing, recreates the container (`docker compose up -d --force-recreate`), waits for the app, and prints the Files-page drive status.

> **Why `--force-recreate`?** Docker bind mounts are captured at container start. If a drive wasn't mounted then, the container keeps seeing an empty directory until it's recreated. Rebuilding (`--build`) is only needed after a code update (`git pull`); remounting drives only needs `--force-recreate`.

---

## Updating

TV-Trac's code is copied into the image at **build time** (`COPY app/ ./app/` in the `Dockerfile`), so `git pull` only updates the files on disk — the running container keeps the old image until it's rebuilt. Restarting or recreating the container **without `--build` will still run the old code**.

```bash
cd /opt/stacks/tv-trac        # or wherever you cloned it
git pull
docker compose up -d --build
```

> **Dockge:** its **Update/Deploy** button doesn't reliably force a rebuild for `build:`-based stacks. Run the command above from a terminal (or Dockge's console) to be sure the new code is picked up.

### Confirm you're on the latest build

Check the image's build time — it should be newer than your `git pull`:

```bash
docker images tv-trac-tvtrac --format 'built {{.CreatedAt}}'
```

If the timestamp predates your pull, the image wasn't rebuilt — rerun `docker compose up -d --build`.

> If you cloned into a differently-named folder, the image name follows the pattern `<folder>-tvtrac`; `docker compose images` shows the exact name.

Your data survives rebuilds: the SQLite database and cached artwork live in the bind-mounted `./data` directory, and additive schema changes are applied automatically at startup.

If a release changes the schema in a non-additive way (noted in the changelog/commit), wipe and rescan:

```bash
docker compose down
rm -rf data/
docker compose up -d --build
# then scan from the UI
```

---

## Logging

Logs go to the container's stdout/stderr — view them with `docker compose logs -f tvtrac`.

The default level (`INFO`) shows scan progress and any warnings/errors, including connection failures, timeouts, and HTTP 4xx/5xx responses (e.g. API rate-limiting/`429`). For full detail — every API request and rate-limit throttling — set `LOG_LEVEL=DEBUG` in `.env` and restart.

```bash
docker compose logs -f tvtrac
```

---

## API endpoints

### Shows

| Method | Path | Description |
|---|---|---|
| `GET` | `/api/shows` | List shows (`?include_hidden=true`, `?include_deleted=true`) |
| `GET` | `/api/shows/{id}` | Show with nested seasons + episodes |
| `POST` | `/api/shows` | Create a show |
| `DELETE` | `/api/shows/{id}` | Delete a show |
| `PATCH` | `/api/shows/{id}/notes?notes=...` | Set/clear notes |
| `PATCH` | `/api/shows/{id}/imdb?imdb_id=...` | Set/clear IMDb ID |
| `PATCH` | `/api/shows/{id}/hidden?hidden=true` | Hide/unhide |
| `PATCH` | `/api/shows/{id}/ended?ended=true` | Mark as ended/ongoing |
| `PATCH` | `/api/shows/{id}/backed_up?backed_up=true` | Mark as backed up (files on backup drive) |
| `PATCH` | `/api/shows/{id}/watchlist?watchlist=true` | Add/remove from watchlist |
| `PATCH` | `/api/shows/{id}/rating?rating=3` | Set 0–5 rating |
| `POST` | `/api/shows/{id}/groups/{group_id}` | Add show to a group |
| `DELETE` | `/api/shows/{id}/groups/{group_id}` | Remove show from a group |
| `PATCH` | `/api/shows/episodes/{id}/watch?watched=true&watched_at=YYYY-MM-DD` | Toggle episode watched (optional custom date) |

### Movies

| Method | Path | Description |
|---|---|---|
| `GET` | `/api/movies` | List movies (`?include_deleted=true`) |
| `GET` | `/api/movies/{id}` | Movie details |
| `PATCH` | `/api/movies/{id}/watch?watched=true&watched_at=YYYY-MM-DD` | Toggle movie watched |
| `PATCH` | `/api/movies/{id}/notes?notes=...` | Set/clear notes |
| `PATCH` | `/api/movies/{id}/imdb?imdb_id=...` | Set/clear IMDb ID |
| `PATCH` | `/api/movies/{id}/hidden?hidden=true` | Hide/unhide |
| `PATCH` | `/api/movies/{id}/watchlist?watchlist=true` | Add/remove from watchlist |
| `PATCH` | `/api/movies/{id}/backed_up?backed_up=true` | Mark as backed up (files on backup drive) |
| `PATCH` | `/api/movies/{id}/rating?rating=3` | Set 0–5 rating |
| `POST` | `/api/movies/{id}/groups/{group_id}` | Add movie to a group |
| `DELETE` | `/api/movies/{id}/groups/{group_id}` | Remove movie from a group |
| `POST` | `/api/movies/scan` | Scan movies only |

### Groups

| Method | Path | Description |
|---|---|---|
| `GET` | `/api/groups` | List groups (with `show_count` / `movie_count`) |
| `POST` | `/api/groups` | Create a manual group (`{"name": "..."}`) or smart group (`{"kind": "smart", "smart_field": "genre", "smart_value": "Drama"}`); 409 on duplicate |
| `DELETE` | `/api/groups/{id}` | Delete a group (smart groups always deletable; manual groups must be empty) |
| `PATCH` | `/api/groups/{id}/hidden?hidden=true` | Hide/show a group from the filter dropdown (members stay searchable) |
| `GET` | `/api/groups/field-values?type=show\|movie&field=...` | Distinct values for a smart-group field across the library |

### Scan & episodes

| Method | Path | Description |
|---|---|---|
| `POST` | `/api/scan` | Scan TV (`?persist=false` for dry-run) |
| `GET` | `/api/scan/progress` | Live scan progress (polled by the UI): `{active, phase, total, done, current}` |
| `POST` | `/api/scan/cancel` | Request cooperative cancellation of the in-flight scan/check |
| `GET` | `/api/scan/check-missing?store=true` | Check TV for missing seasons/episodes |
| `GET` | `/api/episodes/recent?limit=50&order=desc&exclude_watched=false` | Recently aired episodes |

### Titles (rename folders)

| Method | Path | Description |
|---|---|---|
| `GET` | `/api/titles/check` | Dry-run: list show/movie folders missing their year |
| `POST` | `/api/titles/rename` | Rename those folders on disk and update stored paths |

### Files (transfer between drives)

| Method | Path | Description |
|---|---|---|
| `GET` | `/api/files/roots` | Source (TV/Movies) + backup roots + auto-discovered extra drives, with mount status (`exists`, `mounted`, `empty`) |
| `GET` | `/api/files/list?root=src-tv\|src-movies\|tv\|movies\|dockge\|<drive>&path=...` | List a directory within a root (dirs + files, breadcrumb); `<drive>` is an extra-drive folder name |
| `GET` | `/api/files/stream?root=...&path=...` | Stream a media file with HTTP range support for in-browser playback |
| `GET` | `/api/files/progress` | Live transfer progress (files/bytes done) |
| `POST` | `/api/files/cancel` | Cancel an in-flight transfer |
| `DELETE` | `/api/files/delete?root=...&path=...` | Delete a file or directory within a root |
| `POST` | `/api/files/rename?root=...&path=...&new_name=...` | Rename a file or directory within a root |
| `POST` | `/api/files/mkdir?root=...&path=...&name=...` | Create a new directory within a root |
| `POST` | `/api/files/copy?src_root=<root>&src_path=...&dst_root=<root>&dst_path=...` | Copy (backup) a file/folder between any two roots |
| `POST` | `/api/files/move?src_root=<root>&src_path=...&dst_root=<root>&dst_path=...` | Move (cut/paste) a file/folder between any two roots |
| `POST` | `/api/files/transfer` | Batch copy/move multiple `src_paths` in one operation (JSON body: `{src_root, src_paths[], dst_root, dst_path, move}`) |
| `POST` | `/api/files/backup-dockge` | Snapshot Dockge stacks + config into a timestamped folder on the Dockge backup drive |

### TheTVDB debug

| Method | Path | Description |
|---|---|---|
| `GET` | `/api/tvdb/search?q=...` | Search TheTVDB |
| `GET` | `/api/tvdb/shows/{tvdb_id}` | Raw TheTVDB show |
| `GET` | `/api/tvdb/debug/{tvdb_id}` | Debug TVDB response |
| `GET` | `/api/tvdb/debug-movie/{tvdb_id}` | Debug raw movie response |

### Web pages

| Path | Description |
|---|---|
| `/` | Shows / movies / recent-episodes tabs |
| `/show/{id}` | Show detail page |
| `/movie/{id}` | Movie detail page |
| `/recent-episodes` | Recently aired episodes |
| `/files` | File transfer (copy/move between source and backup drives) |

---

## Tech stack

- **Python 3.12** + **FastAPI**
- **SQLAlchemy 2.0** + **aiosqlite** (SQLite)
- **httpx** — async TheTVDB v4 and TMDB v3 clients (rate-limited)
- **Jinja2** + vanilla JavaScript (no front-end build step)
- **Docker** (single `python:3.12-slim` container)

---

## Attribution & license

- TV metadata and artwork provided by [TheTVDB](https://thetvdb.com) — the footer links back for attribution.
- Movie metadata and artwork provided by [TMDB](https://www.themoviedb.org) — also linked in the footer.

Licensed under the **MIT License**.
