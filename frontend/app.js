const { Room, RoomEvent, TrackEvent, Track, RemoteParticipant, ParticipantEvent } = LivekitClient;

const callBtn            = document.getElementById('callBtn');
const statusText         = document.getElementById('statusText');
const ripple             = document.getElementById('ripple');
const speakingIndicator  = document.getElementById('speakingIndicator');
const transcriptSection  = document.getElementById('transcriptSection');
const transcriptEl       = document.getElementById('transcript');
const micIcon            = callBtn.querySelector('.mic-icon');
const stopIcon           = callBtn.querySelector('.stop-icon');
const racingToggle       = document.getElementById('racingToggle');
const racingBadge        = document.getElementById('racingBadge');
const metricsMode        = document.getElementById('metricsMode');
const metricsHistory     = document.getElementById('metricsHistory');

let room = null;
racingToggle.disabled = true;

// ── Call lifecycle ────────────────────────────────────────────
callBtn.addEventListener('click', () => {
  if (!room) startCall();
  else endCall();
});

async function startCall() {
  setStatus('Connecting...', 'active');
  setOrbState('connecting');
  racingToggle.disabled = true;

  let token, url;
  try {
    const res = await fetch('/token');
    if (!res.ok) throw new Error(`Token server error: ${res.status}`);
    ({ token, url } = await res.json());
  } catch (err) {
    setStatus(`Failed to get token: ${err.message}`, 'error');
    setOrbState('idle');
    return;
  }

  room = new Room();
  bindRoomEvents(room);

  try {
    await room.connect(url, token);
    await room.localParticipant.setMicrophoneEnabled(true);
    // Push initial racing state to agent
    await room.localParticipant.setAttributes({ racing: racingToggle.checked ? 'true' : 'false' });
  } catch (err) {
    setStatus(`Connection failed: ${err.message}`, 'error');
    setOrbState('idle');
    room = null;
    return;
  }

  setOrbState('in-call');
  ripple.classList.add('active');
  micIcon.classList.add('hidden');
  stopIcon.classList.remove('hidden');
  transcriptSection.classList.remove('hidden');
  racingToggle.disabled = false;
  setStatus('Connected — listening', 'active');
}

function endCall() {
  if (room) {
    room.disconnect();
    room = null;
  }
  racingToggle.disabled = true;
  setOrbState('idle');
  ripple.classList.remove('active');
  micIcon.classList.remove('hidden');
  stopIcon.classList.add('hidden');
  speakingIndicator.classList.add('hidden');
  setStatus('Call ended', '');
  setTimeout(() => { if (!room) setStatus('Click to start a call', ''); }, 2000);
}

// ── Racing toggle ─────────────────────────────────────────────
racingToggle.addEventListener('change', async () => {
  const on = racingToggle.checked;
  racingBadge.textContent = on ? 'ON' : 'OFF';
  racingBadge.className = 'toggle-badge' + (on ? ' on' : '');
  metricsMode.textContent = on ? 'racing' : 'single model';
  metricsMode.className = 'metrics-mode' + (on ? ' racing' : '');

  if (room) {
    try {
      await room.localParticipant.setAttributes({ racing: on ? 'true' : 'false' });
    } catch (err) {
      console.warn('Failed to update racing attribute:', err);
    }
  }
});

// ── Room events ──────────────────────────────────────────────
function bindRoomEvents(r) {
  r.on(RoomEvent.Disconnected, () => {
    if (room) endCall();
  });

  r.on(RoomEvent.ParticipantConnected, (participant) => {
    if (isAgent(participant)) {
      setStatus('Agent connected', 'active');
      bindAgentEvents(participant);
    }
  });

  r.remoteParticipants.forEach((participant) => {
    if (isAgent(participant)) bindAgentEvents(participant);
  });

  r.on(RoomEvent.TrackSubscribed, (track, pub, participant) => {
    if (isAgent(participant) && track.kind === Track.Kind.Audio) {
      track.attach();
    }
  });

  r.on(RoomEvent.DataReceived, (payload, participant) => {
    try {
      const msg = JSON.parse(new TextDecoder().decode(payload));
      if (msg.type === 'transcript') {
        appendMessage(msg.role, msg.text);
      } else if (msg.type === 'metrics') {
        updateMetrics(msg);
      }
    } catch {
      // not JSON, ignore
    }
  });

  r.on(RoomEvent.ActiveSpeakersChanged, (speakers) => {
    const userSpeaking  = speakers.some(s => s.isLocal);
    const agentSpeaking = speakers.some(s => isAgent(s));

    if (agentSpeaking) {
      setOrbState('in-call');
      speakingIndicator.classList.remove('hidden');
      setStatus('Aurora is speaking...', 'active');
    } else if (userSpeaking) {
      setOrbState('listening');
      speakingIndicator.classList.add('hidden');
      setStatus('Listening...', 'active');
    } else {
      setOrbState('in-call');
      speakingIndicator.classList.add('hidden');
      setStatus('Connected — listening', 'active');
    }
  });

  r.on(RoomEvent.ConnectionStateChanged, (state) => {
    if (state === 'reconnecting') setStatus('Reconnecting...', 'active');
    if (state === 'connected')    setStatus('Connected — listening', 'active');
  });
}

