"""
In-memory scan progress shared between the scan endpoints and the UI.

The scan endpoints update this store as they iterate over shows, seasons and
movies, and a separate lightweight endpoint exposes it so the browser can poll
for live progress. The app runs on a single event loop, so a plain module-level
dict is safe without locking.
"""

from __future__ import annotations

_state: dict = {
    "active": False,
    "phase": "idle",  # "shows" | "movies"
    "total": 0,
    "done": 0,
    "current": "",  # current show/movie title
    "detail": "",  # e.g. "Season 2"
}


def begin(phase: str, total: int) -> None:
    _state.update(
        active=True, phase=phase, total=total, done=0, current="", detail=""
    )


def set_current(name: str) -> None:
    _state["current"] = name
    _state["detail"] = ""


def increment(detail: str = "") -> None:
    _state["done"] += 1
    if detail:
        _state["detail"] = detail


def set_detail(detail: str) -> None:
    _state["detail"] = detail


def finish() -> None:
    _state.update(active=False, phase="idle", current="", detail="")


def snapshot() -> dict:
    return dict(_state)
