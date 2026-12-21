# OPENCHESS ♞ — Local AI Chess Arena

> 🇮🇷 نسخه فارسی: [README.md](README.md) — For the Persian version, see README.md.

**OPENCHESS** is a local chess arena where you play against an OpenAI-compatible local LLM. Its reasoning streams live in the UI, you can chat with the same opponent, browse saved thoughts, and even let the AI ask to take back its own blunder.

### Requirements
- Python 3.10+ (Windows / macOS / Linux)
- A local OpenAI-compatible server (Ollama, llama.cpp, vLLM, LM Studio, …) with a text or vision model

### Install & run

```powershell
git clone https://github.com/alirezauser67-coder/OPENCHESS.git
cd OPENCHESS
python -m venv .venv
.\.venv\Scripts\Activate.ps1      # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy config.example.json config.json
python app.py
```

On Windows you can also double-click **`start.cmd`**.

Open the URL printed in the banner — usually `http://127.0.0.1:8080`. If port 8080 is busy (often your LLM server), OpenChess automatically moves to the next free port (8081, …).

> Set `ai.base_url` and `ai.model` in `config.json` to match your local server before playing.

### Configuration
- **`config.json`** — server, model, Visionless/Vision harnesses, memory and UI (created by you from the example).
- **`config.example.json`** — full example config; copy and edit it.
- **`prompts.json`** — editable prompt templates.
- The gear icon (**Settings**) changes most options live and saves them back to `config.json`.

Key memory options:

| Key | Default | Meaning |
| --- | --- | --- |
| `full_context` | `true` | Sends all prior reasoning and chat as real conversation turns — no tiny summary. |
| `plan_handoff` | `true` | After each move the AI writes a plan for its next self and reads it next turn. |
| `ai_can_ask_undo` | `true` | The AI may admit a blunder and ask permission to take its move back. |
| `force_undo_enabled` | `false` | Shows the red Force undo button (instant takeback, no AI approval). |
| `remember_plan`, `memory_turns`, `memory_chars` | `true`, `3`, `1000` | Legacy text summary, used only when `full_context` is off. |

### Features
- **Two harnesses:** Visionless (FEN, ASCII board, legal moves) and Vision (server-rendered board image).
- **Chatbot-style memory:** the AI is one continuous player that sees its own earlier thinking, chat and plan.
- **Table Talk:** in-game chat with the same AI — takebacks, plan changes and Persian (فارسی) replies.
- **Blunder admission:** the AI can ask *"may I take that back?"*; you accept or decline with a button.
- **Undo button** — asks the AI in chat to take your move back; the AI decides yes/no (mood: generous/stubborn).
- **Red Force undo button** (off by default) — instantly takes your move back without asking; enable it in Settings → Board & interface via `force_undo_enabled`.
- **Game-over line:** funny rage-bait trash talk when either side wins.
- **Thinking panel:** live reasoning, retries and saved history (`H`).

### Shortcuts
`N` new game · `F` flip board · `U` ask AI for undo · `H` history · `Esc` close dialog

### Project layout
```text
OPENCHESS/
├─ app.py                      FastAPI app, SSE streaming, port fallback
├─ config.example.json         Example config (copy to config.json)
├─ prompts.json                Editable prompt templates
├─ start.cmd                   Windows launcher
├─ chess_ai/                   Config, prompts, LLM client, game state, renderer
└─ static/                     UI (HTML/CSS/JS)
```

### Troubleshooting
- **Local AI offline:** start your LLM server or fix `ai.base_url` in `config.json`.
- **Vision encoder unavailable:** load a multimodal model or use Visionless mode.
- **Config edits ignored:** restart `python app.py` (or change settings in the UI).

For the Persian (فارسی) version of this guide, open [README.md](README.md).
