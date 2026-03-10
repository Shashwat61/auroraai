"""
Lightweight token server + static file server.
Serves the frontend and mints LiveKit access tokens for the browser.
Agent dispatch is embedded in the token via RoomConfiguration.
"""
import os
import uuid
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from livekit.api import AccessToken, RoomAgentDispatch, RoomConfiguration, VideoGrants

load_dotenv()

LIVEKIT_API_KEY    = os.getenv("LIVEKIT_API_KEY")
LIVEKIT_API_SECRET = os.getenv("LIVEKIT_API_SECRET")
LIVEKIT_URL        = os.getenv("LIVEKIT_URL")          # wss://xxx.livekit.cloud
AGENT_NAME         = "aurora"

app = FastAPI(title="Aurora token server")

frontend_dir = Path(__file__).parent / "frontend"
app.mount("/static", StaticFiles(directory=str(frontend_dir)), name="static")


@app.get("/")
async def index():
    return FileResponse(str(frontend_dir / "index.html"))


@app.get("/token")
async def get_token():
    if not LIVEKIT_API_KEY or not LIVEKIT_API_SECRET:
        raise HTTPException(status_code=500, detail="LiveKit credentials not configured")

    session_id  = uuid.uuid4().hex[:8]
    room_name   = f"aurora-{session_id}"
    participant = f"user-{session_id}"

    # Embed agent dispatch in the token — LiveKit Cloud dispatches the agent
    # automatically when this participant joins the room.
    token = (
        AccessToken(LIVEKIT_API_KEY, LIVEKIT_API_SECRET)
        .with_identity(participant)
        .with_name(participant)
        .with_grants(VideoGrants(room_join=True, room=room_name, can_update_own_metadata=True))
        .with_room_config(
            RoomConfiguration(
                agents=[RoomAgentDispatch(agent_name=AGENT_NAME)],
            )
        )
        .to_jwt()
    )

    return JSONResponse({"token": token, "url": LIVEKIT_URL, "room": room_name})
