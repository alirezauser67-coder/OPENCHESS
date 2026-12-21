"""Server-side chess board image rendering for the Vision harness."""

from __future__ import annotations

import base64
import io
import os
import sys
from functools import lru_cache
from pathlib import Path
from typing import Any

import chess
from PIL import Image, ImageColor, ImageDraw, ImageFont

# Traditional diagram glyphs: outlined glyphs for White, filled glyphs for Black.
SYMBOL_GLYPHS: dict[str, dict[str, str]] = {
    "white": {"K": "\u2654", "Q": "\u2655", "R": "\u2656", "B": "\u2657", "N": "\u2658", "P": "\u2659"},
    "black": {"K": "\u265a", "Q": "\u265b", "R": "\u265c", "B": "\u265d", "N": "\u265e", "P": "\u265f"},
}

UNICODE_PIECES: dict[str, str] = {
    "K": "\u2654", "Q": "\u2655", "R": "\u2656", "B": "\u2657", "N": "\u2658", "P": "\u2659",
    "k": "\u265a", "q": "\u265b", "r": "\u265c", "b": "\u265d", "n": "\u265e", "p": "\u265f",
}

SYMBOL_FONT_CANDIDATES = (
    r"C:\Windows\Fonts\seguisym.ttf",
    r"C:\Windows\Fonts\segoeuisym.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansSymbols2-Regular.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansSymbols-Regular.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSerif.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
    "/System/Library/Fonts/Apple Symbols.ttf",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
)

TEXT_FONT_CANDIDATES = (
    r"C:\Windows\Fonts\segoeuib.ttf",
    r"C:\Windows\Fonts\segoeui.ttf",
    r"C:\Windows\Fonts\arialbd.ttf",
    r"C:\Windows\Fonts\arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "/Library/Fonts/Arial.ttf",
)


def _rgb(value: str) -> tuple[int, int, int]:
    return ImageColor.getrgb(value)


def _mix(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))  # type: ignore[return-value]


def _supports_chess_glyphs(path: str) -> bool:
    if not os.path.isfile(path):
        return False
    try:
        from fontTools.ttLib import TTFont  # type: ignore

        font = TTFont(path, lazy=True)
        cmap = font.getBestCmap() or {}
        needed = [0x2654, 0x2655, 0x2656, 0x2657, 0x2658, 0x2659, 0x265A, 0x265E, 0x265F]
        return all(codepoint in cmap for codepoint in needed)
    except Exception:
        # Best-effort fallback when fontTools is unavailable.
        try:
            font = ImageFont.truetype(path, 48)
            fallback = bytes(font.getmask("\ue000"))
            return any(bytes(font.getmask(chr(cp))) != fallback for cp in (0x2654, 0x265E, 0x265F))
        except Exception:
            return False


@lru_cache(maxsize=16)
def _symbol_font_path(configured: str = "") -> str | None:
    if configured:
        candidate = str(Path(configured).expanduser())
        if not os.path.isfile(candidate):
            raise FileNotFoundError(f"vision.piece_font_path does not exist: {candidate}")
        if not _supports_chess_glyphs(candidate):
            raise ValueError(f"vision.piece_font_path has no chess glyphs (U+2654-U+265F): {candidate}")
        return candidate

    project_font = Path(__file__).resolve().parent.parent / "assets" / "fonts" / "DejaVuSans.ttf"
    for candidate in (str(project_font), *SYMBOL_FONT_CANDIDATES):
        if _supports_chess_glyphs(candidate):
            return candidate
    return None


@lru_cache(maxsize=16)
def _text_font_path() -> str | None:
    for candidate in TEXT_FONT_CANDIDATES:
        if os.path.isfile(candidate):
            return candidate
    return None


