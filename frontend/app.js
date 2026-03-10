const { Room, RoomEvent, TrackEvent, Track, RemoteParticipant, ParticipantEvent } = LivekitClient;

const callBtn            = document.getElementById('callBtn');
const statusText         = document.getElementById('statusText');
const ripple             = document.getElementById('ripple');
const speakingIndicator  = document.getElementById('speakingIndicator');
const transcriptSection  = document.getElementById('transcriptSection');
const transcriptEl       = document.getElementById('transcript');
const micIcon            = callBtn.querySelector('.mic-icon');
const stopIcon           = callBtn.querySelector('.stop-icon');

let room = null;

// ── Call lifecycle ────────────────────────────────────────────
callBtn.addEventListener('click', () => {
  if (!room) startCall();
  else endCall();
});

async function startCall() {
  setStatus('Connecting...', 'active');
  setOrbState('connecting');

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
  setStatus('Connected — listening', 'active');
}

function endCall() {
  if (room) {
    room.disconnect();
    room = null;
  }
  setOrbState('idle');
  ripple.classList.remove('active');
  micIcon.classList.remove('hidden');
  stopIcon.classList.add('hidden');
  speakingIndicator.classList.add('hidden');
  setStatus('Call ended', '');
  setTimeout(() => { if (!room) setStatus('Click to start a call', ''); }, 2000);
}

// ── Room events ──────────────────────────────────────────────
function bindRoomEvents(r) {
  r.on(RoomEvent.Disconnected, () => {
    if (room) endCall();
  });

  // Agent participant joins
  r.on(RoomEvent.ParticipantConnected, (participant) => {
    if (isAgent(participant)) {
      setStatus('Agent connected', 'active');
      bindAgentEvents(participant);
    }
  });

  // Handle agents already in the room
  r.remoteParticipants.forEach((participant) => {
    if (isAgent(participant)) bindAgentEvents(participant);
  });

  // Agent audio track published → subscribe & play
  r.on(RoomEvent.TrackSubscribed, (track, pub, participant) => {
    if (isAgent(participant) && track.kind === Track.Kind.Audio) {
      track.attach();  // auto-plays via <audio> element created by SDK
    }
  });

  // Data messages from agent (transcripts)
  r.on(RoomEvent.DataReceived, (payload, participant) => {
    try {
      const msg = JSON.parse(new TextDecoder().decode(payload));
      if (msg.type === 'transcript') {
        appendMessage(msg.role, msg.text);
      }
    } catch {
      // not JSON, ignore
    }
  });

  // User mic level → show listening state when user speaks
  r.on(RoomEvent.ActiveSpeakersChanged, (speakers) => {
    const userSpeaking = speakers.some(s => s.isLocal);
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
  // Listen for agent attribute changes (transcripts via metadata)
  participant.on(ParticipantEvent.AttributesChanged, (changed) => {
    if (changed.transcript) {
      appendMessage('assistant', changed.transcript);
    }
  });
}

function isAgent(participant) {
  // LiveKit agents join with a name; heuristic: non-local participant
  return participant instanceof RemoteParticipant;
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
