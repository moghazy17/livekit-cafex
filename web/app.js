const TOKEN_ENDPOINT = window.TOKEN_ENDPOINT || "http://localhost:7880/token";
const CHECK_TOPIC = "voice-order.check";
const CART_TOPIC = "voice-order.cart";
const STATE_TOPIC = "voice-order.state";
const AGENT_STATE_ATTRIBUTE = "lk.agent.state";

const startButton = document.querySelector("#startButton");
const statusPill = document.querySelector("#statusPill");
const stateIndicator = document.querySelector("#stateIndicator");
const roomLabel = document.querySelector("#roomLabel");
const transcript = document.querySelector("#transcript");
const checkNumber = document.querySelector("#checkNumber");
const checkSummary = document.querySelector("#checkSummary");
const newOrderButton = document.querySelector("#newOrderButton");
const cartPanel = document.querySelector("#cartPanel");
const cartList = document.querySelector("#cartList");
const cartTotal = document.querySelector("#cartTotal");

let room;
let localTrack;

function setStatus(state) {
  statusPill.dataset.state = state;
  stateIndicator.dataset.state = state;
  statusPill.textContent = state;
}

function setStatusFromAttribute(state) {
  const mapped = {
    initializing: "idle",
    listening: "listening",
    thinking: "thinking",
    speaking: "speaking",
  }[state || "initializing"];
  if (statusPill.dataset.state !== "done") setStatus(mapped || "idle");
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
  checkSummary.textContent = "";
  newOrderButton.hidden = true;
  roomLabel.textContent = "No active room";
  renderCart([], 0);
}

function attachRemoteAudio(track) {
  const element = track.attach();
  element.autoplay = true;
  element.dataset.livekitAudio = "agent";
  document.body.append(element);
}

function renderCart(items, totalQuantity) {
  cartList.textContent = "";
  for (const item of items || []) {
    const row = document.createElement("li");
    row.className = "cart-row";
    const name = document.createElement("span");
    name.className = "cart-row-name";
    name.textContent = item.name;
    const quantity = document.createElement("span");
    quantity.className = "cart-row-qty";
    quantity.textContent = `× ${item.quantity}`;
    row.append(name, quantity);
    cartList.append(row);
  }
  const count = Number.isInteger(totalQuantity) ? totalQuantity : 0;
  cartPanel.dataset.state = count === 0 ? "empty" : "active";
  cartTotal.textContent = `${count} ${count === 1 ? "item" : "items"}`;
}

function renderCheckConfirmation(number, itemCount) {
  const count = Number.isInteger(itemCount) ? itemCount : 0;
  checkNumber.textContent = String(number);
  checkSummary.textContent = `Order placed — check #${number}, ${count} ${count === 1 ? "item" : "items"}`;
  newOrderButton.hidden = false;
}

function handleData(payload, topic) {
  if (![CHECK_TOPIC, CART_TOPIC, STATE_TOPIC].includes(topic)) return;
  const text = new TextDecoder().decode(payload);
  const data = JSON.parse(text);

  if (topic === CART_TOPIC) {
    renderCart(data.items, data.total_quantity);
  } else if (topic === CHECK_TOPIC && Number.isInteger(data.check_number)) {
    renderCheckConfirmation(data.check_number, data.item_count);
    setStatus("done");
  } else if (topic === STATE_TOPIC) {
    setStatusFromAttribute(data.state);
  }
}

function changedIncludesAttribute(changed) {
  if (!changed) return false;
  if (Array.isArray(changed)) return changed.includes(AGENT_STATE_ATTRIBUTE);
  if (changed instanceof Map) return changed.has(AGENT_STATE_ATTRIBUTE);
  if (changed instanceof Set) return changed.has(AGENT_STATE_ATTRIBUTE);
  return Object.prototype.hasOwnProperty.call(changed, AGENT_STATE_ATTRIBUTE);
}

function readChangedAttribute(changed, participant) {
  if (changed instanceof Map) return changed.get(AGENT_STATE_ATTRIBUTE);
  if (changed && !Array.isArray(changed) && !(changed instanceof Set)) {
    return changed[AGENT_STATE_ATTRIBUTE];
  }
  return participant.attributes?.[AGENT_STATE_ATTRIBUTE];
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
        appendLine("system", `Could not read room data: ${error.message}`);
      }
    });

  if (RoomEvent.ParticipantAttributesChanged) {
    activeRoom.on(RoomEvent.ParticipantAttributesChanged, (changed, participant) => {
      if (!participant?.isLocal && changedIncludesAttribute(changed)) {
        setStatusFromAttribute(readChangedAttribute(changed, participant));
      }
    });
  }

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

function resetOrderSession() {
  newOrderButton.hidden = true;
  renderCart([], 0);
  checkNumber.textContent = "-";
  checkSummary.textContent = "";
  setStatus("idle");
  if (localTrack) {
    localTrack.stop();
    localTrack = undefined;
  }
  if (room) {
    room.disconnect();
    room = undefined;
  }
  startButton.disabled = false;
  startButton.textContent = "Start Order";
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

newOrderButton.addEventListener("click", resetOrderSession);

window.addEventListener("beforeunload", () => {
  if (localTrack) localTrack.stop();
  if (room) room.disconnect();
});
