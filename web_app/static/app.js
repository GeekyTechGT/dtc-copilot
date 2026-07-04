// ----------------------------------------------------------------------------
// Stato dell'applicazione
// ----------------------------------------------------------------------------
const state = {
  userId: null,
  sessionId: null,
  teamId: "team1", // sovrascritto da /ui-config
  streaming: false,
};

// Elementi DOM
const el = {
  userSelect: document.getElementById("userSelect"),
  newChatBtn: document.getElementById("newChatBtn"),
  messages: document.getElementById("messages"),
  welcome: document.getElementById("welcome"),
  chat: document.getElementById("chat"),
  form: document.getElementById("composer"),
  input: document.getElementById("input"),
  sendBtn: document.getElementById("sendBtn"),
  sessionInfo: document.getElementById("sessionInfo"),
};

// ----------------------------------------------------------------------------
// Utilità
// ----------------------------------------------------------------------------

// Genera un session id univoco (una "nuova chat")
function newSessionId() {
  if (crypto.randomUUID) return crypto.randomUUID();
  return "sess-" + Date.now() + "-" + Math.random().toString(16).slice(2);
}

// Render Markdown sicuro (con fallback a testo se i CDN non sono caricati)
function renderMarkdown(text) {
  if (window.marked && window.DOMPurify) {
    return DOMPurify.sanitize(marked.parse(text));
  }
  const escaped = text
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  return escaped.replace(/\n/g, "<br>");
}

function scrollToBottom() {
  el.chat.scrollTop = el.chat.scrollHeight;
}

function updateSessionInfo() {
  const shortId = (state.sessionId || "").slice(0, 8);
  el.sessionInfo.textContent = `Sessione ${shortId} · ${state.userId || ""}`;
}

// ----------------------------------------------------------------------------
// Costruzione dei messaggi nel DOM
// ----------------------------------------------------------------------------
function addUserMessage(text) {
  if (el.welcome) el.welcome.style.display = "none";
  const wrap = document.createElement("div");
  wrap.className = "msg msg-user";
  const bubble = document.createElement("div");
  bubble.className = "bubble-user";
  bubble.textContent = text;
  wrap.appendChild(bubble);
  el.messages.appendChild(wrap);
  scrollToBottom();
}

// Crea il contenitore della risposta dell'assistente e restituisce gli handle utili
function addAssistantMessage() {
  const wrap = document.createElement("div");
  wrap.className = "msg msg-assistant";

  const status = document.createElement("div");
  status.className = "status";
  status.innerHTML = '<span class="dot"></span><span class="status-text">Sto pensando…</span>';

  const body = document.createElement("div");
  body.className = "assistant-body caret";

  wrap.appendChild(status);
  wrap.appendChild(body);
  el.messages.appendChild(wrap);
  scrollToBottom();

  return {
    setStatus(t) { status.querySelector(".status-text").textContent = t; },
    hideStatus() { status.style.display = "none"; },
    render(md) { body.innerHTML = renderMarkdown(md); scrollToBottom(); },
    error(msg) {
      status.style.display = "none";
      body.classList.remove("caret");
      body.innerHTML = `<p class="error-text">⚠ ${msg}</p>`;
    },
    done() { body.classList.remove("caret"); },
  };
}

// ----------------------------------------------------------------------------
// Streaming: invio del messaggio all'API AgentOS e parsing degli eventi SSE
// Endpoint:  POST /teams/{team_id}/runs   (multipart/form-data, stream=true)
// Risposta:  text/event-stream  →  event: TeamRunContent / data: {"content": "..."}
// ----------------------------------------------------------------------------
async function sendMessage(text) {
  state.streaming = true;
  el.sendBtn.disabled = true;
  el.input.disabled = true;

  addUserMessage(text);
  const assistant = addAssistantMessage();
  let answer = "";
  let finalFallback = ""; // contenuto completo dagli eventi *Completed (rete di sicurezza)

  try {
    const fd = new FormData();
    fd.append("message", text);
    fd.append("stream", "true");
    fd.append("monitor", "false");
    if (state.userId) fd.append("user_id", state.userId);
    if (state.sessionId) fd.append("session_id", state.sessionId);

    const resp = await fetch(`/teams/${state.teamId}/runs`, {
      method: "POST",
      body: fd,
    });

    if (!resp.ok || !resp.body) {
      const detail = await resp.text().catch(() => "");
      assistant.error(`Errore dall'agente (${resp.status}). ${detail.slice(0, 200)}`);
      return;
    }

    const reader = resp.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      // Gli eventi SSE sono separati da una riga vuota (\n\n)
      const blocks = buffer.split("\n\n");
      buffer = blocks.pop(); // l'ultimo pezzo può essere incompleto: lo teniamo nel buffer

      for (const block of blocks) {
        const ev = parseSSE(block);
        if (!ev) continue;
        // Rete di sicurezza: cattura il contenuto finale completo dagli eventi *Completed
        if (
          (ev.event === "TeamRunCompleted" || ev.event === "TeamRunContentCompleted") &&
          typeof ev.data.content === "string" &&
          ev.data.content
        ) {
          finalFallback = ev.data.content;
        }
        handleEvent(ev, assistant, (delta) => { answer += delta; assistant.render(answer); });
      }
    }
    assistant.hideStatus();
    assistant.done();
    // Se per qualche motivo non sono arrivati i delta, usa il contenuto finale completo.
    if (!answer.trim() && finalFallback.trim()) assistant.render(finalFallback);
    else if (!answer.trim()) assistant.render("_(nessun contenuto ricevuto)_");
  } catch (err) {
    assistant.error(err.message || "Errore imprevisto.");
  } finally {
    state.streaming = false;
    el.sendBtn.disabled = false;
    el.input.disabled = false;
    el.input.focus();
  }
}

