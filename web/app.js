const TOKEN_ENDPOINT = window.TOKEN_ENDPOINT || "http://localhost:7880/token";
const CHECK_TOPIC = "voice-order.check";

const startButton = document.querySelector("#startButton");
const statusPill = document.querySelector("#statusPill");
const roomLabel = document.querySelector("#roomLabel");
const transcript = document.querySelector("#transcript");
const checkNumber = document.querySelector("#checkNumber");

let room;
let localTrack;

function setStatus(state) {
  statusPill.dataset.state = state;
  statusPill.textContent = state;
}

function appendLine(role, text) {
  if (!text) return;
  const line = document.createElement("p");
  line.className = `line ${role}`;
  const label = document.createElement("span");
  label.textContent = role;
  const body = document.createElement("strong");
  body.textContent = text;
  line.append(label, body);
  transcript.append(line);
  transcript.scrollTop = transcript.scrollHeight;
}

function resetView() {
  transcript.textContent = "";
  checkNumber.textContent = "-";
  roomLabel.textContent = "No active room";
}

function attachRemoteAudio(track) {
  const element = track.attach();
  element.autoplay = true;
  element.dataset.livekitAudio = "agent";
  document.body.append(element);
}

function handleData(payload, topic) {
  if (topic !== CHECK_TOPIC) return;
  const text = new TextDecoder().decode(payload);
  const data = JSON.parse(text);
  if (Number.isInteger(data.check_number)) {
    checkNumber.textContent = String(data.check_number);
    setStatus("done");
  }
}

function wireRoomEvents(activeRoom) {
  const { RoomEvent, Track } = LivekitClient;

  activeRoom
    .on(RoomEvent.Connected, () => setStatus("listening"))
    .on(RoomEvent.Disconnected, () => {
      if (statusPill.dataset.state !== "done") setStatus("idle");
      startButton.disabled = false;
      startButton.textContent = "Start Order";
    })
    .on(RoomEvent.TrackSubscribed, (track) => {
      if (track.kind === Track.Kind.Audio) attachRemoteAudio(track);
    })
    .on(RoomEvent.DataReceived, (payload, participant, kind, topic) => {
      try {
        handleData(payload, topic);
      } catch (error) {
        appendLine("system", `Could not read check data: ${error.message}`);
      }
    })
    .on(RoomEvent.ActiveSpeakersChanged, (speakers) => {
      const hasAgent = speakers.some((speaker) => !speaker.isLocal);
      if (statusPill.dataset.state !== "done") setStatus(hasAgent ? "speaking" : "listening");
    });

  if (RoomEvent.TranscriptionReceived) {
    activeRoom.on(RoomEvent.TranscriptionReceived, (segments, participant) => {
      for (const segment of segments) {
        if (segment.final) appendLine(participant?.isLocal ? "you" : "agent", segment.text);
      }
    });
  }
}

async function startOrder() {
  resetView();
  setStatus("connecting");
  startButton.disabled = true;
  startButton.textContent = "Connecting";

  const tokenResponse = await fetch(TOKEN_ENDPOINT, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: "{}",
  });
  if (!tokenResponse.ok) {
    throw new Error(`token request failed: ${tokenResponse.status}`);
  }

  const tokenData = await tokenResponse.json();
  roomLabel.textContent = tokenData.room;

  room = new LivekitClient.Room({ adaptiveStream: true, dynacast: true });
  wireRoomEvents(room);

  await room.connect(tokenData.url, tokenData.token);
  localTrack = await LivekitClient.createLocalAudioTrack({
    echoCancellation: true,
    noiseSuppression: true,
    autoGainControl: true,
  });
  await room.localParticipant.publishTrack(localTrack, {
    source: LivekitClient.Track.Source.Microphone,
  });
  appendLine("system", "Microphone connected");
}

startButton.addEventListener("click", async () => {
  try {
    await startOrder();
  } catch (error) {
    setStatus("idle");
    startButton.disabled = false;
    startButton.textContent = "Start Order";
    appendLine("system", error.message);
  }
});

window.addEventListener("beforeunload", () => {
  if (localTrack) localTrack.stop();
  if (room) room.disconnect();
});
