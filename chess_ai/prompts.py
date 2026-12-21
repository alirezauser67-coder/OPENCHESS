"""Prompt construction for the Visionless and Vision harnesses."""

from __future__ import annotations

import json
import re
from typing import Any

import chess
from chess import Board

from .render import vision_board_description

PIECE_NAMES = {"q": "queen", "r": "rook", "b": "bishop", "n": "knight"}


def color_name(color: bool) -> str:
    return "white" if color == chess.WHITE else "black"


def side_to_move_name(board: Board) -> str:
    return "White" if board.turn == chess.WHITE else "Black"


def ascii_board(board: Board) -> str:
    lines: list[str] = []
    for rank in range(7, -1, -1):
        row = []
        for file_index in range(8):
            piece = board.piece_at(chess.square(file_index, rank))
            row.append(piece.symbol() if piece else ".")
        lines.append(f"{rank + 1}  {' '.join(row)}")
    lines.append("   a b c d e f g h")
    return "\n".join(lines)


def legal_moves_text(board: Board, moves: list[chess.Move] | None = None) -> str:
    """Group legal moves by origin square: 'e2: e2e4 (e4), e2e3 (e3)'."""
    chosen = sorted(moves if moves is not None else list(board.legal_moves), key=lambda m: (m.from_square, m.to_square, m.promotion or 0))
    grouped: dict[str, list[str]] = {}
    for move in chosen:
        origin = chess.square_name(move.from_square)
        grouped.setdefault(origin, []).append(f"{move.uci()} ({board.san(move)})")
    if not grouped:
        return "(none - the game is over)"
    return "\n".join(f"{origin}: {', '.join(items)}" for origin, items in grouped.items())


def has_promotion(moves: list[chess.Move]) -> bool:
    return any(move.promotion for move in moves)


def move_history_text(entries: list[dict[str, Any]], max_plies: int) -> str:
    sans = [entry["san"] for entry in entries if entry.get("san")]
    if not sans:
        return "None (this is the first move of the game)."
    if max_plies <= 0:
        return "Not supplied in this harness (move history is turned off)."
    truncated = len(sans) > max_plies
    if truncated:
        sans = sans[-max_plies:]
    numbered: list[str] = []
    # Reconstruct numbering from the true ply of the first shown move.
    first_ply = len(entries) - len(sans) + 1
    index = 0
    while index < len(sans):
        ply = first_ply + index
        move_number = (ply + 1) // 2
        if ply % 2 == 1:
            if index + 1 < len(sans):
                numbered.append(f"{move_number}. {sans[index]} {sans[index + 1]}")
                index += 2
            else:
                numbered.append(f"{move_number}. {sans[index]}")
                index += 1
        else:
            numbered.append(f"{move_number}... {sans[index]}")
            index += 1
    prefix = "... " if truncated else ""
    return prefix + " ".join(numbered)


def previous_plans_text(cfg: dict[str, Any], entries: list[dict[str, Any]], since_ply: int = 0) -> str:
    """Carry the AI's own past reasoning forward so it continues its plan across turns.

    Entries at or before ``since_ply`` are ignored, which is how the AI drops an old plan.
    """
    play = cfg["play"]
    if not play.get("remember_plan", True):
        return ""
    max_turns = int(play.get("memory_turns", 2))
    if max_turns <= 0:
        return ""
    max_chars = int(play.get("memory_chars", 900))
    picked: list[dict[str, Any]] = []
    for entry in reversed(entries):
        if entry.get("by") != "ai":
            continue
        if int(entry.get("ply") or 0) <= since_ply:
            continue
        if not (entry.get("thinking") or entry.get("comment") or entry.get("answer")):
            continue
        picked.append(entry)
        if len(picked) >= max_turns:
            break
    if not picked:
        return ""
    picked.reverse()

    lines = [
        "YOUR PREVIOUS PLANS (you are the same player continuing this game; stay consistent with "
        "these plans unless the position gives a clear reason to change them):"
    ]
    for entry in picked:
        move_no = (int(entry.get("ply") or 0) + 1) // 2
        san = entry.get("san") or entry.get("uci") or "?"
        uci = entry.get("uci") or ""
        move_label = f"{san} ({uci})" if uci and uci != san else san
        lines.append(f"- Move {move_no} ({entry.get('color', '?')}): you played {move_label}.")
        reasoning = (entry.get("thinking") or "").strip()
        if not reasoning:
            reasoning = (entry.get("answer") or "").strip()
        if reasoning:
            if len(reasoning) > max_chars:
                reasoning = reasoning[:max_chars].rstrip() + " …"
            lines.append(f"  Your reasoning then: {reasoning}")
        comment = (entry.get("comment") or "").strip()
        if comment:
            lines.append(f"  Your note: {comment}")
    return "\n".join(lines)


