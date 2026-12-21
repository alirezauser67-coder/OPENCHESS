"""In-memory game sessions and state snapshots."""

from __future__ import annotations

import asyncio
import secrets
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import chess
import chess.pgn

from .config import get_level

COLORS = {True: "white", False: "black"}
PIECE_VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0}
THOUGHT_FIELDS = ("comment", "plan", "thinking", "answer", "elapsed_ms", "model", "mode", "attempts", "usage")


class UndoError(ValueError):
    """Raised when there is nothing sensible to take back."""


@dataclass
class Game:
    id: str
    board: chess.Board
    mode: str
    player_color: chess.Color
    ai_color: chess.Color
    level: dict[str, str]
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    entries: list[dict[str, Any]] = field(default_factory=list)
    chat: list[dict[str, Any]] = field(default_factory=list)
    end_message: dict[str, Any] | None = None
    plan_reset_ply: int = 0
    ai_undo_request: dict[str, Any] | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    @property
    def player_color_name(self) -> str:
        return COLORS[self.player_color]

    @property
    def ai_color_name(self) -> str:
        return COLORS[self.ai_color]


def color_from_name(name: str) -> chess.Color:
    lowered = name.strip().lower()
    if lowered == "white":
        return chess.WHITE
    if lowered == "black":
        return chess.BLACK
    raise ValueError("Color must be 'white' or 'black'.")


def outcome_for(board: chess.Board) -> dict[str, Any]:
    over = False
    result: str | None = None
    reason: str | None = None
    winner: str | None = None

    if board.is_checkmate():
        over = True
        winner = COLORS[not board.turn]
        result = "1-0" if winner == "white" else "0-1"
        reason = "checkmate"
    elif board.is_stalemate():
        over, result, reason = True, "1/2-1/2", "stalemate"
    elif board.is_insufficient_material():
        over, result, reason = True, "1/2-1/2", "insufficient material"
    elif board.is_seventyfive_moves():
        over, result, reason = True, "1/2-1/2", "75-move rule"
    elif board.is_fivefold_repetition():
        over, result, reason = True, "1/2-1/2", "fivefold repetition"

    return {"over": over, "result": result, "reason": reason, "winner": winner}


def _captured_symbol(board: chess.Board, move: chess.Move) -> str | None:
    if not board.is_capture(move):
        return None
    if board.is_en_passant(move):
        capture_square = chess.square(chess.square_file(move.to_square), chess.square_rank(move.from_square))
    else:
        capture_square = move.to_square
    piece = board.piece_at(capture_square)
    return piece.symbol() if piece is not None else None


def apply_move(game: Game, move: chess.Move, by: str, meta: dict[str, Any] | None = None) -> dict[str, Any]:
    """Apply an already validated legal move, record it, and return the new entry."""
    board = game.board
    moving_color = COLORS[board.turn]
    san = board.san(move)
    captured = _captured_symbol(board, move)
    entry: dict[str, Any] = {
        "ply": len(game.entries) + 1,
        "at": time.time(),
        "color": moving_color,
        "by": by,
        "uci": move.uci(),
        "san": san,
        "from": chess.square_name(move.from_square),
        "to": chess.square_name(move.to_square),
        "promotion": chess.piece_symbol(move.promotion) if move.promotion else None,
        "captured": captured,
    }
    if meta:
        for key in THOUGHT_FIELDS:
            if key in meta and meta[key] is not None:
                entry[key] = meta[key]
    board.push(move)
    entry["check"] = board.is_check()
    game.entries.append(entry)
    game.updated_at = time.time()
    return entry


def undo_last_human_move(game: Game) -> None:
    """Take back the last human move together with any AI reply that followed it."""
    last_human_index: int | None = None
    for index in range(len(game.entries) - 1, -1, -1):
        if game.entries[index].get("by") == "human":
            last_human_index = index
            break
    if last_human_index is None:
        raise UndoError("There is no move of yours to take back yet.")
    removed = len(game.entries) - last_human_index
    for _ in range(removed):
        game.board.pop()
    del game.entries[last_human_index:]
    game.end_message = None
    game.ai_undo_request = None
    game.plan_reset_ply = min(game.plan_reset_ply, len(game.entries))
    game.updated_at = time.time()


def undo_last_ai_move(game: Game) -> dict[str, Any]:
    """Take back the AI's own last move so it can rethink after admitting a mistake."""
    last_ai_index: int | None = None
    for index in range(len(game.entries) - 1, -1, -1):
        if game.entries[index].get("by") == "ai":
            last_ai_index = index
            break
    if last_ai_index is None:
        raise UndoError("There is no AI move to take back yet.")
    removed = len(game.entries) - last_ai_index
    for _ in range(removed):
        game.board.pop()
    del game.entries[last_ai_index:]
    game.end_message = None
    game.ai_undo_request = None
    game.plan_reset_ply = min(game.plan_reset_ply, len(game.entries))
    game.updated_at = time.time()
    return {"removed": removed, "ply": last_ai_index + 1}


