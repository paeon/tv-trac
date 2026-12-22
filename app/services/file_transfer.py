"""
File transfer between a source drive and multiple backup drives.

The app can browse directories within two media source roots (TV, Movies) and
three named backup roots (TV, Movies, Dockge), run copy (backup) or move
(cut/paste) operations in the background, delete files/directories, and
snapshot the Dockge stacks + config into a timestamped folder. Because file
I/O can block the event loop, the actual copy runs in a daemon thread and the
endpoints poll a small in-memory progress store.
"""

from __future__ import annotations

import logging
import os
import shutil
import threading
from datetime import datetime
from pathlib import Path

from app.config import settings

logger = logging.getLogger(__name__)

DOCKGE_STACKS_ROOT = Path(settings.dockge_stacks_root).resolve()
DOCKGE_CONFIG_ROOT = Path(settings.dockge_config_root).resolve()

# Source roots reuse the media library mounts (already writable by UID 1000).
SOURCE_ROOTS = {
    "src-tv": Path(settings.media_root).resolve(),
    "src-movies": Path(settings.media_root_movies).resolve(),
}

SOURCE_LABELS = {"src-tv": "TV library", "src-movies": "Movie library"}

# Named backup destinations with dedicated behaviour (defaults + Dockge button).
BACKUP_ROOTS = {
    "tv": Path(settings.tv_backup_root).resolve(),
    "movies": Path(settings.movies_backup_root).resolve(),
    "dockge": Path(settings.dockge_backup_root).resolve(),
}

BACKUP_LABELS = {
    "tv": "TV backup",
    "movies": "Movie backup",
    "dockge": "Dockge backup",
}

# Extra backup drives: each immediate subdirectory of this parent is one drive.
EXTRA_DRIVES_ROOT = Path(settings.extra_drives_root).resolve()

_lock = threading.Lock()
_state: dict = {
    "active": False,
    "operation": "",  # "copy" | "move" | "backup"
    "status": "idle",  # "idle" | "running" | "done" | "cancelled" | "error"
    "total_files": 0,
    "done_files": 0,
    "total_bytes": 0,
    "done_bytes": 0,
    "current": "",
}
_cancel = False


class TransferCancelled(Exception):
    """Raised inside a copy loop to abort the transfer."""


def _root_for(key: str) -> Path:
    if key in SOURCE_ROOTS:
        return SOURCE_ROOTS[key]
    if key in BACKUP_ROOTS:
        return BACKUP_ROOTS[key]
    # Extra backup drives are immediate subdirectories of the parent.
    candidate = (EXTRA_DRIVES_ROOT / key).resolve()
    if candidate.parent == EXTRA_DRIVES_ROOT and key not in ("", ".", ".."):
        return candidate
    raise ValueError(f"Unknown root: {key}")


def _resolve(root: Path, relpath: str) -> Path:
    """Resolve a relative path against a root, refusing to escape the root."""
    rel = (relpath or "").lstrip("/")
    p = (root / rel).resolve()
    if p != root and not p.is_relative_to(root):
        raise ValueError("Path is outside the allowed root")
    return p


def resolve_path(root_key: str, relpath: str) -> Path:
    """Resolve a root + relative path to an absolute path (used for streaming)."""
    return _resolve(_root_for(root_key), relpath)


# Reference filesystem device: /app/data is bind-mounted from the host's root
# filesystem, so a root whose device differs lives on a separate (external) drive.
_DATA_DEV = None
try:
    _DATA_DEV = os.stat("/app/data").st_dev
except OSError:
    pass


def _is_separate_fs(path: Path) -> bool:
    """True if `path` is on a different filesystem than the app data dir.

    This distinguishes a genuinely-mounted external drive from the empty
    directory Docker auto-creates when the drive isn't present.
    """
    if _DATA_DEV is None:
        return False
    try:
        return os.stat(str(path)).st_dev != _DATA_DEV
    except OSError:
        return False


def _disk_usage(path: Path) -> dict | None:
    """Return total/used/free bytes for the filesystem containing `path`."""
    try:
        u = shutil.disk_usage(str(path))
        return {"total": u.total, "used": u.used, "free": u.free}
    except OSError:
        return None


