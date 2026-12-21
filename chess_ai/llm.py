"""OpenAI-compatible streaming client plus robust chess-move extraction."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, AsyncIterator
from urllib.parse import urlsplit, urlunsplit

import chess
import httpx

VISION_HINT = (
    "The configured vision model/server did not accept the image. Start your local AI with its "
    "vision encoder enabled, point modes.vision at a vision-capable model in config.json, set "
    "modes.vision.enabled to false, or play in Visionless mode."
)


class AIClientError(Exception):
    """An error that is safe and useful to show in the browser."""

    def __init__(self, code: str, message: str, hint: str = "", detail: str = "", status: int | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint
        self.detail = detail
        self.status = status

    def event(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"type": "error", "code": self.code, "message": self.message, "hint": self.hint}
        if self.detail:
            payload["detail"] = self.detail
        return payload


def chat_completions_url(base_url: str) -> str:
    base = base_url.rstrip("/")
    if base.endswith("/chat/completions"):
        return base
    return f"{base}/chat/completions"


def models_url(base_url: str) -> str:
    base = base_url.rstrip("/")
    if base.endswith("/chat/completions"):
        base = base[: -len("/chat/completions")]
    return f"{base}/models"


def _display_url(url: str) -> str:
    parsed = urlsplit(url)
    if parsed.username or parsed.password:
        host = parsed.hostname or ""
        if parsed.port:
            host = f"{host}:{parsed.port}"
        parsed = parsed._replace(netloc=host)
    return urlunsplit(parsed)


def _as_text(value: Any) -> str:
    """Normalise the many shapes of content/reasoning values used by OpenAI-like servers."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts: list[str] = []
        for item in value:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                text = item.get("text")
                if text is None:
                    text = item.get("content")
                if isinstance(text, str):
                    parts.append(text)
        return "".join(parts)
    if isinstance(value, dict):
        text = value.get("text")
        if text is None:
            text = value.get("content")
        return text if isinstance(text, str) else ""
    return ""


def _reasoning_text(part: dict[str, Any]) -> str:
    for key in ("reasoning_content", "reasoning", "thinking"):
        if part.get(key):
            text = _as_text(part.get(key))
            if text:
                return text
    return ""


class ThinkTagSplitter:
    """Splits inline ... reasoning tags out of ordinary content streams.

    Many reasoning models expose a separate reasoning_content field; others put
    their thoughts inside content wrapped in think tags. Both are supported.
    """

    OPEN_TAG = "<" + "think" + ">"
    CLOSE_TAG = "</" + "think" + ">"

    def __init__(self) -> None:
        self.buffer = ""
        self.in_think = False

    @staticmethod
    def _held_suffix(buffer: str, tag: str) -> int:
        """Length of the longest suffix of buffer that is a proper prefix of tag."""
        for length in range(min(len(buffer), len(tag) - 1), 0, -1):
            if buffer.endswith(tag[:length]):
                return length
        return 0

    def feed(self, text: str) -> list[tuple[str, str]]:
        if not text:
            return []
        self.buffer += text
        events: list[tuple[str, str]] = []
        while self.buffer:
            if self.in_think:
                index = self.buffer.find(self.CLOSE_TAG)
                if index >= 0:
                    if index:
                        events.append(("thinking", self.buffer[:index]))
                    self.buffer = self.buffer[index + len(self.CLOSE_TAG):]
                    self.in_think = False
                    continue
                hold = self._held_suffix(self.buffer, self.CLOSE_TAG)
                emit_len = len(self.buffer) - hold
                if emit_len > 0:
                    events.append(("thinking", self.buffer[:emit_len]))
                self.buffer = self.buffer[emit_len:]
                break
            index = self.buffer.find(self.OPEN_TAG)
            if index >= 0:
                if index:
                    events.append(("answer", self.buffer[:index]))
                self.buffer = self.buffer[index + len(self.OPEN_TAG):]
                self.in_think = True
                continue
            hold = self._held_suffix(self.buffer, self.OPEN_TAG)
            emit_len = len(self.buffer) - hold
            if emit_len > 0:
                events.append(("answer", self.buffer[:emit_len]))
            self.buffer = self.buffer[emit_len:]
            break
        return events

    def flush(self) -> list[tuple[str, str]]:
        if not self.buffer:
            return []
        kind = "thinking" if self.in_think else "answer"
        remaining, self.buffer = self.buffer, ""
        return [(kind, remaining)]