def _pgn(game: Game) -> str:
    outcome = outcome_for(game.board)
    pgn = chess.pgn.Game()
    pgn.headers["Event"] = "OpenChess Local"
    pgn.headers["Site"] = "Local AI"
    pgn.headers["Date"] = datetime.now().strftime("%Y.%m.%d")
    pgn.headers["Round"] = "-"
    pgn.headers["White"] = "OpenChess AI" if game.ai_color == chess.WHITE else "Player"
    pgn.headers["Black"] = "OpenChess AI" if game.ai_color == chess.BLACK else "Player"
    pgn.headers["Result"] = outcome["result"] or "*"
    node: Any = pgn
    for entry in game.entries:
        node = node.add_variation(chess.Move.from_uci(entry["uci"]))
    return str(pgn)


def snapshot(game: Game, cfg: dict[str, Any]) -> dict[str, Any]:
    """Serialise everything the browser needs to draw the game and AI thoughts."""
    board = game.board
    outcome = outcome_for(board)
    legal_moves: list[dict[str, Any]] = []
    if not outcome["over"]:
        for move in sorted(board.legal_moves, key=lambda m: (m.from_square, m.to_square, m.promotion or 0)):
            legal_moves.append(
                {
                    "uci": move.uci(),
                    "san": board.san(move),
                    "from": chess.square_name(move.from_square),
                    "to": chess.square_name(move.to_square),
                    "promotion": chess.piece_symbol(move.promotion) if move.promotion else None,
                    "capture": board.is_capture(move),
                }
            )

    captured_by: dict[str, list[str]] = {"white": [], "black": []}
    for entry in game.entries:
        captured = entry.get("captured")
        if captured:
            captured_by[entry["color"]].append(captured)

    material = {"white": 0, "black": 0}
    for piece in board.piece_map().values():
        side = COLORS[piece.color]
        material[side] += PIECE_VALUES.get(piece.piece_type, 0)

    in_check = board.is_check()
    check_square = None
    if in_check:
        king_square = board.king(board.turn)
        if king_square is not None:
            check_square = chess.square_name(king_square)

    last_entry = game.entries[-1] if game.entries else None
    last_move = (
        {
            "from": last_entry["from"],
            "to": last_entry["to"],
            "uci": last_entry["uci"],
            "san": last_entry["san"],
            "color": last_entry["color"],
            "by": last_entry["by"],
        }
        if last_entry
        else None
    )

    return {
        "id": game.id,
        "fen": board.fen(),
        "turn": COLORS[board.turn],
        "player_color": game.player_color_name,
        "ai_color": game.ai_color_name,
        "mode": game.mode,
        "level": {
            "id": game.level["id"],
            "label": game.level["label"],
            "rating": game.level["rating"],
        },
        "status": outcome,
        "in_check": in_check,
        "check_square": check_square,
        "legal_moves": legal_moves,
        "moves": list(game.entries),
        "last_move": last_move,
        "captured": captured_by,
        "material": {**material, "diff": material["white"] - material["black"]},
        "pgn": _pgn(game),
        "can_undo": any(entry.get("by") == "human" for entry in game.entries),
        "chat": list(game.chat),
        "end_message": game.end_message,
        "ai_undo_request": game.ai_undo_request,
        "plan_reset_ply": game.plan_reset_ply,
        "created_at": game.created_at,
        "updated_at": game.updated_at,
    }


class GameStore:
    """Bounded in-memory store of games. Restarting the app clears finished games."""

    def __init__(self, cfg: dict[str, Any]) -> None:
        self.cfg = cfg
        self.games: OrderedDict[str, Game] = OrderedDict()

    def create(
        self,
        mode: str,
        player_color: str,
        level_id: str | None = None,
    ) -> Game:
        color = color_from_name(player_color)
        level = get_level(self.cfg, level_id)
        game_id = secrets.token_urlsafe(9)
        while game_id in self.games:
            game_id = secrets.token_urlsafe(9)
        game = Game(
            id=game_id,
            board=chess.Board(),
            mode=mode,
            player_color=color,
            ai_color=not color,
            level=dict(level),
        )
        self.games[game_id] = game
        max_games = int(self.cfg["app"]["max_games"])
        while len(self.games) > max_games:
            oldest_id, oldest = next(iter(self.games.items()))
            if oldest.lock.locked():
                # Never evict a game with a request in flight; evict the next oldest instead.
                evicted = False
                for candidate_id in list(self.games.keys())[1:]:
                    candidate = self.games[candidate_id]
                    if not candidate.lock.locked():
                        del self.games[candidate_id]
                        evicted = True
                        break
                if not evicted:
                    break
            else:
                del self.games[oldest_id]
        return game

    def get(self, game_id: str) -> Game | None:
        game = self.games.get(game_id)
        if game is not None:
            self.games.move_to_end(game_id)
        return game