def roots_status() -> dict:
    """Report whether each configured root is present, mounted, and non-empty.

    Sources are bind-mounted media libraries (always present when the container
    runs), while backups live on separate external drives that may be switched
    off. For backups, an auto-created empty directory on the app's own
    filesystem indicates the drive is not actually mounted.
    """

    def check(root: Path, *, separate_fs: bool) -> dict:
        exists = root.is_dir()
        empty = True
        if exists:
            try:
                empty = not any(root.iterdir())
            except OSError:
                empty = True
        mounted = exists and (not separate_fs or _is_separate_fs(root))
        return {
            "root": str(root),
            "exists": exists,
            "mounted": mounted,
            "empty": empty,
            "usage": _disk_usage(root) if mounted else None,
        }

    sources = {
        key: {**check(root, separate_fs=False), "label": SOURCE_LABELS[key]}
        for key, root in SOURCE_ROOTS.items()
    }
    backups = {
        key: {**check(root, separate_fs=True), "label": BACKUP_LABELS[key]}
        for key, root in BACKUP_ROOTS.items()
    }
    return {"sources": sources, "backups": backups, "drives": _extra_drives()}


def _extra_drives() -> list[dict]:
    """Enumerate the extra backup drives (immediate subdirectories of the
    parent). Each is labelled by its directory name and points at the drive
    root. A drive on a separate filesystem is considered mounted; a plain
    empty directory on the parent's filesystem means the drive is switched off.
    """
    if not EXTRA_DRIVES_ROOT.is_dir():
        return []
    drives: list[dict] = []
    for child in sorted(EXTRA_DRIVES_ROOT.iterdir(), key=lambda c: c.name.lower()):
        if not child.is_dir() or child.name.startswith("."):
            continue
        mounted = _is_separate_fs(child)
        drives.append(
            {
                "key": child.name,
                "label": child.name,
                "root": str(child),
                "exists": True,
                "mounted": mounted,
                "empty": _is_empty(child),
                "usage": _disk_usage(child) if mounted else None,
            }
        )
    return drives


def _is_empty(path: Path) -> bool:
    try:
        return not any(path.iterdir())
    except OSError:
        return True


def list_dir(root_key: str, relpath: str = "") -> dict:
    root = _root_for(root_key)
    p = _resolve(root, relpath)
    if not p.is_dir():
        raise FileNotFoundError("Not a directory")

    entries: list[dict] = []
    for child in sorted(p.iterdir(), key=lambda c: c.name.lower()):
        if child.is_dir():
            entries.append({"name": child.name, "type": "dir"})
        else:
            try:
                size = child.stat().st_size
            except OSError:
                size = 0
            entries.append({"name": child.name, "type": "file", "size": size})

    rel = "" if p == root else str(p.relative_to(root))
    parent_rel = None
    if rel:
        parent = str(Path(rel).parent)
        parent_rel = "" if parent == "." else parent

    return {
        "root": str(root),
        "rel": rel,
        "parent": parent_rel,
        "entries": entries,
        "usage": _disk_usage(root),
    }


def delete_path(root_key: str, relpath: str) -> dict:
    root = _root_for(root_key)
    p = _resolve(root, relpath)
    if p == root:
        raise ValueError("Cannot delete the root directory")
    if not p.exists() and not p.is_symlink():
        raise FileNotFoundError("Path not found")
    if p.is_dir() and not p.is_symlink():
        shutil.rmtree(p)
    else:
        p.unlink()
    return {"status": "deleted", "path": str(p)}


def rename_path(root_key: str, relpath: str, new_name: str) -> dict:
    root = _root_for(root_key)
    p = _resolve(root, relpath)
    if p == root:
        raise ValueError("Cannot rename the root directory")
    if not p.exists() and not p.is_symlink():
        raise FileNotFoundError("Path not found")

    new_name = (new_name or "").strip()
    if not new_name:
        raise ValueError("New name is empty")
    if "/" in new_name or "\\" in new_name or new_name in (".", ".."):
        raise ValueError("Invalid name")

    dst = p.parent / new_name
    if dst.exists():
        raise FileExistsError(f"{new_name} already exists")
    p.rename(dst)
    return {"status": "renamed", "path": str(dst)}