# ---------------------------------------------------------------------------
# Streaming client
# ---------------------------------------------------------------------------

def _error_message_from_payload(payload: Any) -> str:
    if not isinstance(payload, dict):
        return ""
    error = payload.get("error")
    if isinstance(error, dict):
        for key in ("message", "detail", "code", "type"):
            value = error.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        return json.dumps(error, ensure_ascii=False)
    if isinstance(error, str):
        return error
    for key in ("message", "detail"):
        value = payload.get(key)
        if isinstance(value, str):
            return value
    return ""


def _error_from_response(status: int, body_text: str, provider: dict[str, str], mode: str) -> AIClientError:
    message = ""
    try:
        payload = json.loads(body_text)
    except Exception:
        payload = None
    message = _error_message_from_payload(payload) or (body_text or "").strip()[:600]
    lower = message.lower()
    detail = message[:1200]
    if status in (401, 403):
        return AIClientError(
            "ai_auth",
            f"The local AI server rejected the credentials (HTTP {status})." + (f" {message}" if message else ""),
            "Check ai.api_key (or modes.<mode>.api_key) in config.json.",
            detail,
            status,
        )
    if status == 404:
        return AIClientError(
            "ai_endpoint",
            f"The AI endpoint was not found (HTTP 404). {message}".strip(),
            "Check ai.base_url in config.json. It should point to an OpenAI-compatible API such as http://127.0.0.1:8080/v1.",
            detail,
            status,
        )
    if status == 429:
        return AIClientError(
            "ai_rate_limit",
            f"The local AI server is busy (HTTP 429). {message}".strip(),
            "Wait a moment and press Retry AI move.",
            detail,
            status,
        )
    if mode == "vision" and (
        status == 400
        or "vision" in lower
        or "image" in lower
        or "multimodal" in lower
        or "encoder" in lower
    ):
        return AIClientError(
            "vision_unsupported",
            f"The vision request was rejected (HTTP {status})." + (f" {message}" if message else ""),
            VISION_HINT,
            detail,
            status,
        )
    if status >= 500:
        return AIClientError(
            "ai_server_error",
            f"The local AI server returned an error (HTTP {status})." + (f" {message}" if message else ""),
            "Check the local AI server console; it may be overloaded or the model may have failed to load.",
            detail,
            status,
        )
    return AIClientError(
        "ai_request_failed",
        f"The local AI server rejected the request (HTTP {status})." + (f" {message}" if message else ""),
        "Check the model name and provider settings in config.json.",
        detail,
        status,
    )


def _connection_error(exc: Exception, base_url: str) -> AIClientError:
    shown = _display_url(base_url)
    if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)):
        return AIClientError(
            "ai_unreachable",
            f"Could not reach the local AI at {shown}.",
            "Make sure your local OpenAI-compatible server is running, then refresh the connection status or press Retry AI move.",
        )
    if isinstance(exc, httpx.TimeoutException):
        return AIClientError(
            "ai_timeout",
            f"The local AI at {shown} took too long to respond.",
            "The model may still be loading, or ai.timeout_seconds in config.json may be too low.",
        )
    return AIClientError(
        "ai_network",
        f"The connection to the local AI at {shown} was interrupted.",
        "Check the local AI server and press Retry AI move.",
        detail=f"{type(exc).__name__}: {str(exc)[:300]}",
    )


def _consume_chunk(
    chunk: Any,
    splitter: ThinkTagSplitter | None,
    collector: dict[str, Any],
    provider: dict[str, str],
) -> list[tuple[str, str]]:
    if not isinstance(chunk, dict):
        return []
    if chunk.get("error"):
        message = _error_message_from_payload(chunk) or "Unknown error from the AI server."
        if provider["mode"] == "vision" and any(word in message.lower() for word in ("vision", "image", "encoder")):
            raise AIClientError(
                "vision_unsupported",
                f"The vision request was rejected: {message}",
                VISION_HINT,
                message[:1200],
            )
        raise AIClientError(
            "ai_server_error",
            f"The local AI server reported an error: {message}",
            "Check the local AI server console and try again.",
            message[:1200],
        )
    usage = chunk.get("usage")
    if isinstance(usage, dict):
        collector["usage"] = usage
    choices = chunk.get("choices")
    if not isinstance(choices, list) or not choices:
        return []
    choice = choices[0]
    if not isinstance(choice, dict):
        return []
    finish_reason = choice.get("finish_reason")
    if finish_reason:
        collector["finish_reason"] = finish_reason
    part = choice.get("delta")
    if not isinstance(part, dict):
        part = choice.get("message")
    if not isinstance(part, dict):
        return []
    events: list[tuple[str, str]] = []
    reasoning = _reasoning_text(part)
    if reasoning:
        events.append(("thinking", reasoning))
    content = _as_text(part.get("content"))
    if content:
        if splitter is not None:
            events.extend(splitter.feed(content))
        else:
            events.append(("answer", content))
    return events