// Estrae { event, data } da un blocco SSE testuale
function parseSSE(block) {
  let event = "message";
  const dataLines = [];
  for (const line of block.split("\n")) {
    if (line.startsWith("event:")) event = line.slice(6).trim();
    else if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
  }
  if (dataLines.length === 0) return null;
  let data = {};
  try { data = JSON.parse(dataLines.join("\n")); } catch { data = { content: dataLines.join("\n") }; }
  return { event, data };
}

// Reagisce ai vari tipi di evento di Agno
function handleEvent(ev, assistant, appendDelta) {
  switch (ev.event) {
    case "TeamRunContent":
      // delta incrementale del testo finale
      if (typeof ev.data.content === "string") {
        assistant.hideStatus();
        appendDelta(ev.data.content);
      }
      break;
    case "TeamRunStarted":
      assistant.setStatus("Avvio…");
      break;
    case "TeamToolCallStarted": {
      const tool = ev.data.tool?.tool_name || ev.data.tool_name || "uno strumento";
      assistant.setStatus(`Sto usando ${tool}…`);
      break;
    }
    case "TeamToolCallCompleted":
      assistant.setStatus("Elaboro i risultati…");
      break;
    case "TeamRunError":
      assistant.error(ev.data.content || "Errore durante l'esecuzione.");
      break;
    // gli altri eventi (reasoning, intermediate content, completed…) li ignoriamo:
    // ci interessa solo comporre la risposta finale dai TeamRunContent.
    default:
      break;
  }
}

// ----------------------------------------------------------------------------
// Gestione chat / utente / sessione
// ----------------------------------------------------------------------------
function startNewChat() {
  state.sessionId = newSessionId();
  el.messages.innerHTML = "";
  if (el.welcome) el.welcome.style.display = "";
  updateSessionInfo();
  el.input.focus();
}

// ----------------------------------------------------------------------------
// Eventi UI
// ----------------------------------------------------------------------------
el.form.addEventListener("submit", (e) => {
  e.preventDefault();
  const text = el.input.value.trim();
  if (!text || state.streaming) return;
  el.input.value = "";
  autoResize();
  sendMessage(text);
});

// Invio con Enter, a capo con Shift+Enter
el.input.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    el.form.requestSubmit();
  }
});

// Textarea che cresce con il contenuto
function autoResize() {
  el.input.style.height = "auto";
  el.input.style.height = Math.min(el.input.scrollHeight, 200) + "px";
}
el.input.addEventListener("input", autoResize);

el.newChatBtn.addEventListener("click", startNewChat);

// Cambiare utente = nuova chat (la memoria è per-utente)
el.userSelect.addEventListener("change", () => {
  state.userId = el.userSelect.value;
  startNewChat();
});

// ----------------------------------------------------------------------------
// Avvio: carica la configurazione (le 3 email + team id) e inizializza
// ----------------------------------------------------------------------------
async function init() {
  try {
    const cfg = await (await fetch("/ui-config")).json();
    const users = cfg.user_ids || [];
    if (cfg.team_id) state.teamId = cfg.team_id;
    el.userSelect.innerHTML = "";
    for (const u of users) {
      const opt = document.createElement("option");
      opt.value = u;
      opt.textContent = u;
      el.userSelect.appendChild(opt);
    }
    state.userId = users[0] || null;
  } catch {
    state.userId = null;
  }
  startNewChat();
}

init();