def table_talk_text(chat: list[dict[str, Any]] | None, limit: int = 6) -> str:
    """Short transcript of the game chat so the next move remembers what was said."""
    if not chat:
        return ""
    lines: list[str] = []
    for item in chat[-limit:]:
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        role = "Player" if item.get("role") == "user" else "You (AI)"
        suffix = ""
        actions = item.get("actions") if isinstance(item.get("actions"), dict) else {}
        if actions.get("undo") == "accepted":
            suffix = " [you accepted a takeback]"
        elif actions.get("undo") == "refused":
            suffix = " [you declined a takeback]"
        elif actions.get("plan") == "dropped":
            suffix = " [you agreed to drop your old plan]"
        lines.append(f"{role}: {text}{suffix}")
    if not lines:
        return ""
    return "RECENT TABLE TALK (newest last):\n" + "\n".join(lines)


def _thought_text(entry: dict[str, Any]) -> str:
    """The AI's own reasoning for a past move, without the trailing answer JSON."""
    thinking = str(entry.get("thinking") or "").strip()
    if thinking:
        return thinking
    answer = str(entry.get("answer") or "").strip()
    start = answer.rfind("{")
    if start > 0:
        prose = answer[:start].strip()
        if prose:
            return prose
    return answer


def build_conversation_turns(
    cfg: dict[str, Any],
    entries: list[dict[str, Any]],
    chat: list[dict[str, Any]] | None,
    plan_reset_ply: int = 0,
) -> list[dict[str, str]]:
    """Turn the whole game so far into genuine assistant/user conversation turns.

    The AI sees its own past reasoning as its own ``assistant`` messages and the
    player's chat as ``user`` messages. Nothing is summarized: when ``full_context``
    is on, the complete history is carried forward and only bounded by the chat
    cap already applied in ``game.py``.
    """
    play = cfg["play"]
    if not play.get("full_context", True):
        return []

    items: list[tuple[float, int, str, str]] = []
    sequence = 0
    for entry in entries:
        if entry.get("by") != "ai":
            continue
        if int(entry.get("ply") or 0) <= plan_reset_ply:
            continue
        thought = _thought_text(entry)
        comment = str(entry.get("comment") or "").strip()
        if not thought and not comment:
            continue
        ply = int(entry.get("ply") or 0)
        move_no = (ply + 1) // 2
        san = str(entry.get("san") or "").strip() or "?"
        uci = str(entry.get("uci") or "").strip()
        label = f"{san} ({uci})" if uci and uci != san else san
        parts = [f"On move {move_no} I played {label}."]
        if thought:
            parts.append(f"My reasoning then:\n{thought}")
        if comment:
            parts.append(f"My note: {comment}")
        moment = entry.get("at")
        key = float(moment) if isinstance(moment, (int, float)) else float(sequence)
        items.append((key, sequence, "assistant", "\n".join(parts)))
        sequence += 1

    for item in chat or []:
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        role = "assistant" if item.get("role") == "ai" else "user"
        suffix = ""
        actions = item.get("actions") if isinstance(item.get("actions"), dict) else {}
        if actions.get("undo") == "accepted":
            suffix = " [you accepted a takeback]"
        elif actions.get("undo") == "refused":
            suffix = " [you declined a takeback]"
        elif actions.get("plan") == "dropped":
            suffix = " [you agreed to drop your old plan]"
        moment = item.get("at")
        key = float(moment) if isinstance(moment, (int, float)) else float(sequence)
        items.append((key, sequence, role, text + suffix))
        sequence += 1

    # A stable sort keeps the original order when older records have no timestamp.
    items.sort(key=lambda row: (row[0], row[1]))
    merged: list[dict[str, str]] = []
    for _key, _seq, role, content in items:
        if merged and merged[-1]["role"] == role:
            merged[-1]["content"] += "\n\n" + content
        else:
            merged.append({"role": role, "content": content})
    return merged


