import asyncio
import logging
import time
from typing import AsyncIterable

from dotenv import load_dotenv
from livekit import rtc
from livekit.agents import (
    Agent,
    AgentServer,
    AgentSession,
    FunctionTool,
    JobContext,
    JobProcess,
    ModelSettings,
    cli,
    llm,
    metrics,
    room_io,
)
from livekit.agents.metrics import EOUMetrics, LLMMetrics, STTMetrics, TTSMetrics
from livekit.plugins import elevenlabs, google, noise_cancellation, silero
from livekit.plugins.turn_detector.multilingual import MultilingualModel

load_dotenv()

logger = logging.getLogger("aurora")

SYSTEM_PROMPT = """You are Aurora, a helpful voice AI assistant. The user is interacting
with you via voice. Keep responses concise and conversational. Avoid markdown, bullet
points, emojis, asterisks, or any formatting. Speak naturally in 1-3 sentences unless
the user asks for more detail."""


class Aurora(Agent):
    def __init__(self, llms: list) -> None:
        super().__init__(instructions=SYSTEM_PROMPT)
        self._llms = llms

    async def llm_node(
        self,
        chat_ctx: llm.ChatContext,
        tools: list[FunctionTool],
        model_settings: ModelSettings,
    ) -> AsyncIterable[llm.ChatChunk]:
        model_names = [m.model for m in self._llms]
        streams = [m.chat(chat_ctx=chat_ctx, tools=tools or []) for m in self._llms]

        t0 = time.perf_counter()

        async def race(stream, idx):
            chunk = await stream.__anext__()
            return idx, chunk, time.perf_counter() - t0

        tasks = [asyncio.create_task(race(s, i)) for i, s in enumerate(streams)]
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)

        winner_idx, first_chunk, winner_ttft = next(iter(done)).result()
        winner_stream = streams[winner_idx]

        # Log winner and all settled times
        settled = {winner_idx: winner_ttft}
        for t in pending:
            t.cancel()
        for i, s in enumerate(streams):
            if i != winner_idx:
                await s.aclose()

        logger.info(
            "llm_node winner: %s (%.0fms) | losers: %s",
            model_names[winner_idx],
            winner_ttft * 1000,
            ", ".join(
                f"{model_names[i]}=pending" for i in range(len(self._llms)) if i != winner_idx
            ),
        )

        yield first_chunk
        async for chunk in winner_stream:
            yield chunk


server = AgentServer()


def prewarm(proc: JobProcess):
    proc.userdata["vad"] = silero.VAD.load()


server.setup_fnc = prewarm


@server.rtc_session(agent_name="aurora")
async def session_handler(ctx: JobContext):
    ctx.log_context_fields = {"room": ctx.room.name}

    llm_flash = google.LLM(model="gemini-2.0-flash")
    llm_flash_lite = google.LLM(model="gemini-2.0-flash-lite")
    llm_flash_25 = google.LLM(model="gemini-2.5-flash")

    session = AgentSession(
        stt=elevenlabs.STT(model_id="scribe_v2_realtime", language_code="en"),
        llm=llm_flash,
        tts=elevenlabs.TTS(
            model="eleven_turbo_v2_5",
            voice_id="21m00Tcm4TlvDq8ikWAM",  # Rachel — swap voice_id as needed
        ),
        vad=ctx.proc.userdata["vad"],
        turn_detection=MultilingualModel(),
        preemptive_generation=True,
    )

    usage_collector = metrics.UsageCollector()

    @session.on("metrics_collected")
    def on_metrics_collected(ev):
        m = ev.metrics
        if isinstance(m, LLMMetrics):
            logger.info(
                "metrics [LLM] ttft=%.0fms  tokens=%d  tps=%.1f  cancelled=%s",
                m.ttft * 1000,
                m.total_tokens,
                m.tokens_per_second,
                m.cancelled,
            )
        elif isinstance(m, TTSMetrics):
            logger.info(
                "metrics [TTS] ttfb=%.0fms  audio_dur=%.2fs  cancelled=%s",
                m.ttfb * 1000,
                m.audio_duration,
                m.cancelled,
            )
        elif isinstance(m, STTMetrics):
            logger.info(
                "metrics [STT] audio_dur=%.2fs",
                m.audio_duration,
            )
        elif isinstance(m, EOUMetrics):
            logger.info(
                "metrics [EOU] eou_delay=%.0fms  transcript_delay=%.0fms",
                m.end_of_utterance_delay * 1000,
                m.transcription_delay * 1000,
            )
        usage_collector.collect(m)

    await session.start(
        agent=Aurora(llms=[llm_flash_lite, llm_flash_25, llm_flash]),
        room=ctx.room,
        room_options=room_io.RoomOptions(
            audio_input=room_io.AudioInputOptions(
                noise_cancellation=lambda params: (
                    noise_cancellation.BVCTelephony()
                    if params.participant.kind
                    == rtc.ParticipantKind.PARTICIPANT_KIND_SIP
                    else noise_cancellation.BVC()
                ),
            ),
        ),
    )

    await ctx.connect()

    await session.say(
        "Hello. How can I help you today?",
        allow_interruptions=False,
    )


if __name__ == "__main__":
    cli.run_app(server)
