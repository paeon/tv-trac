from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    # TheTVDB
    tvdb_api_key: str = ""
    tvdb_pin: str = ""

    # TMDB (for movies)
    tmdb_api_key: str = ""

    # Media
    media_root: str = "/media/tv"
    media_root_movies: str = "/media/movies"

    # File transfer roots (container paths, mounted via docker-compose).
    # Sources reuse the media mounts; backups are separate drives.
    tv_backup_root: str = "/mnt/backup-tv"
    movies_backup_root: str = "/mnt/backup-movies"
    dockge_backup_root: str = "/mnt/backup-dockge"

    # Extra backup drives: a parent directory whose immediate subdirectories
    # are each treated as a separate, auto-discovered backup drive (labelled by
    # directory name).
    extra_drives_root: str = "/mnt/extra-drives"

    # Dockge backup sources (container paths, mounted via docker-compose)
    dockge_stacks_root: str = "/mnt/dockge-stacks"
    dockge_config_root: str = "/mnt/dockge-config"

    # Scanner behaviour
    skip_release_folders: bool = True

    # Database
    database_url: str = "sqlite+aiosqlite:///./data/tvtrac.db"

    # Local image cache
    image_dir: str = "./data/images"

    # App
    app_host: str = "0.0.0.0"
    app_port: int = 8000

    # VLC web player (jlesage/vlc) — used as an alternative player for formats
    # the browser can't decode natively.
    vlc_port: int = 5800
    # Internal HTTP remote-control interface (used by the backend to auto-play).
    vlc_http_url: str = "http://vlc:8080"
    vlc_password: str = "tvtrac"

    # Logging
    log_level: str = "INFO"


settings = Settings()
