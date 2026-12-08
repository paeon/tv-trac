"""
In-memory scan progress shared between the scan endpoints and the UI.

The scan endpoints update this store as they iterate over shows/movies, and a
separate lightweight endpoint exposes it so the browser can poll for live
progress. The app runs on a single event loop, so a plain module-level dict is
safe without locking.
"""

from __future__ import annotations

_state: dict = {
    "active": False,
    "phase": "idle",  # "shows" | "movies"
    "total": 0,
    "done": 0,
    "current": "",
}


def begin(phase: str, total: int) -> None:
    _state.update(active=True, phase=phase, total=total, done=0, current="")


def update(current: str, done: int) -> None:
    _state["current"] = current
    _state["done"] = done


def finish() -> None:
    _state.update(active=False, phase="idle", current="")


def snapshot() -> dict:
    return dict(_state)
