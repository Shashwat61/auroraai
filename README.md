# Aurora

A low-latency voice AI agent built with [LiveKit Agents](https://docs.livekit.io/agents/). Aurora supports two inference modes — single model and multi-model racing — switchable live from the browser without restarting the call.

**Stack:** ElevenLabs STT + TTS · Google Gemini · Silero VAD · LiveKit Cloud

---

## Prerequisites

- Python 3.12+
- [uv](https://docs.astral.sh/uv/getting-started/installation/) — `curl -LsSf https://astral.sh/uv/install.sh | sh`
- A [LiveKit Cloud](https://cloud.livekit.io) project
- An [ElevenLabs](https://elevenlabs.io) API key
- A [Google AI Studio](https://aistudio.google.com) API key

---

## Setup

### 1. Clone and install dependencies

```bash
git clone <repo-url>
cd aurora
uv sync
```

### 2. Configure environment

```bash
cp .env.example .env
```

Edit `.env` and fill in your credentials:

| Variable | Where to get it |
|---|---|
| `LIVEKIT_URL` | LiveKit Cloud → your project → Settings |
| `LIVEKIT_API_KEY` | LiveKit Cloud → your project → Settings |
| `LIVEKIT_API_SECRET` | LiveKit Cloud → your project → Settings |
| `ELEVEN_API_KEY` | [ElevenLabs API keys](https://elevenlabs.io/app/settings/api-keys) |
| `ELEVENLABS_VOICE_ID` | ElevenLabs → Voices → copy voice ID |
| `GOOGLE_API_KEY` | [Google AI Studio](https://aistudio.google.com/app/apikey) |

### 3. Download model weights

```bash
uv run python agent.py download-files
```

---

## Running

Aurora requires two processes running simultaneously.

**Terminal 1 — Token server** (serves the frontend + mints LiveKit JWTs):

```bash
uv run uvicorn token_server:app --reload --port 8001
```

**Terminal 2 — Agent worker:**

```bash
uv run python agent.py dev
```

Then open [http://localhost:8001](http://localhost:8001) in your browser and click the orb to start a call.

---

## How it works

### Inference modes

Aurora supports two modes, toggled live from the UI during a call:

**Single model (default, racing OFF)**
Uses `gemini-2.0-flash-lite` exclusively. Straightforward and consistent.

**Multi-model racing (racing ON)**
Fires LLM requests to all three Gemini models simultaneously on every turn:
- `gemini-2.0-flash-lite` — fastest, cheapest
- `gemini-2.5-flash` — latest generation
- `gemini-2.0-flash` — baseline

Whichever returns its first token first wins; the other two are cancelled immediately. The winner's full response is streamed to ElevenLabs TTS.

The racing toggle is only active during a connected call — it's disabled before connecting and after hanging up, since the agent receives mode changes via LiveKit participant attributes which require an active session.

### Metrics

Every turn publishes a real-time metrics packet to the frontend via LiveKit data messages, showing:

| Metric | Description |
|---|---|
| **EOU delay** | Time from end of user speech to turn-end decision |
| **Transcript delay** | Time to receive final STT transcript |
| **LLM TTFT** | Time to first token from the winning model |
| **TTS TTFB** | Time to first byte of synthesised audio |
| **Tokens / Tok/s** | Output token count and generation speed |
| **Model used** | Which model responded (winner in racing, fixed model in single) |

A turn history log shows the last 20 turns with mode and latency side-by-side, making it easy to compare single vs racing performance.

---

## Project structure

```
aurora/
├── agent.py          # LiveKit agent — llm_node override, racing logic, metrics
├── token_server.py   # FastAPI server — mints JWTs, serves frontend/
├── frontend/
│   ├── index.html    # UI — orb, racing toggle, metrics panel, transcript
│   ├── style.css
│   └── app.js        # LiveKit JS SDK, toggle → setAttributes, metrics rendering
├── .env.example      # Copy to .env and fill in credentials
└── pyproject.toml
```