async def stream_completion(
    provider: dict[str, str],
    messages: list[dict[str, Any]],
    ai_cfg: dict[str, Any],
    collector: dict[str, Any],
) -> AsyncIterator[dict[str, Any]]:
    """Stream a chat completion, yielding {'type': 'thinking'|'answer', 'delta': ...} events.

    The collector receives joined reasoning, answer text, usage and finish_reason.
    """
    base_url = provider["base_url"]
    url = chat_completions_url(base_url)
    headers: dict[str, str] = {"Content-Type": "application/json", "Accept": "text/event-stream, application/json"}
    for key, value in (ai_cfg.get("extra_headers") or {}).items():
        headers[str(key)] = str(value)
    if provider.get("api_key"):
        headers["Authorization"] = f"Bearer {provider['api_key']}"

    payload: dict[str, Any] = {
        "model": provider["model"],
        "messages": messages,
        "stream": bool(ai_cfg["stream"]),
        "temperature": ai_cfg["temperature"],
        "top_p": ai_cfg["top_p"],
        "max_tokens": ai_cfg["max_tokens"],
    }
    for key, value in (ai_cfg.get("extra_body") or {}).items():
        payload[key] = value

    timeout = httpx.Timeout(
        float(ai_cfg["timeout_seconds"]),
        connect=float(ai_cfg["connect_timeout_seconds"]),
        write=30.0,
        pool=float(ai_cfg["connect_timeout_seconds"]),
    )
    use_stream = bool(ai_cfg["stream"])
    collector.setdefault("finish_reason", None)
    collector.setdefault("usage", None)

    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            if not use_stream:
                response = await client.post(url, json=payload, headers=headers)
                if response.status_code >= 400:
                    raise _error_from_response(response.status_code, response.text, provider, provider["mode"])
                try:
                    data = response.json()
                except ValueError as exc:
                    raise AIClientError(
                        "ai_bad_response",
                        "The local AI server returned a response that was not valid JSON.",
                        "Check that ai.base_url points to an OpenAI-compatible /v1 endpoint.",
                        response.text[:600],
                    ) from exc
                splitter = ThinkTagSplitter()
                for event_type, delta in _consume_chunk(data, splitter, collector, provider):
                    collector[event_type].append(delta)
                    yield {"type": event_type, "delta": delta}
                for event_type, delta in splitter.flush():
                    collector[event_type].append(delta)
                    yield {"type": event_type, "delta": delta}
                return

            async with client.stream("POST", url, json=payload, headers=headers) as response:
                if response.status_code >= 400:
                    raw = (await response.aread()).decode("utf-8", errors="replace")
                    raise _error_from_response(response.status_code, raw, provider, provider["mode"])
                content_type = response.headers.get("content-type", "").lower()

                if "text/event-stream" in content_type:
                    splitter = ThinkTagSplitter()
                    async for raw_line in response.aiter_lines():
                        line = raw_line.strip()
                        if not line or line.startswith(":"):
                            continue
                        if line.startswith("data:"):
                            data_text = line[5:].strip()
                        elif line.startswith("{"):
                            data_text = line
                        else:
                            continue
                        if not data_text:
                            continue
                        if data_text == "[DONE]":
                            break
                        try:
                            chunk = json.loads(data_text)
                        except json.JSONDecodeError:
                            continue
                        for event_type, delta in _consume_chunk(chunk, splitter, collector, provider):
                            collector[event_type].append(delta)
                            yield {"type": event_type, "delta": delta}
                    for event_type, delta in splitter.flush():
                        collector[event_type].append(delta)
                        yield {"type": event_type, "delta": delta}
                else:
                    # Tolerate servers that ignore stream=true and return one JSON document.
                    raw = (await response.aread()).decode("utf-8", errors="replace")
                    try:
                        data = json.loads(raw)
                    except ValueError as exc:
                        raise AIClientError(
                            "ai_bad_response",
                            "The local AI server returned an unexpected, non-JSON response.",
                            "Check that ai.base_url points to an OpenAI-compatible /v1 endpoint.",
                            raw[:600],
                        ) from exc
                    splitter = ThinkTagSplitter()
                    for event_type, delta in _consume_chunk(data, splitter, collector, provider):
                        collector[event_type].append(delta)
                        yield {"type": event_type, "delta": delta}
                    for event_type, delta in splitter.flush():
                        collector[event_type].append(delta)
                        yield {"type": event_type, "delta": delta}
        except AIClientError:
            raise
        except httpx.HTTPError as exc:
            raise _connection_error(exc, base_url) from exc


