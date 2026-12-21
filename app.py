"""OpenChess - a small FastAPI + HTML chess app powered by a local OpenAI-compatible LLM."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import secrets
import socket
import sys
import time
from pathlib import Path
from typing import Any

import chess
import uvicorn
from fastapi import Body, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from chess_ai.config import (
    MODES,
    ConfigError,
    apply_settings,
    get_level,
    load_config,
    public_config,
    resolve_config_path,
    resolve_provider,
    safe_url,
    save_config,
)
from chess_ai.game import (
    Game,
    GameStore,
    UndoError,
    apply_move,
    outcome_for,
    snapshot,
    undo_last_ai_move,
    undo_last_human_move,
)
from chess_ai.history import HistoryStore
from chess_ai.llm import AIClientError, extract_decision, probe_models, stream_completion
from chess_ai.prompts import (  # noqa: E402
    CHAT_MOODS,
    build_chat_messages,
    build_endgame_messages,
    build_messages,
    build_retry_prompt,
    parse_chat_reply,
    parse_endgame_reply,
)
from chess_ai.render import board_data_url, board_png_bytes

logger = logging.getLogger("openchess")

ROOT_DIR = Path(__file__).resolve().parent
STATIC_DIR = ROOT_DIR / "static"
PROMOTION_PIECES = {"q": chess.QUEEN, "r": chess.ROOK, "b": chess.BISHOP, "n": chess.KNIGHT}

SSE_HEADERS = {
    "Cache-Control": "no-cache, no-transform",
    "X-Accel-Buffering": "no",
    "Connection": "keep-alive",
}


class ApiError(Exception):
    def __init__(self, status_code: int, code: str, message: str, **extra: Any) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.extra = extra


class NewGameRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    mode: str | None = None
    player_color: str | None = None
    level: str | None = None


class MoveRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")
    from_sq: str = Field(alias="from")
    to_sq: str = Field(alias="to")
    promotion: str | None = None


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    message: str = ""
    language: str = "en"


class EndMessageRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    language: str = "en"


class UndoRequestDecision(BaseModel):
    model_config = ConfigDict(extra="ignore")
    accept: bool = False


CHAT_LANGUAGES = ("en", "fa")


def _normalize_chat_language(raw: str) -> str:
    language = (raw or "en").strip().lower()
    if language in ("persian", "farsi", "fa-ir"):
        language = "fa"
    if language not in CHAT_LANGUAGES:
        raise ApiError(400, "invalid_language", "Chat language must be 'en' or 'fa'.")
    return language


UNDO_INTENT_RE = re.compile(
    r"(\b(undo|take\s*(?:it\s*)?back|takeback|revert|rewind|mulligan|move\s+back|redo|re-?do|go\s+back|try\s+again|"
    r"let\s+me\s+(?:redo|retry|replay)|my\s+move\s+back)\b|پس\s*گیر|پس\s*بگیر|برگردان|بازگشت|عقب\s*زده)",
    re.IGNORECASE,
)
PLAN_INTENT_RE = re.compile(
    r"\b(stop|forget|abandon|drop|scrap|discard|cancel|change|switch|reset|new\s+plan|different\s+plan|"
    r"start\s+(?:over|fresh|again|something\s+new)|ditch)\b",
    re.IGNORECASE,
)


def _sse(payload: dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False, separators=(',', ':'))}\n\n"


def _parse_square(raw: str, field_name: str) -> int:
    name = str(raw).strip().lower()
    try:
        if len(name) != 2:
            raise ValueError
        return chess.parse_square(name)
    except ValueError as exc:
        raise ApiError(400, "invalid_square", f"'{field_name}' must be a square such as e2.") from exc


def _game_or_404(request: Request, game_id: str) -> Game:
    game: Game | None = request.app.state.store.get(game_id)
    if game is None:
        raise ApiError(404, "game_not_found", "That game no longer exists. Start a new game.")
    return game


def _find_game_move(game: Game, body: MoveRequest) -> chess.Move:
    from_square = _parse_square(body.from_sq, "from")
    to_square = _parse_square(body.to_sq, "to")
    promotion_raw = (body.promotion or "").strip().lower()
    if promotion_raw and promotion_raw not in PROMOTION_PIECES:
        raise ApiError(400, "invalid_promotion", "Promotion must be one of q, r, b or n.")

    candidates = [
        move
        for move in game.board.legal_moves
        if move.from_square == from_square and move.to_square == to_square
    ]
    if not candidates:
        raise ApiError(400, "illegal_move", "That move is not legal in the current position.")

    promotions = [move for move in candidates if move.promotion]
    if promotions:
        options = sorted({chess.piece_symbol(move.promotion) for move in promotions})
        if not promotion_raw:
            raise ApiError(400, "promotion_required", "Choose a piece to promote your pawn to.", options=options)
        wanted = PROMOTION_PIECES[promotion_raw]
        for move in promotions:
            if move.promotion == wanted:
                return move
        raise ApiError(400, "invalid_promotion", "That promotion piece is not available for this move.")

    return candidates[0]


def _mode_availability_note(mode: str, mode_cfg: dict[str, Any]) -> str:
    return f"Turned off in config.json (modes.{mode}.enabled = false)."


async def _build_status(cfg: dict[str, Any]) -> dict[str, Any]:
    started = time.perf_counter()
    providers = {mode: resolve_provider(cfg, mode) for mode in MODES}

    probe_tasks: dict[tuple[str, str], asyncio.Task[dict[str, Any]]] = {}
    for mode in MODES:
        if not cfg["modes"][mode]["enabled"]:
            continue
        provider = providers[mode]
        key = (provider["base_url"], provider["api_key"])
        if key not in probe_tasks:
            probe_tasks[key] = asyncio.create_task(
                probe_models(provider["base_url"], provider["api_key"], timeout=4.0)
            )
    probe_results: dict[tuple[str, str], dict[str, Any]] = {}
    for key, task in probe_tasks.items():
        try:
            probe_results[key] = await task
        except Exception as exc:  # pragma: no cover - defensive
            probe_results[key] = {"reachable": False, "reason": f"Status probe failed ({type(exc).__name__})."}

    modes: dict[str, Any] = {}
    for mode in MODES:
        mode_cfg = cfg["modes"][mode]
        provider = providers[mode]
        item: dict[str, Any] = {
            "key": mode,
            "label": mode_cfg["label"],
            "description": mode_cfg["description"],
            "enabled": mode_cfg["enabled"],
            "model": provider["model"],
            "base_url": safe_url(provider["base_url"]),
            "reachable": False,
            "capable": None,
            "available": False,
            "reason": None,
            "note": None,
        }
        if not mode_cfg["enabled"]:
            item["reason"] = _mode_availability_note(mode, mode_cfg)
            modes[mode] = item
            continue

        probe = probe_results[(provider["base_url"], provider["api_key"])]
        if not probe.get("reachable"):
            item["reason"] = f"{probe.get('reason', 'The local AI server is not reachable.')} ({safe_url(provider['base_url'])})"
            modes[mode] = item
            continue

        item["reachable"] = True
        models = probe.get("models") or []
        wanted = provider["model"]
        entry = next((entry for entry in models if entry.get("id") == wanted), None)
        if entry is None:
            entry = next(
                (entry for entry in models if str(entry.get("id", "")).split(":")[0] == wanted),
                None,
            )
        if entry is None:
            item["capable"] = None
            item["available"] = True
            item["note"] = f"Model '{wanted}' is not listed by /models; OpenChess will still try to use it."
            modes[mode] = item
            continue

        if mode == "vision":
            if entry.get("vision") is False:
                item["capable"] = False
                item["available"] = False
                input_modalities = ", ".join(entry.get("input_modalities") or ["text"])
                item["reason"] = (
                    f"Model '{wanted}' reports {input_modalities} input only - no vision encoder. "
                    "Load a vision-capable model and point modes.vision at it in config.json, "
                    "or use Visionless mode."
                )
            elif entry.get("vision") is True:
                item["capable"] = True
                item["available"] = True
            else:
                item["capable"] = None
                item["available"] = True
                item["note"] = "The server did not report input modalities for this model; image input is assumed to work."
        else:
            item["capable"] = True
            item["available"] = True
        modes[mode] = item

    online = any(item["enabled"] and item["reachable"] for item in modes.values())
    primary = modes[cfg["play"]["default_mode"]]
    return {
        "online": online,
        "base_url": primary["base_url"],
        "model": primary["model"],
        "latency_ms": int(round((time.perf_counter() - started) * 1000)),
        "checked_at": time.time(),
        "modes": modes,
    }


def _last_move_for_render(game: Game) -> dict[str, Any] | None:
    if not game.entries:
        return None
    last = game.entries[-1]
    return {"from": last["from"], "to": last["to"]}


def create_app(config_path: str | os.PathLike[str] | None = None) -> FastAPI:
    chosen_config = resolve_config_path(config_path)
    cfg = load_config(chosen_config)
    application = FastAPI(
        title=cfg["app"]["name"],
        description="Local AI chess with streaming reasoning, Vision and Visionless harnesses.",
        version="1.0.0",
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    application.state.cfg = cfg
    application.state.config_path = chosen_config
    application.state.config_lock = asyncio.Lock()
    application.state.store = GameStore(cfg)
    application.state.history = HistoryStore(chosen_config.parent / "history.json")
    application.state.requested_port = cfg["app"]["port"]
    application.state.runtime_port = cfg["app"]["port"]
    application.state.port_fallback = False

    @application.middleware("http")
    async def security_headers(request: Request, call_next: Any) -> Response:
        response: Response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
            "script-src 'self'; connect-src 'self'; font-src 'self'; base-uri 'none'; frame-ancestors 'none'",
        )
        return response

    @application.exception_handler(ApiError)
    async def handle_api_error(request: Request, exc: ApiError) -> JSONResponse:
        payload = {"code": exc.code, "message": exc.message, **exc.extra}
        return JSONResponse(status_code=exc.status_code, content={"error": payload})

    @application.exception_handler(RequestValidationError)
    async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        first = exc.errors()[0] if exc.errors() else {}
        location = ".".join(str(part) for part in first.get("loc", [])[1:])
        message = "The request was not valid."
        if location:
            message = f"Invalid or missing field: {location}."
        return JSONResponse(status_code=422, content={"error": {"code": "bad_request", "message": message}})

    # ------------------------------------------------------------------ pages
    @application.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html", media_type="text/html", headers={"Cache-Control": "no-cache"})

    @application.get("/favicon.ico", include_in_schema=False)
    async def favicon() -> FileResponse:
        return FileResponse(STATIC_DIR / "favicon.svg", media_type="image/svg+xml")

    # -------------------------------------------------------------------- api
    @application.get("/api/health")
    async def health(request: Request) -> dict[str, Any]:
        return {
            "ok": True,
            "name": request.app.state.cfg["app"]["name"],
            "port": request.app.state.runtime_port,
            "time": time.time(),
        }

    @application.get("/api/config")
    async def get_public_config(request: Request) -> dict[str, Any]:
        data = public_config(request.app.state.cfg)
        state = request.app.state
        data["runtime"] = {
            "host": state.cfg["app"]["host"],
            "port": state.runtime_port,
            "requested_port": state.requested_port,
            "port_fallback": state.port_fallback,
        }
        return data

    @application.put("/api/settings")
    async def put_settings(request: Request, payload: Any = Body(default={})) -> dict[str, Any]:
        """Update the browser-editable settings and persist them to config.json."""
        state = request.app.state
        async with state.config_lock:
            try:
                updated = apply_settings(state.cfg, payload)
            except ConfigError as exc:
                raise ApiError(400, "invalid_settings", str(exc)) from exc
            try:
                await asyncio.to_thread(save_config, updated, state.config_path)
            except OSError as exc:
                logger.exception("Could not save %s", state.config_path)
                raise ApiError(
                    500,
                    "config_save_failed",
                    f"Could not save settings to {state.config_path.name}: {exc}",
                ) from exc
            state.cfg = updated
            state.store.cfg = updated
        logger.info("Settings saved to %s", state.config_path)
        data = public_config(updated)
        data["runtime"] = {
            "host": updated["app"]["host"],
            "port": state.runtime_port,
            "requested_port": state.requested_port,
            "port_fallback": state.port_fallback,
        }
        return data

    @application.get("/api/status")
    async def get_status(request: Request) -> dict[str, Any]:
        return await _build_status(request.app.state.cfg)

    @application.get("/api/history")
    async def get_history(request: Request, limit: int = 100, mode: str | None = None) -> dict[str, Any]:
        """Return saved AI chat turns, newest first (optionally filtered by harness)."""
        if mode is not None and mode not in MODES:
            raise ApiError(400, "invalid_mode", "History mode must be 'visionless' or 'vision'.")
        entries, total = request.app.state.history.list_entries(limit=limit, mode=mode)
        return {"entries": entries, "total": total, "file": "history.json"}

    @application.delete("/api/history")
    async def clear_history(request: Request) -> dict[str, Any]:
        await asyncio.to_thread(request.app.state.history.clear)
        logger.info("AI chat history cleared")
        return {"ok": True, "entries": [], "total": 0}

    @application.post("/api/game", status_code=201)
    async def create_game(body: NewGameRequest, request: Request) -> dict[str, Any]:
        cfg = request.app.state.cfg
        mode = (body.mode or cfg["play"]["default_mode"]).strip().lower()
        if mode not in MODES:
            raise ApiError(400, "invalid_mode", "Mode must be 'visionless' or 'vision'.")
        if not cfg["modes"][mode]["enabled"]:
            raise ApiError(
                400,
                "mode_disabled",
                f"{cfg['modes'][mode]['label']} mode is turned off in config.json (modes.{mode}.enabled = false).",
            )
        player_color = (body.player_color or cfg["play"]["default_player_color"]).strip().lower()
        if player_color not in ("white", "black"):
            raise ApiError(400, "invalid_color", "player_color must be 'white' or 'black'.")
        level_id = (body.level or cfg["play"]["default_level"]).strip().lower()
        valid_levels = [level["id"] for level in cfg["play"]["levels"]]
        if level_id not in valid_levels:
            raise ApiError(
                400,
                "invalid_level",
                f"Unknown level '{level_id}'.",
                levels=valid_levels,
            )
        game = request.app.state.store.create(mode, player_color, level_id)
        logger.info("New game %s: mode=%s player=%s level=%s", game.id, mode, player_color, level_id)
        return {"game": snapshot(game, cfg)}

    @application.get("/api/game/{game_id}")
    async def get_game(game_id: str, request: Request) -> dict[str, Any]:
        game = _game_or_404(request, game_id)
        return {"game": snapshot(game, request.app.state.cfg)}

    @application.post("/api/game/{game_id}/move")
    async def human_move(game_id: str, body: MoveRequest, request: Request) -> dict[str, Any]:
        cfg = request.app.state.cfg
        game = _game_or_404(request, game_id)
        if game.lock.locked():
            raise ApiError(409, "ai_thinking", "The AI is still thinking. Wait for its move before moving again.")
        outcome = outcome_for(game.board)
        if outcome["over"]:
            raise ApiError(409, "game_over", "The game is already over. Start a new game.")
        if game.board.turn != game.player_color:
            raise ApiError(409, "not_your_turn", "It is not your turn.")
        move = _find_game_move(game, body)
        entry = apply_move(game, move, "human")
        game.ai_undo_request = None
        logger.info("Game %s: human played %s", game.id, entry["san"])
        return {"game": snapshot(game, cfg), "move": {"uci": entry["uci"], "san": entry["san"]}}

    @application.post("/api/game/{game_id}/undo")
    async def undo_move(game_id: str, request: Request) -> dict[str, Any]:
        game = _game_or_404(request, game_id)
        if game.lock.locked():
            raise ApiError(409, "ai_thinking", "Wait for the AI to finish thinking before taking a move back.")
        try:
            undo_last_human_move(game)
        except UndoError as exc:
            raise ApiError(409, "nothing_to_undo", str(exc)) from exc
        logger.info("Game %s: took back the last human move", game.id)
        return {"game": snapshot(game, request.app.state.cfg)}

    @application.post("/api/game/{game_id}/undo-request")
    async def decide_ai_undo_request(game_id: str, body: UndoRequestDecision, request: Request) -> dict[str, Any]:
        """Answer the AI's request to take back its own move."""
        cfg = request.app.state.cfg
        game = _game_or_404(request, game_id)
        if game.lock.locked():
            raise ApiError(409, "ai_thinking", "Wait for the AI to finish thinking before answering its request.")
        pending = game.ai_undo_request
        if pending is None:
            raise ApiError(409, "no_undo_request", "The AI has not asked to take back a move.")
        last_ai = next((entry for entry in reversed(game.entries) if entry.get("by") == "ai"), None)
        if (
            last_ai is None
            or int(pending.get("ply") or -1) != int(last_ai.get("ply") or -2)
            or len(game.entries) != int(pending.get("ply") or -1)
        ):
            game.ai_undo_request = None
            raise ApiError(409, "stale_undo_request", "That request is out of date; start a new game or ask again.")

        should_move = False
        async with game.lock:
            now = time.time()
            if body.accept:
                undo_last_ai_move(game)
                game.chat.append({
                    "id": secrets.token_urlsafe(5), "role": "user", "text": "Yes — take your move back.",
                    "at": now, "actions": {"ask_undo": "accepted"},
                })
                game.chat.append({
                    "id": secrets.token_urlsafe(5), "role": "ai",
                    "text": "Thanks — I'll think again and play something better.", "at": now + 0.001,
                })
                should_move = game.board.turn == game.ai_color and not outcome_for(game.board)["over"]
                logger.info("Game %s: player let the AI take back its move", game.id)
            else:
                game.ai_undo_request = None
                game.chat.append({
                    "id": secrets.token_urlsafe(5), "role": "user", "text": "No — keep your move.",
                    "at": now, "actions": {"ask_undo": "declined"},
                })
                game.chat.append({
                    "id": secrets.token_urlsafe(5), "role": "ai",
                    "text": "Fair enough — I'll stick with it.", "at": now + 0.001,
                })
                logger.info("Game %s: player refused the AI's takeback request", game.id)
            if len(game.chat) > 80:
                del game.chat[:-80]
            game.updated_at = time.time()
        return {"game": snapshot(game, cfg), "ai_should_move": should_move}

    @application.post("/api/game/{game_id}/force-undo")
    async def force_undo(game_id: str, request: Request) -> dict[str, Any]:
        """Take back your last move and the AI reply that followed, without asking the AI."""
        cfg = request.app.state.cfg
        game = _game_or_404(request, game_id)
        if not cfg["play"].get("force_undo_enabled", False):
            raise ApiError(
                403,
                "force_undo_disabled",
                "Instant undo is turned off. Enable it in Settings → Board & interface.",
            )
        if game.lock.locked():
            raise ApiError(409, "ai_thinking", "Wait for the AI to finish thinking before taking a move back.")
        async with game.lock:
            try:
                undo_last_human_move(game)
            except UndoError as exc:
                raise ApiError(409, "nothing_to_undo", str(exc)) from exc
            game.updated_at = time.time()
        logger.info("Game %s: force undo used", game.id)
        return {"game": snapshot(game, cfg)}

    @application.post("/api/game/{game_id}/chat")
    async def chat_with_ai(game_id: str, body: ChatRequest, request: Request) -> dict[str, Any]:
        """Table talk: the human chats with the same AI that is playing the game.

        The AI decides in character whether to accept a takeback request or drop its old plan.
        """
        cfg = request.app.state.cfg
        game = _game_or_404(request, game_id)
        if game.lock.locked():
            raise ApiError(409, "ai_thinking", "Wait for the AI to finish thinking before messaging it.")
        message = " ".join((body.message or "").split()).strip()
        if not message:
            raise ApiError(400, "invalid_message", "Type a message for the AI first.")
        if len(message) > 600:
            raise ApiError(400, "invalid_message", "Keep chat messages under 600 characters.")
        language = _normalize_chat_language(body.language)
        # A little mood swing keeps the opponent from always accepting or always refusing.
        mood = CHAT_MOODS[secrets.randbelow(len(CHAT_MOODS))]
        mode = game.mode
        if not cfg["modes"][mode]["enabled"]:
            raise ApiError(400, "mode_disabled", _mode_availability_note(mode, cfg["modes"][mode]))
        provider = resolve_provider(cfg, mode)

        board = game.board.copy(stack=False)
        entries = [dict(entry) for entry in game.entries]
        chat_history = [dict(item) for item in game.chat]
        entries_count = len(game.entries)
        can_undo = any(entry.get("by") == "human" for entry in entries)
        last_ai_entry = next((entry for entry in reversed(entries) if entry.get("by") == "ai"), None)
        can_undo_ai = (
            cfg["play"].get("ai_can_ask_undo", True)
            and last_ai_entry is not None
            and game.board.turn == game.player_color
            and game.ai_undo_request is None
        )

        image_data_url: str | None = None
        if mode == "vision":
            try:
                image_data_url = await asyncio.to_thread(
                    board_data_url, board, cfg, _last_move_for_render(game)
                )
            except Exception as exc:
                logger.exception("Vision board rendering for chat failed")
                raise ApiError(
                    500,
                    "vision_render_failed",
                    f"Could not render the board image for the vision model: {exc}",
                    hint="Check vision.piece_font_path in config.json, or switch to Visionless mode.",
                ) from exc

        messages = build_chat_messages(
            cfg,
            board,
            entries,
            game.level,
            mode,
            chat_history,
            message,
            player_color=game.player_color_name,
            plan_reset_ply=game.plan_reset_ply,
            can_undo=can_undo,
            can_undo_ai=can_undo_ai,
            image_data_url=image_data_url,
            language=language,
            mood=mood,
        )
        started = time.perf_counter()
        collector: dict[str, Any] = {"thinking": [], "answer": [], "usage": None, "finish_reason": None}
        try:
            async for _event in stream_completion(provider, messages, cfg["ai"], collector):
                pass
        except AIClientError as exc:
            logger.warning("Chat request failed for mode %s: %s", mode, exc.message)
            raise ApiError(502, exc.code, exc.message, hint=exc.hint, detail=exc.detail) from exc
        elapsed_ms = int(round((time.perf_counter() - started) * 1000))
        parsed = parse_chat_reply("".join(collector["answer"]))

        wants_undo = bool(UNDO_INTENT_RE.search(message))
        wants_plan = bool(PLAN_INTENT_RE.search(message))
        actions: dict[str, str] = {}
        async with game.lock:
            if wants_undo:
                if parsed["accept_undo"] and can_undo and len(game.entries) == entries_count:
                    try:
                        undo_last_human_move(game)
                        actions["undo"] = "accepted"
                        logger.info("Game %s: AI accepted a takeback via table talk", game.id)
                    except UndoError:
                        actions["undo"] = "refused"
                else:
                    actions["undo"] = "refused"
            if wants_plan:
                if parsed["drop_plan"]:
                    game.plan_reset_ply = len(game.entries)
                    actions["plan"] = "dropped"
                    logger.info("Game %s: AI dropped its old plan via table talk", game.id)
                else:
                    actions["plan"] = "kept"
            if parsed["ask_undo"] and can_undo_ai and not wants_undo and last_ai_entry is not None:
                game.ai_undo_request = {
                    "id": secrets.token_urlsafe(5),
                    "ply": last_ai_entry["ply"],
                    "reason": parsed["reply"],
                    "at": time.time(),
                }
                actions["ask_undo"] = "requested"
                logger.info("Game %s: AI asked to take back its own move", game.id)
            now = time.time()
            game.chat.append({"id": secrets.token_urlsafe(5), "role": "user", "text": message, "at": now})
            record: dict[str, Any] = {
                "id": secrets.token_urlsafe(5),
                "role": "ai",
                "text": parsed["reply"],
                "at": now + 0.001,
                "actions": actions or None,
                "elapsed_ms": elapsed_ms,
                "model": provider["model"],
                "mode": mode,
                "language": language,
                "mood": mood,
            }
            if collector.get("usage") is not None:
                record["usage"] = collector["usage"]
            game.chat.append(record)
            if len(game.chat) > 80:
                del game.chat[:-80]
            game.updated_at = time.time()

        logger.info("Game %s: table talk reply in %dms (actions=%s)", game.id, elapsed_ms, actions or "none")
        return {"reply": record, "game": snapshot(game, cfg)}

    @application.post("/api/game/{game_id}/end-message")
    async def end_message(game_id: str, body: EndMessageRequest, request: Request) -> dict[str, Any]:
        """Short AI one-liner for the game-over screen (can be playful rage-bait)."""
        cfg = request.app.state.cfg
        game = _game_or_404(request, game_id)
        language = _normalize_chat_language(body.language)
        status = outcome_for(game.board)
        if not status["over"]:
            raise ApiError(400, "game_not_over", "The game is still in progress.")
        if game.end_message is not None:
            return {"message": game.end_message, "game": snapshot(game, cfg)}
        if game.lock.locked():
            raise ApiError(409, "ai_thinking", "Wait for the AI to finish its move first.")
        mode = game.mode
        if not cfg["modes"][mode]["enabled"]:
            raise ApiError(400, "mode_disabled", _mode_availability_note(mode, cfg["modes"][mode]))
        provider = resolve_provider(cfg, mode)

        board = game.board.copy(stack=False)
        entries = [dict(entry) for entry in game.entries]
        chat_history = [dict(item) for item in game.chat]
        messages = build_endgame_messages(
            cfg,
            board,
            entries,
            game.level,
            status,
            player_color=game.player_color_name,
            chat=chat_history,
            language=language,
        )
        started = time.perf_counter()
        collector: dict[str, Any] = {"thinking": [], "answer": [], "usage": None, "finish_reason": None}
        try:
            async for _event in stream_completion(provider, messages, cfg["ai"], collector):
                pass
        except AIClientError as exc:
            logger.warning("End-game message failed for mode %s: %s", mode, exc.message)
            raise ApiError(502, exc.code, exc.message, hint=exc.hint, detail=exc.detail) from exc
        elapsed_ms = int(round((time.perf_counter() - started) * 1000))
        text = parse_endgame_reply("".join(collector["answer"]))
        record: dict[str, Any] = {
            "text": text,
            "at": time.time(),
            "language": language,
            "winner": status.get("winner"),
            "result": status.get("result"),
            "reason": status.get("reason"),
            "elapsed_ms": elapsed_ms,
            "model": provider["model"],
            "mode": mode,
        }
        if collector.get("usage") is not None:
            record["usage"] = collector["usage"]
        async with game.lock:
            if game.end_message is None and outcome_for(game.board)["over"]:
                game.end_message = record
                game.updated_at = time.time()
            elif game.end_message is not None:
                record = game.end_message
        logger.info("Game %s: end-game message in %dms: %s", game.id, elapsed_ms, text)
        return {"message": record, "game": snapshot(game, cfg)}

    @application.get("/api/game/{game_id}/board.png")
    async def board_image(game_id: str, request: Request) -> Response:
        game = _game_or_404(request, game_id)
        cfg = request.app.state.cfg
        try:
            png = await asyncio.to_thread(
                board_png_bytes, game.board.copy(stack=False), cfg, _last_move_for_render(game)
            )
        except Exception as exc:
            logger.exception("Board rendering failed")
            raise ApiError(500, "render_failed", f"Could not render the board image: {exc}") from exc
        return Response(
            content=png,
            media_type="image/png",
            headers={"Cache-Control": "no-store", "X-Chess-FEN": game.board.fen()},
        )

    @application.post("/api/game/{game_id}/ai-move")
    async def ai_move(game_id: str, request: Request) -> StreamingResponse:
        cfg = request.app.state.cfg
        game = _game_or_404(request, game_id)
        if game.lock.locked():
            raise ApiError(409, "ai_thinking", "The AI is already thinking about this game.")
        outcome = outcome_for(game.board)
        if outcome["over"]:
            raise ApiError(409, "game_over", "The game is already over.")
        if game.board.turn != game.ai_color:
            raise ApiError(409, "not_ai_turn", "It is your turn, not the AI's.")
        if not cfg["modes"][game.mode]["enabled"]:
            raise ApiError(400, "mode_disabled", _mode_availability_note(game.mode, cfg["modes"][game.mode]))

        async def event_stream() -> Any:
            async with game.lock:
                try:
                    outcome_now = outcome_for(game.board)
                    if outcome_now["over"]:
                        yield _sse({"type": "error", "code": "game_over", "message": "The game is already over.", "hint": ""})
                        return
                    if game.board.turn != game.ai_color:
                        yield _sse(
                            {
                                "type": "error",
                                "code": "not_ai_turn",
                                "message": "It is your turn, not the AI's.",
                                "hint": "Make your move first.",
                            }
                        )
                        return

                    board = game.board.copy(stack=False)
                    mode = game.mode
                    provider = resolve_provider(cfg, mode)
                    max_attempts = 1 + int(cfg["ai"]["max_retries"])

                    yield _sse({"type": "status", "stage": "preparing", "message": "Reading the position"})

                    image_data_url: str | None = None
                    if mode == "vision":
                        yield _sse({"type": "status", "stage": "rendering", "message": "Rendering the board image"})
                        try:
                            image_data_url = await asyncio.to_thread(
                                board_data_url, board, cfg, _last_move_for_render(game)
                            )
                        except Exception as exc:
                            logger.exception("Vision board rendering failed")
                            yield _sse(
                                {
                                    "type": "error",
                                    "code": "vision_render_failed",
                                    "message": f"Could not render the board image for the vision model: {exc}",
                                    "hint": "Check vision.piece_font_path in config.json, or switch to Visionless mode.",
                                }
                            )
                            return

                    messages = build_messages(
                        cfg,
                        board,
                        game.entries,
                        game.level,
                        mode,
                        image_data_url,
                        chat=game.chat,
                        plan_reset_ply=game.plan_reset_ply,
                    )
                    yield _sse(
                        {
                            "type": "meta",
                            "mode": mode,
                            "mode_label": cfg["modes"][mode]["label"],
                            "model": provider["model"],
                            "max_attempts": max_attempts,
                            "started_at": time.time(),
                        }
                    )
                    started = time.perf_counter()
                    attempts_log: list[dict[str, str]] = []
                    decision = None
                    last_failure = ""
                    last_collector: dict[str, Any] = {}

                    for attempt in range(1, max_attempts + 1):
                        if attempt > 1:
                            yield _sse({"type": "attempt", "attempt": attempt, "max_attempts": max_attempts})
                        yield _sse(
                            {
                                "type": "status",
                                "stage": "requesting",
                                "message": "Waiting for the local model" if attempt == 1 else "Retrying with a correction",
                                "attempt": attempt,
                            }
                        )
                        collector: dict[str, Any] = {"thinking": [], "answer": [], "usage": None, "finish_reason": None}
                        got_token = False
                        try:
                            async for event in stream_completion(provider, messages, cfg["ai"], collector):
                                if not got_token:
                                    got_token = True
                                    yield _sse(
                                        {
                                            "type": "status",
                                            "stage": "thinking",
                                            "message": "Model is thinking",
                                            "attempt": attempt,
                                        }
                                    )
                                kind = "thinking" if event["type"] == "thinking" else "answer"
                                yield _sse({"type": kind, "delta": event["delta"], "attempt": attempt})
                        except AIClientError as exc:
                            logger.warning("AI request failed for mode %s: %s", mode, exc.message)
                            yield _sse(exc.event())
                            return

                        reasoning = "".join(collector["thinking"])
                        answer = "".join(collector["answer"])
                        attempts_log.append({"reasoning": reasoning, "answer": answer})
                        last_collector = collector
                        decision, failure = extract_decision(answer, board)
                        if decision is not None:
                            break

                        last_failure = failure
                        if not answer.strip() and collector.get("finish_reason") == "length":
                            last_failure = (
                                "The model ran out of output tokens before it produced a final answer. "
                                "Increase ai.max_tokens in config.json."
                            )
                        if attempt < max_attempts:
                            yield _sse(
                                {
                                    "type": "status",
                                    "stage": "retrying",
                                    "message": "The answer was not a legal move - asking the model to correct it",
                                    "attempt": attempt,
                                }
                            )
                            previous_answer = answer.strip() if answer.strip() else "(no final answer was produced)"
                            messages = [
                                *messages,
                                {"role": "assistant", "content": previous_answer[:2000]},
                                {"role": "user", "content": build_retry_prompt(cfg, board, last_failure)},
                            ]

                    if decision is None:
                        last_answer = attempts_log[-1]["answer"].strip() if attempts_log else ""
                        detail = last_failure
                        if last_answer:
                            detail += "\n\nModel's final answer:\n" + last_answer[-1500:]
                        yield _sse(
                            {
                                "type": "error",
                                "code": "invalid_move",
                                "message": (
                                    f"The AI did not return a legal move after {max_attempts} "
                                    f"attempt{'s' if max_attempts != 1 else ''}."
                                ),
                                "hint": "Press Retry AI move, or try a different level or model in config.json.",
                                "detail": detail[:2500],
                            }
                        )
                        return

                    elapsed_ms = int(round((time.perf_counter() - started) * 1000))
                    combined_reasoning = "\n\n".join(
                        item["reasoning"].strip() for item in attempts_log if item["reasoning"].strip()
                    )
                    final_answer = attempts_log[-1]["answer"].strip()
                    meta: dict[str, Any] = {
                        "comment": decision.comment,
                        "plan": decision.plan,
                        "thinking": combined_reasoning,
                        "answer": final_answer,
                        "elapsed_ms": elapsed_ms,
                        "model": provider["model"],
                        "mode": mode,
                        "attempts": len(attempts_log),
                    }
                    if last_collector.get("usage") is not None:
                        meta["usage"] = last_collector["usage"]
                    entry = apply_move(game, decision.move, "ai", meta)
                    try:
                        await asyncio.to_thread(request.app.state.history.add_move, game, entry)
                    except Exception:
                        logger.exception("Could not save AI chat history for game %s", game.id)
                    state = snapshot(game, cfg)
                    logger.info(
                        "Game %s: AI (%s, %s) played %s in %dms (attempts=%d, source=%s)",
                        game.id,
                        mode,
                        provider["model"],
                        entry["san"],
                        elapsed_ms,
                        len(attempts_log),
                        decision.source,
                    )
                    yield _sse(
                        {
                            "type": "move",
                            "move": {
                                "ply": entry["ply"],
                                "uci": entry["uci"],
                                "san": entry["san"],
                                "color": entry["color"],
                                "comment": decision.comment,
                                "plan": decision.plan,
                                "elapsed_ms": elapsed_ms,
                                "attempts": len(attempts_log),
                                "source": decision.source,
                                "model": provider["model"],
                                "mode": mode,
                            },
                            "state": state,
                        }
                    )
                except asyncio.CancelledError:
                    logger.info("Game %s: AI stream cancelled (client disconnected)", game.id)
                    raise
                except Exception:
                    logger.exception("Unexpected error during AI move for game %s", game.id)
                    yield _sse(
                        {
                            "type": "error",
                            "code": "internal_error",
                            "message": "Unexpected server error while asking the AI.",
                            "hint": "Check the OpenChess console for details, then press Retry AI move.",
                        }
                    )

        return StreamingResponse(event_stream(), media_type="text/event-stream", headers=SSE_HEADERS)

    # Static assets are mounted last so /api/* routes win.
    application.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    return application


