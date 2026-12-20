"""
File transfer between two configured roots (e.g. a media drive and a backup
drive).

The app can browse directories within each root and run copy (backup) or move
(cut/paste) operations in the background, reporting live progress and supporting
cancellation. Because file I/O can block the event loop, the actual copy runs in
a daemon thread and the endpoints poll a small in-memory progress store.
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

SOURCE_ROOT = Path(settings.file_source_root).resolve()
BACKUP_ROOT = Path(settings.file_backup_root).resolve()
DOCKGE_STACKS_ROOT = Path(settings.dockge_stacks_root).resolve()
DOCKGE_CONFIG_ROOT = Path(settings.dockge_config_root).resolve()

_lock = threading.Lock()
_state: dict = {
    "active": False,
    "operation": "",  # "copy" | "move"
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
    if key == "backup":
        return BACKUP_ROOT
    return SOURCE_ROOT


def _resolve(root: Path, relpath: str) -> Path:
    """Resolve a relative path against a root, refusing to escape the root."""
    rel = (relpath or "").lstrip("/")
    p = (root / rel).resolve()
    if p != root and not p.is_relative_to(root):
        raise ValueError("Path is outside the allowed root")
    return p


def roots_status() -> dict:
    """Report whether each configured root is present/mounted and non-empty.

    A removable backup drive is typically switched off until needed, in which
    case the bind-mount target exists (Docker creates it) but is empty — so
    ``empty`` is the most useful signal for "drive not actually mounted".
    """

    def check(root: Path) -> dict:
        exists = root.is_dir()
        empty = True
        if exists:
            try:
                empty = not any(root.iterdir())
            except OSError:
                empty = True
        return {
            "root": str(root),
            "exists": exists,
            "mounted": exists and os.path.ismount(str(root)),
            "empty": empty,
        }

    return {"source": check(SOURCE_ROOT), "backup": check(BACKUP_ROOT)}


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
    }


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


def _tick(name: str, size: int) -> None:
    with _lock:
        _state["done_files"] += 1
        _state["done_bytes"] += size
        _state["current"] = name


def _copy_file(src: str, dst: str) -> None:
    if is_cancelled():
        raise TransferCancelled()
    shutil.copy2(src, dst)
    _tick(os.path.basename(src), os.path.getsize(src))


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


def _run(src: Path, dst_dir: Path, move: bool) -> None:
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
        with _lock:
            _state["status"] = "done"
    except TransferCancelled:
        with _lock:
            _state["status"] = "cancelled"
        # Remove the partial destination so a retry starts clean.
        try:
            if final_dst.exists():
                if final_dst.is_dir():
                    shutil.rmtree(final_dst)
                else:
                    final_dst.unlink()
        except OSError:
            logger.warning("Could not clean up partial destination %s", final_dst)
    except Exception as exc:  # surface any failure to the UI
        logger.exception("Transfer failed")
        with _lock:
            _state["status"] = "error"
            _state["current"] = str(exc)
    finally:
        with _lock:
            _state["active"] = False


def start_transfer(
    src_root: str,
    src_path: str,
    dst_root: str,
    dst_path: str,
    move: bool,
) -> dict:
    src_base = _root_for(src_root)
    dst_base = _root_for(dst_root)
    src = _resolve(src_base, src_path)
    dst_dir = _resolve(dst_base, dst_path)

    if not src.exists():
        raise FileNotFoundError("Source not found")
    if not dst_dir.is_dir():
        raise FileNotFoundError("Destination directory not found")
    if src == dst_dir or src in dst_dir.parents or dst_dir in src.parents:
        raise ValueError("Source and destination overlap")
    if (dst_dir / src.name).exists():
        raise FileExistsError(f"{src.name} already exists in the destination")

    with _lock:
        if _state["active"]:
            raise RuntimeError("A transfer is already in progress")
        _reset_state()
        _state["active"] = True
        _state["operation"] = "move" if move else "copy"
        _state["status"] = "running"
        _state["current"] = str(src)

    total_files, total_bytes = _count(src)
    with _lock:
        _state["total_files"] = total_files
        _state["total_bytes"] = total_bytes

    threading.Thread(target=_run, args=(src, dst_dir, move), daemon=True).start()

    return {
        "status": "started",
        "operation": _state["operation"],
        "total_files": total_files,
        "total_bytes": total_bytes,
    }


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
                # Preserve symlinks (e.g. Dockge's `compose.yaml -> docker-compose.yml`)
                # instead of following them, so the snapshot is faithful and never
                # trips over a dangling or directory symlink.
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
        target=_run_dockge_backup, args=(BACKUP_ROOT,), daemon=True
    ).start()

    return {
        "status": "started",
        "operation": "backup",
        "total_files": total_files,
        "total_bytes": total_bytes,
    }