def plan_handoff_message(
    cfg: dict[str, Any],
    entries: list[dict[str, Any]],
    plan_reset_ply: int = 0,
) -> dict[str, str] | None:
    """Carry the most recent explicit plan into the next thinking turn."""
    if not cfg["play"].get("plan_handoff", True):
        return None
    for entry in reversed(entries):
        if entry.get("by") != "ai":
            continue
        if int(entry.get("ply") or 0) <= plan_reset_ply:
            continue
        plan = str(entry.get("plan") or "").strip()
        if plan:
            return {
                "role": "assistant",
                "content": "MY PLAN FOR MY NEXT MOVE (handoff from my last analysis):\n" + plan,
            }
    return None


def _render(template: str, values: dict[str, str]) -> str:
    result = template
    for key, value in values.items():
        result = result.replace("{{" + key + "}}", value)
    return result


def _output_format(cfg: dict[str, Any], mode: str) -> str:
    prompts = cfg["prompts"]
    legal_rule = "copied from the supplied legal-move list"
    if mode == "vision" and not cfg["vision"]["include_legal_moves"]:
        legal_rule = "in UCI notation that is legal in the current position"
    return _render(prompts["output_format"], {"legal_move_rule": legal_rule})


def _context(
    cfg: dict[str, Any],
    board: Board,
    entries: list[dict[str, Any]],
    level: dict[str, str],
    mode: str,
    chat: list[dict[str, Any]] | None = None,
    plan_reset_ply: int = 0,
) -> dict[str, str]:
    moves = list(board.legal_moves)
    play = cfg["play"]
    vision = cfg["vision"]
    ai_color = color_name(board.turn)
    notes: list[str] = [f"You are playing {ai_color.capitalize()}."]
    if has_promotion(moves):
        notes.append(
            "Promotion note: legal moves ending in q, r, b or n promote a pawn; choose the piece you want "
            "(q=queen, r=rook, b=bishop, n=knight)."
        )
    if board.is_check():
        notes.append("Check: your king is attacked, so your move must resolve the check.")
    history = move_history_text(entries, int(play["history_plies"]))
    legal = legal_moves_text(board, moves)
    return {
        "level_label": level["label"],
        "level_rating": level["rating"],
        "level_instruction": level["instruction"],
        "fen": board.fen(),
        "side_to_move": side_to_move_name(board),
        "move_history": history,
        "previous_plans": previous_plans_text(cfg, entries, plan_reset_ply),
        "table_talk": table_talk_text(chat),
        "ascii_board": ascii_board(board),
        "legal_moves": legal,
        "extra_notes": "\n".join(notes),
        "output_format": _output_format(cfg, mode),
        "vision_board_description": vision_board_description(board, cfg),
        "fen_block": f"Position (FEN):\n{board.fen()}" if vision["include_fen"] else "",
        "legal_moves_block": (
            f"{notes[0]} Your legal moves (UCI (SAN)):\n{legal}"
            if vision["include_legal_moves"]
            else f"{notes[0]} Legal moves are not listed in this harness; you must still name a legal UCI move."
        ),
    }


def build_system_prompt(cfg: dict[str, Any]) -> str:
    return cfg["prompts"]["system"]


def build_user_prompt(
    cfg: dict[str, Any],
    board: Board,
    entries: list[dict[str, Any]],
    level: dict[str, str],
    mode: str,
    chat: list[dict[str, Any]] | None = None,
    plan_reset_ply: int = 0,
) -> str:
    if mode not in ("visionless", "vision"):
        raise ValueError(f"Unsupported mode: {mode}")
    values = _context(cfg, board, entries, level, mode, chat, plan_reset_ply)
    if cfg["play"].get("full_context", True):
        # The full transcript is delivered as real conversation turns instead.
        values["previous_plans"] = ""
        values["table_talk"] = ""
    if mode == "vision" and not cfg["vision"]["include_move_history"]:
        values["move_history"] = "not supplied in this harness"
    template = cfg["prompts"][mode]
    rendered = _render(template, values).strip()
    # Templates without the placeholder still get the memory block appended.
    if values.get("table_talk") and "{{table_talk}}" not in template:
        rendered = f"{rendered}\n\n{values['table_talk']}"
    if values.get("previous_plans") and "{{previous_plans}}" not in template:
        rendered = f"{rendered}\n\n{values['previous_plans']}"
    return rendered