def make_directory(root_key: str, relpath: str, name: str) -> dict:
    root = _root_for(root_key)
    parent = _resolve(root, relpath)
    if not parent.is_dir():
        raise FileNotFoundError("Parent directory not found")

    name = (name or "").strip()
    if not name:
        raise ValueError("Folder name is empty")
    if "/" in name or "\\" in name or name in (".", ".."):
        raise ValueError("Invalid name")

    target = parent / name
    if target.exists():
        raise FileExistsError(f"{name} already exists")
    target.mkdir(parents=False)
    return {"status": "created", "path": str(target)}


def snapshot() -> dict:
    with _lock:
        return dict(_state)


def is_cancelled() -> bool:
    return _cancel


def reset_cancel() -> None:
    global _cancel
    _cancel = False


def request_cancel() -> None:
    global _cancel
    _cancel = True


def _reset_state() -> None:
    global _cancel
    _cancel = False
    _state.update(
        active=False,
        operation="",
        status="idle",
        total_files=0,
        done_files=0,
        total_bytes=0,
        done_bytes=0,
        current="",
    )


def _copy_file(src: str, dst: str) -> None:
    if is_cancelled():
        raise TransferCancelled()
    _copy_stream(src, dst)
    with _lock:
        _state["done_files"] += 1
        _state["current"] = os.path.basename(src)


def _copy_stream(src: str, dst: str) -> None:
    """Copy one file in chunks, updating byte progress per chunk so large files
    show incremental progress instead of jumping straight to 100%."""
    with open(src, "rb") as fin, open(dst, "wb") as fout:
        while True:
            if is_cancelled():
                raise TransferCancelled()
            chunk = fin.read(1024 * 1024)
            if not chunk:
                break
            fout.write(chunk)
            with _lock:
                _state["done_bytes"] += len(chunk)
    shutil.copystat(src, dst)


def _count(src: Path) -> tuple[int, int]:
    """Return (file_count, byte_count) for a file or directory tree."""
    if src.is_file():
        return 1, src.stat().st_size
    files = 0
    total_bytes = 0
    for dirpath, _dirs, filenames in os.walk(src):
        for fn in filenames:
            fp = Path(dirpath) / fn
            files += 1
            try:
                total_bytes += fp.stat().st_size
            except OSError:
                pass
    return files, total_bytes


def _transfer_one(src: Path, dst_dir: Path, move: bool) -> None:
    """Copy (and optionally move) a single file/dir into `dst_dir`."""
    final_dst = dst_dir / src.name
    try:
        if src.is_dir():
            shutil.copytree(
                src,
                final_dst,
                copy_function=_copy_file,
                dirs_exist_ok=True,
                ignore_dangling_symlinks=True,
            )
        else:
            _copy_file(str(src), str(final_dst))
        if move:
            if src.is_dir():
                shutil.rmtree(src)
            else:
                src.unlink()
    except TransferCancelled:
        try:
            if final_dst.exists():
                if final_dst.is_dir():
                    shutil.rmtree(final_dst)
                else:
                    final_dst.unlink()
        except OSError:
            logger.warning("Could not clean up partial destination %s", final_dst)
        raise


def _run(srcs: list[Path], dst_dir: Path, move: bool) -> None:
    try:
        for src in srcs:
            _transfer_one(src, dst_dir, move)
        with _lock:
            _state["status"] = "done"
    except TransferCancelled:
        with _lock:
            _state["status"] = "cancelled"
    except Exception as exc:  # surface any failure to the UI
        logger.exception("Transfer failed")
        with _lock:
            _state["status"] = "error"
            _state["current"] = str(exc)
    finally:
        with _lock:
            _state["active"] = False


