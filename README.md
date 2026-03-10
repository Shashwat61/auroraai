# Aurora

A low-latency voice AI agent built with [LiveKit Agents](https://docs.livekit.io/agents/). Aurora races multiple Gemini models in parallel and uses whichever responds first, reducing perceived latency.

**Stack:** ElevenLabs STT + TTS · Google Gemini (multi-model racing) · Silero VAD · LiveKit Cloud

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

Then open [http://localhost:8001](http://localhost:8001) in your browser and click **Connect**.

---

## How it works

Each time the user finishes speaking, Aurora fires LLM requests to three Gemini models simultaneously:

- `gemini-2.0-flash-lite` — fastest, cheapest
- `gemini-2.5-flash` — latest generation
- `gemini-2.0-flash` — baseline

Whichever model returns its first token first wins; the others are cancelled immediately. The winner's full response is streamed to ElevenLabs TTS. The agent logs the winning model and its time-to-first-token (TTFT) on every turn, along with TTS/STT/EOU latency metrics from the LiveKit metrics pipeline.

---

## Project structure

```
aurora/
├── agent.py          # LiveKit agent — multi-model racing via llm_node override
├── token_server.py   # FastAPI server — mints JWTs, serves frontend/
├── frontend/
│   ├── index.html
│   ├── style.css
│   └── app.js
├── .env.example      # Copy to .env and fill in credentials
└── pyproject.toml
```