# Configuration is read once when the module is imported. Restart after editing config.json.
app = create_app()


# --------------------------------------------------------------------------- runner
def _can_bind(host: str, port: int) -> bool:
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM, flags=socket.AI_PASSIVE)
    except socket.gaierror:
        return False
    # Prefer IPv4 when the host resolves to both families (matches uvicorn's usual bind).
    infos.sort(key=lambda info: 0 if info[0] == socket.AF_INET else 1)
    for family, socktype, proto, _, sockaddr in infos:
        sock = socket.socket(family, socktype, proto)
        try:
            if os.name != "nt":
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(sockaddr)
            return True
        except OSError:
            continue
        finally:
            sock.close()
    return False


def choose_port(cfg: dict[str, Any]) -> tuple[int, bool]:
    """Return (port, fell_back). If auto_port is on, walk forward from app.port."""
    app_cfg = cfg["app"]
    host = app_cfg["host"]
    preferred = int(app_cfg["port"])
    attempts = int(app_cfg["port_attempts"])
    if not app_cfg["auto_port"]:
        return preferred, False
    for offset in range(attempts):
        port = preferred + offset
        if port > 65535:
            break
        if _can_bind(host, port):
            return port, port != preferred
    raise RuntimeError(
        f"No free port found in {preferred}-{preferred + attempts - 1}. "
        "Change app.port or app.port_attempts in config.json."
    )