def _start_transfer(
    src_root: str,
    src_paths: list[str],
    dst_root: str,
    dst_path: str,
    move: bool,
) -> dict:
    src_base = _root_for(src_root)
    dst_base = _root_for(dst_root)
    dst_dir = _resolve(dst_base, dst_path)

    if not dst_dir.is_dir():
        raise FileNotFoundError("Destination directory not found")

    srcs: list[Path] = []
    for rel in src_paths:
        src = _resolve(src_base, rel)
        if not src.exists():
            raise FileNotFoundError(f"Source not found: {rel}")
        if src == dst_dir or src in dst_dir.parents or dst_dir in src.parents:
            raise ValueError(f"Source and destination overlap: {rel}")
        if (dst_dir / src.name).exists():
            raise FileExistsError(f"{src.name} already exists in the destination")
        srcs.append(src)

    if not srcs:
        raise ValueError("No source selected")

    with _lock:
        if _state["active"]:
            raise RuntimeError("A transfer is already in progress")
        _reset_state()
        _state["active"] = True
        _state["operation"] = "move" if move else "copy"
        _state["status"] = "running"
        _state["current"] = str(srcs[0])

    total_files = 0
    total_bytes = 0
    for src in srcs:
        files, bytes_ = _count(src)
        total_files += files
        total_bytes += bytes_

    with _lock:
        _state["total_files"] = total_files
        _state["total_bytes"] = total_bytes

    threading.Thread(target=_run, args=(srcs, dst_dir, move), daemon=True).start()

    return {
        "status": "started",
        "operation": _state["operation"],
        "total_files": total_files,
        "total_bytes": total_bytes,
    }


def start_transfer(
    src_root: str,
    src_path: str,
    dst_root: str,
    dst_path: str,
    move: bool,
) -> dict:
    """Start a single-item transfer (kept for backward compatibility)."""
    return _start_transfer(src_root, [src_path], dst_root, dst_path, move)


def start_transfer_many(
    src_root: str,
    src_paths: list[str],
    dst_root: str,
    dst_path: str,
    move: bool,
) -> dict:
    """Start a multi-item transfer."""
    return _start_transfer(src_root, src_paths, dst_root, dst_path, move)


def _run_dockge_backup(dest_root: Path) -> None:
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = dest_root / f"dockge-{ts}"
    try:
        dest.mkdir(parents=True, exist_ok=False)
        for src, sub in (
            (DOCKGE_STACKS_ROOT, "stacks"),
            (DOCKGE_CONFIG_ROOT, "config"),
        ):
            if src.is_dir():
                # Preserve symlinks (e.g. Dockge's `compose.yaml -> docker-compose.yml`).
                shutil.copytree(
                    src,
                    dest / sub,
                    copy_function=_copy_file,
                    dirs_exist_ok=True,
                    symlinks=True,
                )
        with _lock:
            _state["status"] = "done"
            _state["current"] = str(dest)
    except TransferCancelled:
        with _lock:
            _state["status"] = "cancelled"
        try:
            if dest.exists():
                shutil.rmtree(dest)
        except OSError:
            logger.warning("Could not clean up partial backup %s", dest)
    except Exception as exc:  # surface any failure to the UI
        logger.exception("Dockge backup failed")
        with _lock:
            _state["status"] = "error"
            _state["current"] = str(exc)
    finally:
        with _lock:
            _state["active"] = False


def start_backup_dockge() -> dict:
    """Snapshot the Dockge stacks and config into a timestamped backup dir."""
    with _lock:
        if _state["active"]:
            raise RuntimeError("A transfer is already in progress")
        _reset_state()
        _state["active"] = True
        _state["operation"] = "backup"
        _state["status"] = "running"
        _state["current"] = "Dockge backup"

    total_files = 0
    total_bytes = 0
    for src in (DOCKGE_STACKS_ROOT, DOCKGE_CONFIG_ROOT):
        if src.is_dir():
            files, bytes_ = _count(src)
            total_files += files
            total_bytes += bytes_

    with _lock:
        _state["total_files"] = total_files
        _state["total_bytes"] = total_bytes

    threading.Thread(
        target=_run_dockge_backup, args=(BACKUP_ROOTS["dockge"],), daemon=True
    ).start()

    return {
        "status": "started",
        "operation": "backup",
        "total_files": total_files,
        "total_bytes": total_bytes,
    }
