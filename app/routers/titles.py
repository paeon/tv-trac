from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.services.titles import apply_renames, compute_renames

router = APIRouter(prefix="/api/titles", tags=["titles"])


@router.get("/check")
async def check_titles(db: AsyncSession = Depends(get_db)):
    """Dry-run: list show/movie folders that are missing their year."""
    candidates = await compute_renames(db)
    return {
        "count": len(candidates),
        "items": [
            {
                "kind": c.kind,
                "id": c.id,
                "title": c.title,
                "year": c.year,
                "from": c.current_name,
                "to": c.new_name,
            }
            for c in candidates
        ],
    }


@router.post("/rename")
async def rename_titles(db: AsyncSession = Depends(get_db)):
    """Rename candidate folders on disk and update stored file paths."""
    return await apply_renames(db)
