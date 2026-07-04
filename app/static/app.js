// ----------------------------------------------------------------------------
// DTC Copilot demo UI -- a thin client over the instrumented POST /query contract
// (requirements.md §3.1). Every request here also drives the Prometheus metrics,
// structured logs and OpenTelemetry traces described in docs/observability.md.
// ----------------------------------------------------------------------------

const state = { sending: false };

const el = {
  messages: document.getElementById("messages"),
  welcome: document.getElementById("welcome"),
  chat: document.getElementById("chat"),
  form: document.getElementById("composer"),
  input: document.getElementById("input"),
  sendBtn: document.getElementById("sendBtn"),
  newChatBtn: document.getElementById("newChatBtn"),
  logToggleBtn: document.getElementById("logToggleBtn"),
  logInputWrap: document.getElementById("logInputWrap"),
  logInput: document.getElementById("logInput"),
};

function renderMarkdown(text) {
  if (window.marked && window.DOMPurify) {
    return DOMPurify.sanitize(marked.parse(text));
  }
  const escaped = text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  return escaped.replace(/\n/g, "<br>");
}

function scrollToBottom() {
  el.chat.scrollTop = el.chat.scrollHeight;
}

function addUserMessage(question, log) {
  if (el.welcome) el.welcome.style.display = "none";
  const wrap = document.createElement("div");
  wrap.className = "msg msg-user";
  const bubble = document.createElement("div");
  bubble.className = "bubble-user";
  bubble.textContent = log ? `${question}\n\n[+ log fragment attached]` : question;
  wrap.appendChild(bubble);
  el.messages.appendChild(wrap);
  scrollToBottom();
}

function addAssistantMessage() {
  const wrap = document.createElement("div");
  wrap.className = "msg msg-assistant";

  const status = document.createElement("div");
  status.className = "status";
  status.innerHTML = '<span class="dot"></span><span class="status-text">Retrieving + calling the LLM…</span>';

  const body = document.createElement("div");
  body.className = "assistant-body";

  const badges = document.createElement("div");
  badges.className = "badges";

  const footer = document.createElement("div");
  footer.className = "meta-footer";

  wrap.appendChild(status);
  wrap.appendChild(body);
  wrap.appendChild(badges);
  wrap.appendChild(footer);
  el.messages.appendChild(wrap);
  scrollToBottom();

  return {
    error(msg) {
      status.style.display = "none";
      body.innerHTML = `<p class="error-text">⚠ ${msg}</p>`;
    },
    renderResult(result) {
      status.style.display = "none";
      body.innerHTML = renderMarkdown(result.answer);

      const badgeHtml = [];
      for (const code of result.codes_referenced) {
        const known = result.codes_in_kb.includes(code);
        badgeHtml.push(`<span class="badge badge-code ${known ? "badge-ok" : "badge-warn"}">${code}</span>`);
      }
      if (result.hallucination_flag) {
        badgeHtml.push('<span class="badge badge-warn">⚠ possible hallucination</span>');
      }
      badges.innerHTML = badgeHtml.join("");

      footer.innerHTML = [
        `${result.latency_ms} ms`,
        `${result.retrieval_hits} retrieval hits`,
        `${result.tokens.prompt}+${result.tokens.completion} tokens`,
        `€${result.estimated_cost_eur.toFixed(6)} est. cost`,
      ]
        .map((t) => `<span>${t}</span>`)
        .join("");

      scrollToBottom();
    },
  };
}

async function sendMessage(question, log) {
  state.sending = true;
  el.sendBtn.disabled = true;
  el.input.disabled = true;

  addUserMessage(question, log);
  const assistant = addAssistantMessage();

  try {
    const resp = await fetch("/query", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question, log: log || null }),
    });

    if (!resp.ok) {
      const detail = await resp.text().catch(() => "");
      assistant.error(`Request failed (${resp.status}). ${detail.slice(0, 300)}`);
      return;
    }

    const result = await resp.json();
    assistant.renderResult(result);
  } catch (err) {
    assistant.error(err.message || "Unexpected error.");
  } finally {
    state.sending = false;
    el.sendBtn.disabled = false;
    el.input.disabled = false;
    el.input.focus();
  }
}

// ----------------------------------------------------------------------------
// UI wiring
// ----------------------------------------------------------------------------
el.form.addEventListener("submit", (e) => {
  e.preventDefault();
  const question = el.input.value.trim();
  const log = el.logInput.value.trim();
  if (!question || state.sending) return;
  el.input.value = "";
  el.logInput.value = "";
  el.logInputWrap.classList.remove("open");
  autoResize();
  sendMessage(question, log);
});

el.input.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    el.form.requestSubmit();
  }
});

function autoResize() {
  el.input.style.height = "auto";
  el.input.style.height = Math.min(el.input.scrollHeight, 200) + "px";
}
el.input.addEventListener("input", autoResize);

el.logToggleBtn.addEventListener("click", () => {
  el.logInputWrap.classList.toggle("open");
});

el.newChatBtn.addEventListener("click", () => {
  el.messages.innerHTML = "";
  if (el.welcome) el.welcome.style.display = "";
});