def build_messages(
    cfg: dict[str, Any],
    board: Board,
    entries: list[dict[str, Any]],
    level: dict[str, str],
    mode: str,
    image_data_url: str | None = None,
    chat: list[dict[str, Any]] | None = None,
    plan_reset_ply: int = 0,
) -> list[dict[str, Any]]:
    system = {"role": "system", "content": build_system_prompt(cfg)}
    history = build_conversation_turns(cfg, entries, chat, plan_reset_ply)
    handoff = plan_handoff_message(cfg, entries, plan_reset_ply)
    if handoff is not None:
        history.append(handoff)
    user_prompt = build_user_prompt(cfg, board, entries, level, mode, chat, plan_reset_ply)
    if mode == "vision":
        if not image_data_url:
            raise ValueError("Vision mode requires a rendered board image.")
        content: Any = [
            {
                "type": "image_url",
                "image_url": {"url": image_data_url, "detail": cfg["vision"]["image_detail"]},
            },
            {"type": "text", "text": user_prompt},
        ]
    else:
        content = user_prompt
    return [system, *history, {"role": "user", "content": content}]


MOOD_NOTES = {
    "neutral": "balanced - you judge each request on its merits",
    "generous": "generous - you lean towards granting a takeback or letting the player start fresh unless it is clearly unfair",
    "stubborn": "stubborn and competitive - you lean towards holding your ground and refusing a takeback with a playful 'No undo!' unless the player is very gracious",
}
CHAT_MOODS = ("generous", "stubborn")


def _reply_language(language: str) -> str:
    if language == "fa":
        return 'Persian (Farsi) - write the "reply" value in natural, friendly Persian using Persian script'
    return "English"


def build_chat_messages(
    cfg: dict[str, Any],
    board: Board,
    entries: list[dict[str, Any]],
    level: dict[str, str],
    mode: str,
    chat: list[dict[str, Any]] | None,
    message: str,
    player_color: str,
    plan_reset_ply: int = 0,
    can_undo: bool = False,
    can_undo_ai: bool = False,
    image_data_url: str | None = None,
    language: str = "en",
    mood: str = "neutral",
) -> list[dict[str, Any]]:
    """Build the table-talk conversation with the same AI that is playing the game."""
    prompts = cfg["prompts"]
    ai_color = "black" if player_color == "white" else "white"
    if can_undo:
        undo_status = "Available: the player has a recent move that could be taken back together with your reply."
    else:
        undo_status = "Not available: the player has no move that can be taken back."
    if can_undo_ai:
        ai_undo_status = (
            "Available: your last move was a mistake you may admit to. Set ask_undo to true to ask the player "
            "for permission to take your own move back and think again."
        )
    else:
        ai_undo_status = "Not available: you have not made a move that can be taken back right now."
    reply_language = _reply_language(language)
    mood_note = MOOD_NOTES.get(mood, MOOD_NOTES["neutral"])
    values = {
        "level_label": level["label"],
        "level_rating": level["rating"],
        "level_instruction": level["instruction"],
        "reply_language": reply_language,
        "mood_note": mood_note,
        "fen": board.fen(),
        "side_to_move": side_to_move_name(board),
        "move_history": move_history_text(entries, int(cfg["play"]["history_plies"])),
        "previous_plans": (
            "" if cfg["play"].get("full_context", True) else previous_plans_text(cfg, entries, plan_reset_ply)
        ),
        "ai_color": ai_color.capitalize(),
        "player_color": "White" if player_color == "white" else "Black",
        "undo_status": undo_status,
        "ai_undo_status": ai_undo_status,
        "message": message,
    }
    user_prompt = _render(prompts["chat"], values).strip()
    messages: list[dict[str, Any]] = [{"role": "system", "content": prompts["chat_system"]}]
    if cfg["play"].get("full_context", True):
        messages.extend(build_conversation_turns(cfg, entries, chat, plan_reset_ply))
        handoff = plan_handoff_message(cfg, entries, plan_reset_ply)
        if handoff is not None:
            messages.append(handoff)
    else:
        for item in (chat or [])[-10:]:
            text = str(item.get("text") or "").strip()
            if not text:
                continue
            messages.append({"role": "user" if item.get("role") == "user" else "assistant", "content": text})
    if mode == "vision":
        if not image_data_url:
            raise ValueError("Vision mode requires a rendered board image.")
        content: Any = [
            {
                "type": "image_url",
                "image_url": {"url": image_data_url, "detail": cfg["vision"]["image_detail"]},
            },
            {"type": "text", "text": user_prompt},
        ]
    else:
        content = user_prompt
    messages.append({"role": "user", "content": content})
    return messages