function bindAgentEvents(participant) {
  participant.on(ParticipantEvent.AttributesChanged, (changed) => {
    if (changed.transcript) {
      appendMessage('assistant', changed.transcript);
    }
  });
}

function isAgent(participant) {
  return participant instanceof RemoteParticipant;
}

// ── Metrics ───────────────────────────────────────────────────
function updateMetrics(m) {
  setText('mEouDelay',        m.eou_delay_ms       != null ? `${m.eou_delay_ms}ms`       : '—');
  setText('mTranscriptDelay', m.transcript_delay_ms != null ? `${m.transcript_delay_ms}ms` : '—');
  setText('mLlmTtft',        m.llm_ttft_ms        != null ? `${m.llm_ttft_ms}ms`        : '—');
  setText('mTtsTtfb',        m.tts_ttfb_ms        != null ? `${m.tts_ttfb_ms}ms`        : '—');
  setText('mTokens',         m.llm_tokens         != null ? m.llm_tokens                : '—');
  setText('mTps',            m.llm_tps            != null ? `${m.llm_tps}`              : '—');
  setText('mModel',          m.model              != null ? shortModel(m.model)         : '—');

  // History row
  const row = document.createElement('div');
  row.className = 'history-row' + (m.racing ? ' racing' : '');
  const mode = m.racing ? '⚡ racing' : 'single';
  const eou  = m.eou_delay_ms  != null ? `${m.eou_delay_ms}ms`  : '?';
  const ttft = m.llm_ttft_ms   != null ? `${m.llm_ttft_ms}ms`   : '?';
  const ttfb = m.tts_ttfb_ms   != null ? `${m.tts_ttfb_ms}ms`   : '?';
  const mdl  = m.model         != null ? shortModel(m.model)     : '?';
  row.innerHTML = `<span class="h-mode">${mode}</span><span class="h-model">${mdl}</span><span>EOU ${eou}</span><span>TTFT ${ttft}</span><span>TTFB ${ttfb}</span>`;
  metricsHistory.prepend(row);

  // Keep last 20 rows
  while (metricsHistory.children.length > 20) {
    metricsHistory.removeChild(metricsHistory.lastChild);
  }
}

function setText(id, val) {
  const el = document.getElementById(id);
  if (el) el.textContent = val;
}

// Shorten e.g. "gemini-2.0-flash-lite" → "2.0 flash-lite"
function shortModel(name) {
  return name.replace('gemini-', '').replace('-preview', '');
}

// ── UI helpers ────────────────────────────────────────────────
function setOrbState(state) {
  callBtn.className = `orb ${state}`;
}

function setStatus(text, type = '') {
  statusText.textContent = text;
  statusText.className = 'status-text' + (type ? ` ${type}` : '');
}

function appendMessage(role, text) {
  if (!text.trim()) return;
  const div = document.createElement('div');
  div.className = `msg ${role === 'user' ? 'user' : 'assistant'}`;
  const label = role === 'user' ? 'You' : 'Aurora';
  div.innerHTML = `
    <div class="msg-text">${escapeHtml(text)}</div>
    <div class="msg-meta">${label}</div>
  `;
  transcriptEl.appendChild(div);
  transcriptEl.scrollTop = transcriptEl.scrollHeight;
}

function escapeHtml(str) {
  return str.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
}
