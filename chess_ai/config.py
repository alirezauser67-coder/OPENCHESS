"""Configuration loading and validation for OpenChess."""

from __future__ import annotations

import copy
import json
import os
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = ROOT_DIR / "config.json"
MODES = ("visionless", "vision")
PLAYER_COLORS = ("white", "black")
HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


class ConfigError(ValueError):
    """Raised when config.json is missing fields or has invalid values."""


DEFAULTS: dict[str, Any] = {
    "app": {
        "name": "OpenChess",
        "tagline": "Local AI Chess Arena",
        "host": "127.0.0.1",
        "port": 8080,
        "auto_port": True,
        "port_attempts": 25,
        "log_level": "info",
        "max_games": 60,
    },
    "ai": {
        "provider": "openai-compatible",
        "base_url": "http://127.0.0.1:8080/v1",
        "api_key": "",
        "model": "",
        "temperature": 0.2,
        "top_p": 0.95,
        "max_tokens": 4096,
        "timeout_seconds": 300,
        "connect_timeout_seconds": 5,
        "stream": True,
        "max_retries": 1,
        "extra_body": {},
        "extra_headers": {},
    },
    "modes": {
        "visionless": {
            "enabled": True,
            "label": "Visionless",
            "description": "Text harness. The AI receives the FEN, an ASCII board, move history and the legal moves.",
            "model": "",
            "base_url": "",
            "api_key": "",
        },
        "vision": {
            "enabled": True,
            "label": "Vision",
            "description": "Visual harness. The AI receives a rendered PNG of the board plus the legal moves.",
            "model": "",
            "base_url": "",
            "api_key": "",
        },
    },
    "play": {
        "default_mode": "visionless",
        "default_player_color": "white",
        "default_level": "club",
        "history_plies": 32,
        "remember_plan": True,
        "memory_turns": 3,
        "memory_chars": 1000,
        "full_context": True,
        "plan_handoff": True,
        "ai_can_ask_undo": True,
        "force_undo_enabled": False,
        "levels": [],
    },
    "vision": {
        "board_pixels": 1024,
        "orientation": "white",
        "image_detail": "high",
        "include_legal_moves": True,
        "include_fen": False,
        "include_move_history": True,
        "show_coordinates": True,
        "show_last_move": True,
        "piece_font_path": "",
        "colors": {
            "light": "#f0e2c4",
            "dark": "#76906b",
            "frame": "#211b17",
            "light_label": "#f2e9d8",
            "dark_label": "#2a211c",
            "last_move": "#f2c14e",
            "check": "#d9534f",
        },
    },
    "prompts": {},
    "ui": {
        "show_thinking": True,
        "thinking_open_by_default": True,
        "autoscroll_thinking": True,
        "auto_orient_board": True,
        "sound": True,
        "animations": True,
    },
}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def _need_dict(parent: dict[str, Any], key: str) -> dict[str, Any]:
    value = parent.get(key)
    if not isinstance(value, dict):
        raise ConfigError(f"config.json: '{key}' must be an object.")
    return value


def _need_str(parent: dict[str, Any], key: str, path: str, allow_empty: bool = False) -> str:
    value = parent.get(key)
    if not isinstance(value, str) or (not allow_empty and not value.strip()):
        raise ConfigError(f"config.json: '{path}' must be a non-empty string.")
    return value.strip()


def _need_bool(parent: dict[str, Any], key: str, path: str) -> bool:
    value = parent.get(key)
    if not isinstance(value, bool):
        raise ConfigError(f"config.json: '{path}' must be true or false.")
    return value


def _need_number(
    parent: dict[str, Any],
    key: str,
    path: str,
    minimum: float | None = None,
    maximum: float | None = None,
    integer: bool = False,
) -> float | int:
    value = parent.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"config.json: '{path}' must be a number.")
    if integer and not isinstance(value, int):
        raise ConfigError(f"config.json: '{path}' must be an integer.")
    if minimum is not None and value < minimum:
        raise ConfigError(f"config.json: '{path}' must be >= {minimum}.")
    if maximum is not None and value > maximum:
        raise ConfigError(f"config.json: '{path}' must be <= {maximum}.")
    return value


