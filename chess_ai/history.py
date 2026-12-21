"""Persistent log of AI chat turns (reasoning, answers and notes) for the history view."""

from __future__ import annotations

import copy
import json
import logging
import os
import secrets
import threading
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("openchess")

MAX_ENTRIES = 250
MAX_THINKING_CHARS = 20000


class HistoryStore:
    """Small bounded JSON log stored next to config.json so history survives restarts."""

    def __init__(self, path: str | os.PathLike[str]) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()
        self._entries: list[dict[str, Any]] = self._load()

    def _load(self) -> list[dict[str, Any]]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8-sig"))
        except FileNotFoundError:
            return []
        except Exception as exc:
            logger.warning("Could not read %s (%s); starting with empty AI history.", self.path.name, exc)
            return []
        if not isinstance(raw, list):
            return []
        return [item for item in raw if isinstance(item, dict)][-MAX_ENTRIES:]

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(json.dumps(self._entries, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError as exc:
            logger.warning("Could not save %s: %s", self.path, exc)

    def add_move(self, game: Any, entry: dict[str, Any]) -> dict[str, Any]:
        thinking = str(entry.get("thinking") or "")
        if len(thinking) > MAX_THINKING_CHARS:
            thinking = thinking[:MAX_THINKING_CHARS].rstrip() + " …"
        level = getattr(game, "level", None) or {}
        record = {
            "id": secrets.token_urlsafe(6),
            "created_at": time.time(),
            "game_id": getattr(game, "id", ""),
            "mode": getattr(game, "mode", entry.get("mode") or "visionless"),
            "player_color": getattr(game, "player_color_name", ""),
            "ai_color": getattr(game, "ai_color_name", ""),
            "level": {key: level.get(key, "") for key in ("id", "label", "rating")},
            "ply": entry.get("ply"),
            "move_number": (int(entry.get("ply") or 0) + 1) // 2,
            "color": entry.get("color"),
            "san": entry.get("san") or entry.get("uci"),
            "uci": entry.get("uci"),
            "comment": str(entry.get("comment") or ""),
            "plan": str(entry.get("plan") or ""),
            "thinking": thinking,
            "answer": str(entry.get("answer") or ""),
            "elapsed_ms": entry.get("elapsed_ms"),
            "attempts": entry.get("attempts"),
            "model": entry.get("model") or "",
            "usage": entry.get("usage") if isinstance(entry.get("usage"), dict) else None,
        }
        with self._lock:
            self._entries.append(record)
            if len(self._entries) > MAX_ENTRIES:
                del self._entries[:-MAX_ENTRIES]
            self._save()
            return copy.deepcopy(record)

    def list_entries(self, limit: int = 100, mode: str | None = None) -> tuple[list[dict[str, Any]], int]:
        with self._lock:
            entries = list(reversed(self._entries))
        if mode in ("vision", "visionless"):
            entries = [entry for entry in entries if entry.get("mode") == mode]
        total = len(entries)
        safe_limit = max(1, min(int(limit), MAX_ENTRIES))
        return copy.deepcopy(entries[:safe_limit]), total

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self._save()