def print_banner(cfg: dict[str, Any], port: int, fell_back: bool) -> None:
    host = cfg["app"]["host"]
    shown_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    url = f"http://{shown_host}:{port}"
    base_url = safe_url(resolve_provider(cfg, cfg["play"]["default_mode"])["base_url"])
    lines = [
        "",
        f"  {cfg['app']['name']} - {cfg['app']['tagline']}",
        f"  UI:        {url}",
        f"  Local AI:  {base_url}",
    ]
    if fell_back:
        lines.append(
            f"  Note:      port {cfg['app']['port']} is already in use (often the local LLM itself), "
            f"so OpenChess is listening on {port}."
        )
        lines.append("             Change app.port / app.auto_port in config.json if you want a fixed port.")
    lines.append(f"  Config:    {ROOT_DIR / 'config.json'}")
    lines.append("")
    print("\n".join(lines), flush=True)


def main() -> None:
    cfg = load_config()
    logging.basicConfig(level=getattr(logging, cfg["app"]["log_level"].upper(), logging.INFO), format="%(levelname)s: %(message)s")
    try:
        port, fell_back = choose_port(cfg)
    except RuntimeError as exc:
        print(f"OpenChess could not start: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    app.state.runtime_port = port
    app.state.requested_port = int(cfg["app"]["port"])
    app.state.port_fallback = fell_back
    print_banner(cfg, port, fell_back)
    uvicorn.run(
        app,
        host=cfg["app"]["host"],
        port=port,
        log_level=cfg["app"]["log_level"],
        access_log=False,
    )


if __name__ == "__main__":
    main()
