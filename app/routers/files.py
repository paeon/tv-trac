from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Query

from app.services import file_transfer

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/files", tags=["files"])


@router.get("/roots")
async def get_roots():
    """Report the media source roots and named backup roots plus their mount status."""
    return file_transfer.roots_status()


@router.get("/list")
async def list_directory(
    root: str = Query("src-tv", description="'src-tv', 'src-movies', 'tv', 'movies', 'dockge', or an extra-drive folder name"),
    path: str = Query("", description="Relative path within the root"),
):
    try:
        return file_transfer.list_dir(root, path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/progress")
async def get_progress():
    return file_transfer.snapshot()


@router.post("/cancel")
async def cancel_transfer():
    file_transfer.request_cancel()
    return {"status": "cancelling"}


@router.delete("/delete")
async def delete_path(
    root: str = Query("src-tv"),
    path: str = Query(""),
):
    """Delete a file or directory within a root (destructive, use with care)."""
    try:
        return file_transfer.delete_path(root, path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except OSError as exc:
        raise HTTPException(status_code=400, detail=f"Could not delete: {exc}")


@router.post("/backup-dockge")
async def backup_dockge():
    """Snapshot Dockge stacks + config into a timestamped backup directory."""
    try:
        return file_transfer.start_backup_dockge()
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/copy")
async def copy_files(
    src_root: str = Query("src-tv"),
    src_path: str = Query(""),
    dst_root: str = Query("tv"),
    dst_path: str = Query(""),
):
    return _start(src_root, src_path, dst_root, dst_path, move=False)


@router.post("/move")
async def move_files(
    src_root: str = Query("src-tv"),
    src_path: str = Query(""),
    dst_root: str = Query("tv"),
    dst_path: str = Query(""),
):
    return _start(src_root, src_path, dst_root, dst_path, move=True)


def _start(src_root: str, src_path: str, dst_root: str, dst_path: str, move: bool):
    try:
        return file_transfer.start_transfer(
            src_root, src_path, dst_root, dst_path, move=move
        )
    except (ValueError, FileNotFoundError, FileExistsError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))