# ---------------------------------------------------------------------------
# Model capability probe
# ---------------------------------------------------------------------------

def _model_entries(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, dict):
        data = payload.get("data")
        if data is None:
            data = payload.get("models")
    else:
        data = payload
    if not isinstance(data, list):
        return []
    return [item for item in data if isinstance(item, dict)]


def _entry_modalities(entry: dict[str, Any]) -> list[str] | None:
    candidates: list[Any] = []
    for key in ("input_modalities", "modalities", "inputs"):
        candidates.append(entry.get(key))
    architecture = entry.get("architecture")
    if isinstance(architecture, dict):
        candidates.append(architecture.get("input_modalities"))
        candidates.append(architecture.get("modalities"))
    capabilities = entry.get("capabilities")
    if isinstance(capabilities, dict):
        if capabilities.get("vision") is True:
            return ["text", "image"]
        if capabilities.get("vision") is False:
            return ["text"]
        candidates.append(capabilities.get("input_modalities"))
    meta = entry.get("meta")
    if isinstance(meta, dict):
        candidates.append(meta.get("input_modalities"))
    for candidate in candidates:
        if isinstance(candidate, list) and candidate and all(isinstance(x, str) for x in candidate):
            return [x.lower() for x in candidate]
    return None


def model_supports_vision(entry: dict[str, Any]) -> bool | None:
    modalities = _entry_modalities(entry)
    if modalities is None:
        return None
    return any(m in ("image", "images", "vision", "multimodal") for m in modalities)