def parse_chat_reply(text: str) -> dict[str, Any]:
    """Extract the JSON chat decision; tolerate plain-text replies from weaker models."""
    raw = (text or "").strip()
    decoder = json.JSONDecoder()
    candidates: list[dict[str, Any]] = []
    for index, char in enumerate(raw):
        if char != "{":
            continue
        try:
            obj, _end = decoder.raw_decode(raw[index:])
        except (ValueError, TypeError):
            continue
        if isinstance(obj, dict) and any(key in obj for key in ("reply", "accept_undo", "drop_plan", "ask_undo")):
            candidates.append(obj)
    reply = ""
    accept_undo = False
    drop_plan = False
    ask_undo = False
    if candidates:
        obj = candidates[-1]
        reply = str(obj.get("reply") or "").strip()
        accept_undo = obj.get("accept_undo") is True
        drop_plan = obj.get("drop_plan") is True
        ask_undo = obj.get("ask_undo") is True
    if not reply:
        cleaned = re.sub(r"```.*?```", "", raw, flags=re.S).strip()
        reply = cleaned or "I'm here — say what's on your mind."
    return {
        "reply": reply[:800],
        "accept_undo": accept_undo,
        "drop_plan": drop_plan,
        "ask_undo": ask_undo,
    }


def parse_endgame_reply(text: str) -> str:
    """Extract the short final one-liner; tolerate plain text or fenced JSON."""
    raw = (text or "").strip()
    decoder = json.JSONDecoder()
    message = ""
    for index, char in enumerate(raw):
        if char != "{":
            continue
        try:
            obj, _end = decoder.raw_decode(raw[index:])
        except (ValueError, TypeError):
            continue
        if isinstance(obj, dict) and "message" in obj:
            message = str(obj.get("message") or "").strip()
    if not message:
        cleaned = re.sub(r"```.*?```", "", raw, flags=re.S).strip()
        cleaned = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", cleaned).strip()
        message = cleaned.strip('"').strip()
    if not message:
        message = "Good game — rematch?"
    return " ".join(message.split())[:280]


def build_endgame_messages(
    cfg: dict[str, Any],
    board: Board,
    entries: list[dict[str, Any]],
    level: dict[str, str],
    status: dict[str, Any],
    player_color: str,
    chat: list[dict[str, Any]] | None = None,
    language: str = "en",
) -> list[dict[str, Any]]:
    """Ask the same AI for a short post-game line reacting to the result."""
    prompts = cfg["prompts"]
    ai_color = "black" if player_color == "white" else "white"
    winner = status.get("winner")
    if winner is None:
        winner_text = "Nobody - the game is a draw"
        ai_outcome = "A draw - honours even, nobody won"
    elif winner == ai_color:
        winner_text = f"You ({ai_color.capitalize()}) - you won"
        ai_outcome = "You won - you get the last laugh"
    else:
        winner_text = f"The player ({player_color}) - the player won"
        ai_outcome = "You lost - your opponent beat you"
    values = {
        "level_label": level["label"],
        "level_rating": level["rating"],
        "level_instruction": level["instruction"],
        "reply_language": _reply_language(language),
        "result": status.get("result") or "1/2-1/2",
        "reason": status.get("reason") or "game over",
        "winner_text": winner_text,
        "ai_outcome": ai_outcome,
        "move_history": move_history_text(entries, int(cfg["play"]["history_plies"])),
        "table_talk": table_talk_text(chat),
        "ai_color": ai_color.capitalize(),
        "player_color": player_color.capitalize(),
    }
    user_prompt = _render(prompts["endgame"], values).strip()
    return [
        {"role": "system", "content": prompts["endgame_system"]},
        {"role": "user", "content": user_prompt},
    ]


def build_retry_prompt(cfg: dict[str, Any], board: Board, error: str) -> str:
    legal = legal_moves_text(board)
    ai_color = color_name(board.turn)
    values = {
        "error": error,
        "legal_moves": legal,
        "output_format": _output_format(cfg, "visionless"),
        "ai_color": ai_color.capitalize(),
    }
    base = _render(cfg["prompts"]["retry"], values)
    return f"You are playing {values['ai_color']}.\n{base}\n\n{values['output_format']}"