def _validate_url(value: str, path: str) -> str:
    parsed = urlsplit(value.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ConfigError(f"config.json: '{path}' must be an http(s) URL, for example http://127.0.0.1:8080/v1.")
    return value.strip().rstrip("/")


def validate_config(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ConfigError("config.json must contain a JSON object at the top level.")

    cfg = _deep_merge(DEFAULTS, raw)

    app = _need_dict(cfg, "app")
    app["name"] = _need_str(app, "name", "app.name")
    app["tagline"] = _need_str(app, "tagline", "app.tagline", allow_empty=True)
    app["host"] = _need_str(app, "host", "app.host")
    app["port"] = int(_need_number(app, "port", "app.port", 1, 65535, integer=True))
    app["auto_port"] = _need_bool(app, "auto_port", "app.auto_port")
    app["port_attempts"] = int(_need_number(app, "port_attempts", "app.port_attempts", 1, 500, integer=True))
    app["log_level"] = _need_str(app, "log_level", "app.log_level").lower()
    app["max_games"] = int(_need_number(app, "max_games", "app.max_games", 1, 5000, integer=True))

    ai = _need_dict(cfg, "ai")
    ai["provider"] = _need_str(ai, "provider", "ai.provider")
    ai["base_url"] = _validate_url(_need_str(ai, "base_url", "ai.base_url"), "ai.base_url")
    ai["api_key"] = _need_str(ai, "api_key", "ai.api_key", allow_empty=True)
    ai["model"] = _need_str(ai, "model", "ai.model")
    ai["temperature"] = float(_need_number(ai, "temperature", "ai.temperature", 0, 2))
    ai["top_p"] = float(_need_number(ai, "top_p", "ai.top_p", 0.01, 1))
    ai["max_tokens"] = int(_need_number(ai, "max_tokens", "ai.max_tokens", 16, 131072, integer=True))
    ai["timeout_seconds"] = float(_need_number(ai, "timeout_seconds", "ai.timeout_seconds", 1, 3600))
    ai["connect_timeout_seconds"] = float(
        _need_number(ai, "connect_timeout_seconds", "ai.connect_timeout_seconds", 0.2, 120)
    )
    ai["stream"] = _need_bool(ai, "stream", "ai.stream")
    ai["max_retries"] = int(_need_number(ai, "max_retries", "ai.max_retries", 0, 3, integer=True))
    if not isinstance(ai["extra_body"], dict):
        raise ConfigError("config.json: 'ai.extra_body' must be an object.")
    if not isinstance(ai["extra_headers"], dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in ai["extra_headers"].items()
    ):
        raise ConfigError("config.json: 'ai.extra_headers' must be an object mapping header names to strings.")

    modes = _need_dict(cfg, "modes")
    for mode in MODES:
        mode_cfg = _need_dict(modes, mode)
        mode_cfg["enabled"] = _need_bool(mode_cfg, "enabled", f"modes.{mode}.enabled")
        mode_cfg["label"] = _need_str(mode_cfg, "label", f"modes.{mode}.label")
        mode_cfg["description"] = _need_str(mode_cfg, "description", f"modes.{mode}.description", allow_empty=True)
        mode_cfg["model"] = _need_str(mode_cfg, "model", f"modes.{mode}.model", allow_empty=True)
        base_override = _need_str(mode_cfg, "base_url", f"modes.{mode}.base_url", allow_empty=True)
        mode_cfg["base_url"] = _validate_url(base_override, f"modes.{mode}.base_url") if base_override else ""
        mode_cfg["api_key"] = _need_str(mode_cfg, "api_key", f"modes.{mode}.api_key", allow_empty=True)

    play = _need_dict(cfg, "play")
    play["default_mode"] = _need_str(play, "default_mode", "play.default_mode").lower()
    if play["default_mode"] not in MODES:
        raise ConfigError("config.json: 'play.default_mode' must be 'visionless' or 'vision'.")
    if not modes[play["default_mode"]]["enabled"]:
        raise ConfigError(
            f"config.json: 'play.default_mode' is '{play['default_mode']}' but that mode is disabled. "
            "Enable it or pick another default_mode."
        )
    play["default_player_color"] = _need_str(play, "default_player_color", "play.default_player_color").lower()
    if play["default_player_color"] not in PLAYER_COLORS:
        raise ConfigError("config.json: 'play.default_player_color' must be 'white' or 'black'.")
    play["history_plies"] = int(_need_number(play, "history_plies", "play.history_plies", 0, 400, integer=True))
    play["remember_plan"] = _need_bool(play, "remember_plan", "play.remember_plan")
    play["memory_turns"] = int(_need_number(play, "memory_turns", "play.memory_turns", 0, 8, integer=True))
    play["memory_chars"] = int(_need_number(play, "memory_chars", "play.memory_chars", 100, 4000, integer=True))
    play["full_context"] = _need_bool(play, "full_context", "play.full_context")
    play["plan_handoff"] = _need_bool(play, "plan_handoff", "play.plan_handoff")
    play["ai_can_ask_undo"] = _need_bool(play, "ai_can_ask_undo", "play.ai_can_ask_undo")
    play["force_undo_enabled"] = _need_bool(play, "force_undo_enabled", "play.force_undo_enabled")

    levels = play.get("levels")
    if not isinstance(levels, list) or not levels:
        raise ConfigError("config.json: 'play.levels' must be a non-empty list.")
    clean_levels: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    for index, level in enumerate(levels):
        if not isinstance(level, dict):
            raise ConfigError(f"config.json: 'play.levels[{index}]' must be an object.")
        level_id = _need_str(level, "id", f"play.levels[{index}].id").lower()
        if not re.fullmatch(r"[a-z0-9_-]+", level_id):
            raise ConfigError(f"config.json: level id '{level_id}' may only contain a-z, 0-9, '_' and '-'.")
        if level_id in seen_ids:
            raise ConfigError(f"config.json: duplicate level id '{level_id}'.")
        seen_ids.add(level_id)
        clean_levels.append(
            {
                "id": level_id,
                "label": _need_str(level, "label", f"play.levels[{index}].label"),
                "rating": _need_str(level, "rating", f"play.levels[{index}].rating", allow_empty=True),
                "instruction": _need_str(level, "instruction", f"play.levels[{index}].instruction"),
            }
        )
    play["levels"] = clean_levels
    play["default_level"] = _need_str(play, "default_level", "play.default_level").lower()
    if play["default_level"] not in seen_ids:
        raise ConfigError("config.json: 'play.default_level' does not match any id in 'play.levels'.")

    vision = _need_dict(cfg, "vision")
    vision["board_pixels"] = int(_need_number(vision, "board_pixels", "vision.board_pixels", 256, 2048, integer=True))
    vision["orientation"] = _need_str(vision, "orientation", "vision.orientation").lower()
    if vision["orientation"] not in PLAYER_COLORS:
        raise ConfigError("config.json: 'vision.orientation' must be 'white' or 'black'.")
    vision["image_detail"] = _need_str(vision, "image_detail", "vision.image_detail").lower()
    if vision["image_detail"] not in ("low", "high", "auto"):
        raise ConfigError("config.json: 'vision.image_detail' must be 'low', 'high' or 'auto'.")
    for key in (
        "include_legal_moves",
        "include_fen",
        "include_move_history",
        "show_coordinates",
        "show_last_move",
    ):
        vision[key] = _need_bool(vision, key, f"vision.{key}")
    vision["piece_font_path"] = _need_str(vision, "piece_font_path", "vision.piece_font_path", allow_empty=True)
    colors = _need_dict(vision, "colors")
    for key in ("light", "dark", "frame", "light_label", "dark_label", "last_move", "check"):
        value = _need_str(colors, key, f"vision.colors.{key}")
        if not HEX_COLOR.match(value):
            raise ConfigError(f"config.json: 'vision.colors.{key}' must be a hex colour such as #f0e2c4.")
        colors[key] = value

    prompts = _need_dict(cfg, "prompts")
    for key in ("system", "output_format", "visionless", "vision", "retry", "chat_system", "chat", "endgame_system", "endgame"):
        prompts[key] = _need_str(prompts, key, f"prompts.{key}")

    ui = _need_dict(cfg, "ui")
    for key in (
        "show_thinking",
        "thinking_open_by_default",
        "autoscroll_thinking",
        "auto_orient_board",
        "sound",
        "animations",
    ):
        ui[key] = _need_bool(ui, key, f"ui.{key}")

    return cfg


def resolve_config_path(path: str | os.PathLike[str] | None = None) -> Path:
    """Return the active config.json path (explicit, env var, or bundled default)."""
    return Path(path or os.environ.get("OPENCHESS_CONFIG") or DEFAULT_CONFIG_PATH)


def load_config(path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """Load, validate and return config.json (or OPENCHESS_CONFIG)."""
    chosen = resolve_config_path(path)
    try:
        text = chosen.read_text(encoding="utf-8-sig")
    except FileNotFoundError as exc:
        raise ConfigError(f"Config file not found: {chosen}") from exc
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{chosen.name} is not valid JSON: {exc.msg} (line {exc.lineno}, column {exc.colno}).") from exc
    if isinstance(raw, dict) and not raw.get("prompts"):
        # Prompt templates live in prompts.json next to config.json; an inline
        # "prompts" object in config.json still works and overrides it.
        prompts_path = chosen.parent / "prompts.json"
        try:
            prompts_text = prompts_path.read_text(encoding="utf-8-sig")
        except FileNotFoundError as exc:
            raise ConfigError(f"Prompt templates not found: {prompts_path}") from exc
        try:
            raw["prompts"] = json.loads(prompts_text)
        except json.JSONDecodeError as exc:
            raise ConfigError(
                f"{prompts_path.name} is not valid JSON: {exc.msg} (line {exc.lineno}, column {exc.colno})."
            ) from exc
    return validate_config(raw)


def resolve_provider(cfg: dict[str, Any], mode: str) -> dict[str, str]:
    """Return the effective provider settings for one mode, falling back to ai.*."""
    if mode not in MODES:
        raise ValueError(f"Unknown mode: {mode}")
    ai = cfg["ai"]
    mode_cfg = cfg["modes"][mode]
    return {
        "mode": mode,
        "label": mode_cfg["label"],
        "base_url": (mode_cfg["base_url"] or ai["base_url"]).rstrip("/"),
        "model": mode_cfg["model"] or ai["model"],
        "api_key": mode_cfg["api_key"] or ai["api_key"],
    }


def safe_url(url: str) -> str:
    """Hide credentials if a URL happens to include them."""
    parsed = urlsplit(url)
    if parsed.username or parsed.password:
        host = parsed.hostname or ""
        if parsed.port:
            host = f"{host}:{parsed.port}"
        parsed = parsed._replace(netloc=host)
    return urlunsplit(parsed)


def get_level(cfg: dict[str, Any], level_id: str | None = None) -> dict[str, str]:
    wanted = (level_id or cfg["play"]["default_level"]).lower()
    for level in cfg["play"]["levels"]:
        if level["id"] == wanted:
            return level
    raise KeyError(wanted)


def public_config(cfg: dict[str, Any]) -> dict[str, Any]:
    """Browser-safe view: no API keys, headers, prompts or raw provider secrets."""
    modes: dict[str, Any] = {}
    for mode in MODES:
        mode_cfg = cfg["modes"][mode]
        provider = resolve_provider(cfg, mode)
        modes[mode] = {
            "key": mode,
            "enabled": mode_cfg["enabled"],
            "label": mode_cfg["label"],
            "description": mode_cfg["description"],
            "model": provider["model"],
            "base_url": safe_url(provider["base_url"]),
        }
    return {
        "app": {"name": cfg["app"]["name"], "tagline": cfg["app"]["tagline"]},
        "defaults": {
            "mode": cfg["play"]["default_mode"],
            "player_color": cfg["play"]["default_player_color"],
            "level": cfg["play"]["default_level"],
        },
        "modes": modes,
        "ai": {
            "max_tokens": cfg["ai"]["max_tokens"],
            "temperature": cfg["ai"]["temperature"],
            "top_p": cfg["ai"]["top_p"],
        },
        "levels": [{"id": lv["id"], "label": lv["label"], "rating": lv["rating"]} for lv in cfg["play"]["levels"]],
        "ui": dict(cfg["ui"]),
        "memory": {
            "remember_plan": cfg["play"]["remember_plan"],
            "memory_turns": cfg["play"]["memory_turns"],
            "memory_chars": cfg["play"]["memory_chars"],
            "full_context": cfg["play"]["full_context"],
            "plan_handoff": cfg["play"]["plan_handoff"],
            "ai_can_ask_undo": cfg["play"]["ai_can_ask_undo"],
            "force_undo_enabled": cfg["play"]["force_undo_enabled"],
        },
        "config_file": "config.json",
    }


SETTINGS_SECTIONS = ("ai", "modes", "memory", "ui")


def _apply_bool_patch(patch: dict[str, Any], key: str, path: str, target: dict[str, Any]) -> None:
    if key not in patch:
        return
    value = patch[key]
    if not isinstance(value, bool):
        raise ConfigError(f"settings: '{path}' must be true or false.")
    target[key] = value


def apply_settings(cfg: dict[str, Any], payload: Any) -> dict[str, Any]:
    """Apply a partial settings update from the web UI and return a validated config copy."""
    if not isinstance(payload, dict):
        raise ConfigError("settings: the request body must be a JSON object.")
    unknown_sections = [key for key in payload if key not in SETTINGS_SECTIONS]
    if unknown_sections:
        raise ConfigError(f"settings: unknown section '{unknown_sections[0]}'.")

    updated = copy.deepcopy(cfg)

    if "ai" in payload:
        ai_patch = payload["ai"]
        if not isinstance(ai_patch, dict):
            raise ConfigError("settings: 'ai' must be an object.")
        unknown = [key for key in ai_patch if key not in ("max_tokens", "temperature", "top_p")]
        if unknown:
            raise ConfigError(f"settings: 'ai.{unknown[0]}' cannot be changed here.")
        if "max_tokens" in ai_patch:
            value = ai_patch["max_tokens"]
            if isinstance(value, bool) or not isinstance(value, int):
                raise ConfigError("settings: 'ai.max_tokens' must be a whole number.")
            if not 16 <= value <= 131072:
                raise ConfigError("settings: 'ai.max_tokens' must be between 16 and 131072.")
            updated["ai"]["max_tokens"] = value
        if "temperature" in ai_patch:
            value = ai_patch["temperature"]
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ConfigError("settings: 'ai.temperature' must be a number.")
            if not 0 <= value <= 2:
                raise ConfigError("settings: 'ai.temperature' must be between 0 and 2.")
            updated["ai"]["temperature"] = float(value)
        if "top_p" in ai_patch:
            value = ai_patch["top_p"]
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ConfigError("settings: 'ai.top_p' must be a number.")
            if not 0.01 <= value <= 1:
                raise ConfigError("settings: 'ai.top_p' must be between 0.01 and 1.")
            updated["ai"]["top_p"] = float(value)

    if "modes" in payload:
        modes_patch = payload["modes"]
        if not isinstance(modes_patch, dict):
            raise ConfigError("settings: 'modes' must be an object.")
        for mode, changes in modes_patch.items():
            if mode not in MODES:
                raise ConfigError(f"settings: unknown harness '{mode}'.")
            if not isinstance(changes, dict):
                raise ConfigError(f"settings: 'modes.{mode}' must be an object.")
            unknown = [key for key in changes if key != "enabled"]
            if unknown:
                raise ConfigError(f"settings: 'modes.{mode}.{unknown[0]}' cannot be changed here.")
            _apply_bool_patch(changes, "enabled", f"modes.{mode}.enabled", updated["modes"][mode])

    if "memory" in payload:
        memory_patch = payload["memory"]
        if not isinstance(memory_patch, dict):
            raise ConfigError("settings: 'memory' must be an object.")
        unknown = [
            key for key in memory_patch
            if key not in (
                "remember_plan", "memory_turns", "memory_chars", "full_context",
                "plan_handoff", "ai_can_ask_undo", "force_undo_enabled",
            )
        ]
        if unknown:
            raise ConfigError(f"settings: unknown memory option '{unknown[0]}'.")
        for bool_key in ("remember_plan", "full_context", "plan_handoff", "ai_can_ask_undo", "force_undo_enabled"):
            _apply_bool_patch(memory_patch, bool_key, f"memory.{bool_key}", updated["play"])
        for key in ("memory_turns", "memory_chars"):
            if key not in memory_patch:
                continue
            value = memory_patch[key]
            if isinstance(value, bool) or not isinstance(value, int):
                raise ConfigError(f"settings: 'memory.{key}' must be a whole number.")
            updated["play"][key] = value

    if "ui" in payload:
        ui_patch = payload["ui"]
        if not isinstance(ui_patch, dict):
            raise ConfigError("settings: 'ui' must be an object.")
        unknown = [key for key in ui_patch if key not in DEFAULTS["ui"]]
        if unknown:
            raise ConfigError(f"settings: unknown interface option '{unknown[0]}'.")
        for key in DEFAULTS["ui"]:
            _apply_bool_patch(ui_patch, key, f"ui.{key}", updated["ui"])

    enabled_modes = [mode for mode in MODES if updated["modes"][mode]["enabled"]]
    if not enabled_modes:
        raise ConfigError("settings: keep at least one harness enabled (Visionless or Vision).")
    if not updated["modes"][updated["play"]["default_mode"]]["enabled"]:
        updated["play"]["default_mode"] = enabled_modes[0]

    return validate_config(updated)


def dump_config(cfg: dict[str, Any]) -> str:
    """Render the config.json sections in the same compact layout used by the repo."""
    def j(value: Any) -> str:
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        return json.dumps(value, ensure_ascii=False)

    def j_inline(value: Any) -> str:
        if isinstance(value, dict):
            if not value:
                return "{}"
            inner = ", ".join(f"{json.dumps(key, ensure_ascii=False)}: {j(item)}" for key, item in value.items())
            return "{ " + inner + " }"
        return j(value)

    def keyed(name: str, value: Any) -> str:
        return f"{j(name)}: {j(value)}"

    app = cfg["app"]
    ai = cfg["ai"]
    play = cfg["play"]
    vision = cfg["vision"]
    ui = cfg["ui"]

    lines = ["{"]
    lines.append('  "app": {')
    lines.append(",\n".join(f"    {keyed(key, app[key])}" for key in (
        "name", "tagline", "host", "port", "auto_port", "port_attempts", "log_level", "max_games"
    )))
    lines.append("  },")
    lines.append("")

    lines.append('  "ai": {')
    lines.append(",\n".join(f"    {keyed(key, ai[key])}" for key in (
        "provider", "base_url", "api_key", "model", "temperature", "top_p", "max_tokens",
        "timeout_seconds", "connect_timeout_seconds", "stream", "max_retries", "extra_body", "extra_headers",
    )))
    lines.append("  },")
    lines.append("")

    mode_keys = ("enabled", "model", "base_url", "api_key")
    lines.append('  "modes": {')
    lines.append(",\n".join(
        f"    {j(mode)}: {j_inline({key: cfg['modes'][mode][key] for key in mode_keys})}" for mode in MODES
    ))
    lines.append("  },")
    lines.append("")

    lines.append('  "play": {')
    play_scalar_keys = (
        "default_mode", "default_player_color", "default_level", "history_plies",
        "remember_plan", "memory_turns", "memory_chars", "full_context", "plan_handoff",
        "ai_can_ask_undo", "force_undo_enabled",
    )
    lines.append(",\n".join(f"    {keyed(key, play[key])}" for key in play_scalar_keys) + ",")
    lines.append('    "levels": [')
    level_lines = [f"      {j_inline(level)}" for level in play["levels"]]
    lines.append(",\n".join(level_lines))
    lines.append("    ]")
    lines.append("  },")
    lines.append("")

    lines.append('  "vision": {')
    vision_keys = (
        "board_pixels", "orientation", "image_detail", "include_legal_moves", "include_fen",
        "include_move_history", "show_coordinates", "show_last_move", "piece_font_path",
    )
    lines.append(",\n".join(f"    {keyed(key, vision[key])}" for key in vision_keys) + ",")
    lines.append(f'    "colors": {j_inline(vision["colors"])}')
    lines.append("  },")
    lines.append("")

    lines.append('  "ui": {')
    lines.append(",\n".join(f"    {keyed(key, ui[key])}" for key in (
        "show_thinking", "thinking_open_by_default", "autoscroll_thinking",
        "auto_orient_board", "sound", "animations",
    )))
    lines.append("  }")
    lines.append("}")
    return "\n".join(lines) + "\n"


def save_config(cfg: dict[str, Any], path: str | os.PathLike[str]) -> None:
    """Write config.json atomically (prompt templates stay in prompts.json)."""
    chosen = Path(path)
    text = dump_config(cfg)
    tmp = chosen.with_name(chosen.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, chosen)