async def probe_models(base_url: str, api_key: str = "", timeout: float = 4.0) -> dict[str, Any]:
    """Ask an OpenAI-compatible server which models it exposes (used for UI status)."""
    headers = {"Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=min(timeout, 2.0))) as client:
            response = await client.get(models_url(base_url), headers=headers)
    except httpx.TimeoutException:
        return {"reachable": False, "reason": "Timed out while contacting the local AI server."}
    except httpx.HTTPError as exc:
        return {"reachable": False, "reason": f"Could not connect ({type(exc).__name__})."}
    if response.status_code in (401, 403):
        return {"reachable": False, "reason": f"The local AI server rejected the credentials (HTTP {response.status_code})."}
    if response.status_code >= 400:
        return {"reachable": False, "reason": f"The /models endpoint returned HTTP {response.status_code}."}
    try:
        payload = response.json()
    except ValueError:
        return {"reachable": False, "reason": "The /models endpoint did not return JSON."}
    entries = _model_entries(payload)
    models: list[dict[str, Any]] = []
    for entry in entries:
        model_id = entry.get("id") or entry.get("name") or entry.get("model")
        if not isinstance(model_id, str):
            continue
        modalities = _entry_modalities(entry)
        models.append(
            {
                "id": model_id,
                "input_modalities": modalities,
                "vision": model_supports_vision(entry),
                "loaded": (
                    entry.get("status", {}).get("value") if isinstance(entry.get("status"), dict) else None
                ),
            }
        )
    return {"reachable": True, "models": models}


# ---------------------------------------------------------------------------
# Move extraction from the model's final answer
# ---------------------------------------------------------------------------

@dataclass
class Decision:
    move: chess.Move
    comment: str | None
    source: str
    candidate: str
    plan: str | None = None


def _clean_candidate(value: str) -> str:
    text = value.strip()
    text = text.strip("`'\"“”‘’.,;:()[]{}").strip()
    text = re.sub(
        r"^(?:best[ _-]?move|final[ _-]?move|move|play|choose|choosing|select|selecting|decide|deciding|pick|picking|answer|uci|san)\s*[:=\-]?\s*",
        "",
        text,
        flags=re.IGNORECASE,
    )
    text = text.strip("`'\"“”‘’.,;:()[]{}").strip()
    text = re.sub(r"^(?:\.\.\.|…)\s*", "", text)
    return text.strip()


def _resolve_candidate(board: chess.Board, legal_by_uci: dict[str, chess.Move], value: Any) -> chess.Move | None:
    if isinstance(value, dict):
        for key in ("uci", "move", "san", "algebraic", "notation", "value"):
            if key in value:
                move = _resolve_candidate(board, legal_by_uci, value[key])
                if move is not None:
                    return move
        return None
    if isinstance(value, (list, tuple)):
        for item in value:
            move = _resolve_candidate(board, legal_by_uci, item)
            if move is not None:
                return move
        return None
    if not isinstance(value, str):
        return None
    candidate = _clean_candidate(value)
    if not candidate or len(candidate) > 24:
        return None

    # UCI notation, e.g. e2e4 or e7e8q.
    uci = candidate.replace("=", "").lower()
    if re.fullmatch(r"[a-h][1-8][a-h][1-8][qrbn]?", uci):
        if uci in legal_by_uci:
            return legal_by_uci[uci]
        return None

    # SAN notation, e.g. Nf3, exd5, O-O, e8=Q+.
    san = candidate.replace("0", "O")
    san = san.rstrip("+#!?")
    san_variants = [san]
    if san and san[-1] in "qrbnQRBN" and "=" not in san and len(san) >= 3 and san[-2].isdigit():
        san_variants.append(san[:-1] + "=" + san[-1].upper())
    for variant in san_variants:
        try:
            parsed = board.parse_san(variant)
        except Exception:
            continue
        move = legal_by_uci.get(parsed.uci())
        if move is not None:
            return move
    return None


def _candidate_texts(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, (int, float)):
        return [str(value)]
    if isinstance(value, dict):
        result: list[str] = []
        for key in ("uci", "move", "san", "algebraic", "notation", "value"):
            if key in value:
                result.extend(_candidate_texts(value[key]))
        return result
    if isinstance(value, (list, tuple)):
        result = []
        for item in value[:6]:
            result.extend(_candidate_texts(item))
        return result
    return []


def _json_objects_with_positions(text: str) -> list[tuple[int, Any]]:
    decoder = json.JSONDecoder()
    objects: list[tuple[int, Any]] = []
    index = 0
    while index < len(text):
        start = text.find("{", index)
        if start < 0:
            break
        try:
            obj, end = decoder.raw_decode(text, start)
        except json.JSONDecodeError:
            index = start + 1
            continue
        objects.append((start, obj))
        index = end
    return objects


def _comment_from(obj: dict[str, Any]) -> str | None:
    for key in ("comment", "reason", "explanation", "why", "idea"):
        value = obj.get(key)
        if isinstance(value, str) and value.strip():
            return " ".join(value.split())[:400]
    nested = obj.get("decision")
    if isinstance(nested, dict):
        return _comment_from(nested)
    return None


def _plan_from(obj: dict[str, Any]) -> str | None:
    for key in ("plan", "next_plan", "handoff"):
        value = obj.get(key)
        if isinstance(value, str) and value.strip():
            return " ".join(value.split())[:600]
    nested = obj.get("decision")
    if isinstance(nested, dict):
        return _plan_from(nested)
    return None


def _extract_comment_and_value(obj: dict[str, Any]) -> tuple[Any, str | None, str | None] | None:
    for key in ("move", "best_move", "bestmove", "uci", "san", "action", "choice", "decided_move"):
        if key in obj:
            return obj[key], _comment_from(obj), _plan_from(obj)
    nested = obj.get("decision")
    if isinstance(nested, dict):
        return _extract_comment_and_value(nested)
    return None


def extract_decision(answer: str, board: chess.Board) -> tuple[Decision | None, str]:
    """Return (decision, failure_reason). Only legal moves from the actual board are accepted."""
    text = (answer or "").strip()
    if not text:
        return None, "The final answer was empty."
    legal_moves = list(board.legal_moves)
    if not legal_moves:
        return None, "There are no legal moves in this position."
    legal_by_uci = {move.uci(): move for move in legal_moves}
    invalid_seen: list[str] = []

    def resolve(value: Any) -> chess.Move | None:
        texts = _candidate_texts(value)
        for candidate_text in texts:
            move = _resolve_candidate(board, legal_by_uci, candidate_text)
            if move is not None:
                return move
            if candidate_text.strip():
                invalid_seen.append(candidate_text.strip()[:40])
        return None

    # 1) JSON decisions. The final JSON object carrying a move is authoritative.
    json_candidates: list[tuple[int, Any, str | None, str | None]] = []
    for position, obj in _json_objects_with_positions(text):
        if not isinstance(obj, dict):
            continue
        found = _extract_comment_and_value(obj)
        if found is not None:
            json_candidates.append((position, found[0], found[1], found[2]))
    for position, value, comment, plan in reversed(json_candidates):
        move = resolve(value)
        if move is not None:
            return Decision(move, comment, "json", move.uci(), plan), ""

    # 2) XML-like tag output: <move>g1f3</move>
    for match in reversed(list(re.finditer(r"<(?:move|best_move|bestmove|uci)>\s*([^<]+?)\s*</(?:move|best_move|bestmove|uci)>", text, re.I))):
        candidate = match.group(1).strip()
        move = resolve(candidate)
        if move is not None:
            return Decision(move, None, "tag", candidate), ""

    # 3) Loose JSON-ish text: "move": "g1f3"
    for match in reversed(
        list(re.finditer(r'["\']?(?:best[ _-]?move|final[ _-]?move|move|uci|san)["\']?\s*[:=]\s*["\']([^"\']+)["\']', text, re.I))
    ):
        candidate = match.group(1).strip()
        move = resolve(candidate)
        if move is not None:
            return Decision(move, None, "loose-json", candidate), ""

    # 4) Explicit natural-language choices: "I will play Nf3", "best move is e2e4".
    explicit_pattern = re.compile(
        r"(?:best[ _-]?move|final[ _-]?move|move|play|plays|playing|choose|chooses|choosing|select|selects|selecting|pick|picking|decide|deciding|commit(?:ting)? to)"
        r"\s*(?:is|:|=|-|to)?\s*[`\"']*([O0][-O0][-O0]?[+#]?|[KQRBNkqrbn]?[a-h]?[1-8]?x?[a-h][1-8](?:=[QRBNqrbn])?[+#]?|[a-h][1-8][a-h][1-8][qrbn]?)[`\"']?",
        re.IGNORECASE,
    )
    explicit_matches = list(explicit_pattern.finditer(text))
    for match in reversed(explicit_matches):
        candidate = match.group(1).strip()
        move = resolve(candidate)
        if move is not None:
            return Decision(move, None, "explicit", candidate), ""

    # 5) Bare UCI tokens anywhere in the final answer, preferring the last one.
    uci_pattern = re.compile(r"(?<![A-Za-z0-9])([a-h][1-8][a-h][1-8][qrbnQRBN]?)(?![A-Za-z0-9])")
    for match in reversed(list(uci_pattern.finditer(text))):
        candidate = match.group(1).strip()
        move = resolve(candidate)
        if move is not None:
            return Decision(move, None, "uci-token", candidate), ""

    # 6) Bare SAN tokens anywhere in the final answer, preferring the last one.
    san_pattern = re.compile(
        r"(?<![A-Za-z0-9])((?:O-O-O|O-O|0-0-0|0-0)[+#]?[!?]*|"
        r"[KQRBN][a-h]?[1-8]?x?[a-h][1-8](?:=[QRBN])?[+#]?[!?]*|"
        r"[a-h](?:x[a-h])?[1-8](?:=[QRBN])?[+#]?[!?]*)"
        r"(?![A-Za-z0-9])"
    )
    san_matches = list(san_pattern.finditer(text))
    for match in reversed(san_matches):
        candidate = match.group(1).strip()
        move = resolve(candidate)
        if move is not None:
            return Decision(move, None, "san-token", candidate), ""

    if invalid_seen:
        return None, f"The suggested move {invalid_seen[-1]!r} is not legal in this position."
    return None, "No move in the required JSON format was found in the final answer."