@lru_cache(maxsize=64)
def _truetype(path: str | None, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    if path:
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            pass
    return ImageFont.load_default()


def _display_position(square: chess.Square, orientation: str) -> tuple[int, int]:
    """Return (column, row) on the rendered board, row 0 is the top row."""
    file_index = chess.square_file(square)
    rank_index = chess.square_rank(square)
    if orientation == "black":
        return 7 - file_index, rank_index
    return file_index, 7 - rank_index


def _square_rect(square: chess.Square, orientation: str, frame: int, square_size: int) -> tuple[int, int, int, int]:
    col, row = _display_position(square, orientation)
    x0 = frame + col * square_size
    y0 = frame + row * square_size
    return x0, y0, x0 + square_size, y0 + square_size


def render_board_image(
    board: chess.Board,
    cfg: dict[str, Any],
    last_move: dict[str, Any] | None = None,
) -> Image.Image:
    """Render the given board as a crisp PNG-ready PIL image."""
    vision = cfg["vision"]
    colors = vision["colors"]
    size = int(vision["board_pixels"])
    orientation = vision["orientation"]

    frame = max(10, round(size * 7 / 128))
    square = (size - 2 * frame) // 8
    total = 2 * frame + 8 * square

    light = _rgb(colors["light"])
    dark = _rgb(colors["dark"])
    frame_color = _rgb(colors["frame"])
    label_color = _rgb(colors["light_label"])
    last_move_color = _rgb(colors["last_move"])
    check_color = _rgb(colors["check"])

    image = Image.new("RGB", (total, total), frame_color)
    draw = ImageDraw.Draw(image, "RGBA")

    # Soft frame edge for a finished, physical-board feel.
    edge = max(6, total // 80)
    draw.rounded_rectangle(
        (1, 1, total - 2, total - 2),
        radius=edge,
        outline=(*_mix(frame_color, (255, 255, 255), 0.16), 255),
        width=max(1, total // 512),
    )

    # Squares.
    for row in range(8):
        for col in range(8):
            if orientation == "black":
                file_index, rank_index = 7 - col, row
            else:
                file_index, rank_index = col, 7 - row
            is_dark = (file_index + rank_index) % 2 == 0  # a1 is a dark square
            base = dark if is_dark else light
            x0 = frame + col * square
            y0 = frame + row * square
            draw.rectangle((x0, y0, x0 + square - 1, y0 + square - 1), fill=base)
            # Very light top-to-bottom sheen adds depth without hurting clarity.
            draw.rectangle((x0, y0, x0 + square - 1, y0 + max(1, square // 2)), fill=(255, 255, 255, 10))
            draw.rectangle((x0, y0 + square // 2, x0 + square - 1, y0 + square - 1), fill=(0, 0, 0, 8))

    # Last-move highlight.
    if vision["show_last_move"] and last_move:
        for key in ("from", "to"):
            name = last_move.get(key)
            if not isinstance(name, str):
                continue
            try:
                square_index = chess.parse_square(name)
            except ValueError:
                continue
            x0, y0, x1, y1 = _square_rect(square_index, orientation, frame, square)
            draw.rectangle((x0, y0, x1 - 1, y1 - 1), fill=(*last_move_color, 102))
            inset = max(2, square // 24)
            draw.rectangle(
                (x0 + inset, y0 + inset, x1 - 1 - inset, y1 - 1 - inset),
                outline=(*last_move_color, 190),
                width=max(2, square // 42),
            )

    # Check highlight on the king that is under attack.
    if board.is_check():
        king_square = board.king(board.turn)
        if king_square is not None:
            x0, y0, x1, y1 = _square_rect(king_square, orientation, frame, square)
            draw.rectangle((x0, y0, x1 - 1, y1 - 1), fill=(*check_color, 108))
            draw.rectangle(
                (x0 + 3, y0 + 3, x1 - 4, y1 - 4),
                outline=(*check_color, 220),
                width=max(2, square // 36),
            )

    # Coordinates: files along the bottom, ranks along the left.
    if vision["show_coordinates"]:
        text_path = _text_font_path()
        label_size = max(9, round(frame * 0.42))
        label_font = _truetype(text_path, label_size)
        files = "abcdefgh" if orientation == "white" else "hgfedcba"
        ranks = "87654321" if orientation == "white" else "12345678"
        label_inset = round(frame * 0.48)
        for col, letter in enumerate(files):
            x = frame + col * square + square / 2
            y = frame + 8 * square + label_inset
            draw.text((x, y), letter, font=label_font, fill=label_color, anchor="mm")
        for row, number in enumerate(ranks):
            x = label_inset
            y = frame + row * square + square / 2
            draw.text((x, y), number, font=label_font, fill=label_color, anchor="mm")

    # Pieces.
    symbol_path = _symbol_font_path(vision.get("piece_font_path", ""))
    piece_font_size = max(14, round(square * 0.88))
    label_font_size = max(12, round(square * 0.46))
    piece_font = _truetype(symbol_path, piece_font_size) if symbol_path else None
    piece_label_font = _truetype(_text_font_path(), label_font_size)

    for row in range(8):
        for col in range(8):
            if orientation == "black":
                file_index, rank_index = 7 - col, row
            else:
                file_index, rank_index = col, 7 - row
            piece = board.piece_at(chess.square(file_index, rank_index))
            if piece is None:
                continue
            x0 = frame + col * square
            y0 = frame + row * square
            color_name = "white" if piece.color == chess.WHITE else "black"
            if piece_font is not None:
                glyph = SYMBOL_GLYPHS[color_name][piece.symbol().upper()]
                if color_name == "white":
                    fill = (255, 250, 239)
                    stroke = (43, 34, 28)
                    stroke_width = max(2, round(square * 0.032))
                else:
                    fill = (28, 24, 21)
                    stroke = (247, 239, 222)
                    stroke_width = max(1, round(square * 0.018))
                bbox = piece_font.getbbox(glyph, stroke_width=stroke_width)
                glyph_w = bbox[2] - bbox[0]
                glyph_h = bbox[3] - bbox[1]
                tx = x0 + (square - glyph_w) / 2 - bbox[0]
                ty = y0 + (square - glyph_h) / 2 - bbox[1] + square * 0.012
                draw.text(
                    (tx, ty),
                    glyph,
                    font=piece_font,
                    fill=fill,
                    stroke_width=stroke_width,
                    stroke_fill=stroke,
                )
            else:
                # Lettered tokens are a readable fallback when no chess-symbol font exists.
                radius = square * 0.34
                cx = x0 + square / 2
                cy = y0 + square / 2
                if color_name == "white":
                    fill, outline, ink = (255, 250, 239), (43, 34, 28), (43, 34, 28)
                else:
                    fill, outline, ink = (28, 24, 21), (247, 239, 222), (247, 239, 222)
                draw.ellipse(
                    (cx - radius, cy - radius, cx + radius, cy + radius),
                    fill=fill,
                    outline=outline,
                    width=max(2, round(square * 0.035)),
                )
                draw.text((cx, cy), piece.symbol().upper(), font=piece_label_font, fill=ink, anchor="mm")

    return image


def board_png_bytes(board: chess.Board, cfg: dict[str, Any], last_move: dict[str, Any] | None = None) -> bytes:
    image = render_board_image(board, cfg, last_move)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def board_data_url(board: chess.Board, cfg: dict[str, Any], last_move: dict[str, Any] | None = None) -> str:
    encoded = base64.b64encode(board_png_bytes(board, cfg, last_move)).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def vision_board_description(board: chess.Board, cfg: dict[str, Any]) -> str:
    """Human-readable facts about how the rendered diagram is laid out."""
    orientation = cfg["vision"]["orientation"]
    colors = cfg["vision"]["colors"]
    if orientation == "black":
        layout = (
            "Black is at the bottom and White is at the top. Files run h-a from left to right "
            "along the bottom edge; ranks run 8-1 from bottom to top along the left edge."
        )
    else:
        layout = (
            "White is at the bottom and Black is at the top. Files run a-h from left to right "
            "along the bottom edge; ranks run 1-8 from bottom to top along the left edge."
        )
    parts = [
        layout,
        f"Light squares are painted {colors['light']} and dark squares are painted {colors['dark']} (a1 is dark).",
        "White pieces use cream-coloured outlined chess glyphs with dark borders; "
        "Black pieces use dark filled chess glyphs with light borders.",
    ]
    if cfg["vision"]["show_coordinates"]:
        parts.append("File letters and rank numbers are printed in the frame around the board.")
    if cfg["vision"]["show_last_move"]:
        parts.append("The previous move's from- and to-squares are highlighted with a golden tint.")
        if board.move_stack:
            parts.append("Before the first move no square is highlighted.")
    else:
        parts.append("No move highlights are drawn.")
    parts.append("If a king is in check, its square is tinted red.")
    return " ".join(parts)
