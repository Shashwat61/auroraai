import asyncio
import json
import logging
import time
from typing import AsyncIterable, Callable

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
    def __init__(self, llms: list, racing_enabled: Callable[[], bool], set_turn_racing: Callable[[bool], None], set_turn_model: Callable[[str], None]) -> None:
        super().__init__(instructions=SYSTEM_PROMPT)
        self._llms = llms
        self._racing_enabled = racing_enabled
        self._set_turn_racing = set_turn_racing
        self._set_turn_model = set_turn_model

    async def llm_node(
        self,
        chat_ctx: llm.ChatContext,
        tools: list[FunctionTool],
        model_settings: ModelSettings,
    ) -> AsyncIterable[llm.ChatChunk]:
        racing = self._racing_enabled()
        # Snapshot mode before any async work so metrics handlers see the correct value.
        self._set_turn_racing(racing)

        if not racing:
            self._set_turn_model(self._llms[0].model)
            async for chunk in self._llms[0].chat(chat_ctx=chat_ctx, tools=tools or []):
                yield chunk
            return

        # Racing mode — fire all models in parallel, yield from winner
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
        self._set_turn_model(model_names[winner_idx])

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

    llm_flash_lite = google.LLM(model="gemini-2.0-flash-lite")
    llm_flash_25 = google.LLM(model="gemini-2.5-flash")
    llm_flash = google.LLM(model="gemini-2.0-flash")

    state = {"racing": False}

    def racing_enabled():
        return state["racing"]

    # Single shared dict — safe because preemptive_generation=False means
    # turns are strictly sequential; no two turns can be in-flight at once.
    turn_metrics: dict = {}

    def set_turn_racing(val: bool):
        turn_metrics["racing"] = val

    def set_turn_model(model: str):
        turn_metrics["model"] = model

    usage_collector = metrics.UsageCollector()

    session = AgentSession(
        stt=elevenlabs.STT(model_id="scribe_v2_realtime", language_code="en"),
        llm=llm_flash_lite,
        tts=elevenlabs.TTS(
            model="eleven_turbo_v2_5",
            voice_id="21m00Tcm4TlvDq8ikWAM",
        ),
        vad=ctx.proc.userdata["vad"],
        turn_detection=MultilingualModel(),
        preemptive_generation=False,
    )

    @session.on("metrics_collected")
    def on_metrics_collected(ev):
        nonlocal turn_metrics
        m = ev.metrics
        usage_collector.collect(m)

        if isinstance(m, LLMMetrics):
            logger.info(
                "metrics [LLM] ttft=%.0fms  tokens=%d  tps=%.1f  cancelled=%s",
                m.ttft * 1000, m.total_tokens, m.tokens_per_second, m.cancelled,
            )
            turn_metrics["llm_ttft_ms"] = round(m.ttft * 1000)
            turn_metrics["llm_tokens"] = m.total_tokens
            turn_metrics["llm_tps"] = round(m.tokens_per_second, 1)
            turn_metrics["llm_cancelled"] = m.cancelled

        elif isinstance(m, TTSMetrics):
            logger.info(
                "metrics [TTS] ttfb=%.0fms  audio_dur=%.2fs  cancelled=%s",
                m.ttfb * 1000, m.audio_duration, m.cancelled,
            )
            turn_metrics["tts_ttfb_ms"] = round(m.ttfb * 1000)
            turn_metrics["tts_audio_dur_s"] = round(m.audio_duration, 2)
            turn_metrics["tts_cancelled"] = m.cancelled

            # TTS fires last in a turn — publish the complete snapshot
            asyncio.ensure_future(_publish_metrics(ctx, dict(turn_metrics)))
            turn_metrics = {}

        elif isinstance(m, STTMetrics):
            logger.info("metrics [STT] audio_dur=%.2fs", m.audio_duration)
            turn_metrics["stt_audio_dur_s"] = round(m.audio_duration, 2)

        elif isinstance(m, EOUMetrics):
            logger.info(
                "metrics [EOU] eou_delay=%.0fms  transcript_delay=%.0fms",
                m.end_of_utterance_delay * 1000, m.transcription_delay * 1000,
            )
            turn_metrics["eou_delay_ms"] = round(m.end_of_utterance_delay * 1000)
            turn_metrics["transcript_delay_ms"] = round(m.transcription_delay * 1000)

    @ctx.room.on("participant_attributes_changed")
    def on_attributes_changed(changed: dict, participant: rtc.Participant):
        if participant.kind != rtc.ParticipantKind.PARTICIPANT_KIND_STANDARD:
            return
        if "racing" in changed:
            new_val = participant.attributes.get("racing", "false").lower() == "true"
            state["racing"] = new_val
            logger.info("racing mode %s", "ON" if new_val else "OFF")

    await session.start(
        agent=Aurora(llms=[llm_flash_lite, llm_flash_25, llm_flash], racing_enabled=racing_enabled, set_turn_racing=set_turn_racing, set_turn_model=set_turn_model),
        room=ctx.room,
        room_options=room_io.RoomOptions(
            audio_input=room_io.AudioInputOptions(
                noise_cancellation=lambda params: (
                    noise_cancellation.BVCTelephony()
                    if params.participant.kind == rtc.ParticipantKind.PARTICIPANT_KIND_SIP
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


async def _publish_metrics(ctx: JobContext, data: dict):
    try:
        payload = json.dumps({"type": "metrics", **data}).encode()
        await ctx.room.local_participant.publish_data(payload, reliable=True, topic="metrics")
    except Exception as e:
        logger.warning("failed to publish metrics: %s", e)


if __name__ == "__main__":
    cli.run_app(server)
