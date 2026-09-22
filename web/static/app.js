import {
  t,
  getLanguage,
  setLanguage,
  roleName,
  roleHint,
  choiceName,
  gameString,
} from "./i18n.js";
import { reduceEvents } from "./state.js";
const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => [...document.querySelectorAll(selector)];
const portrait = (name) =>
  `/static/assets/${{ A: "portrait-a", B: "portrait-b", C: "portrait-c", D: "portrait-d" }[name] || "portrait"}.webp`;
const esc = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
let snapshot = {
  events: [],
  busy: false,
  done: false,
  pending: null,
  revision: 0,
  error: null,
};
let config = null,
  view = reduceEvents([]),
  sending = false,
  roleHidden = false,
  selectedChoice = "",
  lastRevision = -1,
  lastMessageMarkup = "",
  online = true,
  formInitialized = false;
const openDialog = (id) => {
  const dialog = $(id);
  if (!dialog.open) dialog.showModal();
};
async function api(path, body) {
  let response;
  try {
    response = await fetch(`/api/${path}`, {
      method: body === undefined ? "GET" : "POST",
      headers: body === undefined ? {} : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new Error(t("networkError"));
  }
  if (!response.ok) {
    let data;
    try {
      data = await response.json();
    } catch {}
    const detail = data?.detail;
    throw new Error(typeof detail === "string" ? t(detail) : t("networkError"));
  }
  return response.json();
}
function setError(error) {
  $("#error").hidden = !error;
  $("#error").textContent = error || "";
}
function applyLanguage() {
  setLanguage(getLanguage());
  $("#language").value = getLanguage();
  document.title = `ZINRO — ${t("brandSubtitle")}`;
  $$("[data-i18n]").forEach((el) => (el.textContent = t(el.dataset.i18n)));
  $$("[data-i18n-title]").forEach((el) => {
    el.title = t(el.dataset.i18nTitle);
    el.setAttribute("aria-label", el.title);
  });
  $$("[data-i18n-placeholder]").forEach(
    (el) => (el.placeholder = t(el.dataset.i18nPlaceholder)),
  );
  $("#rules-intro").innerHTML = t("rulesBody")
    .map(([title, text]) => `<h3>${esc(title)}</h3><p>${esc(text)}</p>`)
    .join("");
  populateRoles();
  renderModelPicker();
  render(true);
}
function populateRoles() {
  if (!config) return;
  const select = $("#preferred-role"),
    old = select.value;
  select.innerHTML =
    `<option value="">${esc(t("random"))}</option>` +
    (config.variants[$("#variant").value]?.roles ?? [])
      .filter(
        (role) =>
          $("#variant").value !== "onuw" ||
          (config.decks[$("#deck").value] || "").includes(role),
      )
      .map(
        (role) =>
          `<option value="${esc(role)}">${esc(roleName(role))}</option>`,
      )
      .join("");
  if ([...select.options].some((o) => o.value === old)) select.value = old;
  $("#deck-field").hidden = $("#variant").value !== "onuw";
}
function render(force = false) {
  view = reduceEvents(snapshot.events);
  const active = !!snapshot.events.length && !snapshot.done;
  const phase = view.phase;
  const status = snapshot.busy
    ? t("thinking")
    : snapshot.pending
      ? t("yourTurn")
      : view.outcome
        ? t("finished")
        : snapshot.done
          ? t("paused")
          : t("idle");
  $("#live-status").textContent = status;
  $("#live-status").classList.toggle("busy", snapshot.busy);
  $("#connection").textContent = t(online ? "connected" : "disconnected");
  const titles = {
    idle: "idleTitle",
    night: "nightTitle",
    day: "dayTitle",
    vote: "voteTitle",
    reveal: "revealTitle",
  };
  $("#scene-title").textContent = t(titles[phase] || "idleTitle");
  const round = Math.min(
    view.rounds,
    Math.floor(view.speeches / Math.max(1, view.seats.length)) + 1,
  );
  $("#scene-subtitle").textContent =
    phase === "idle"
      ? t("idleSubtitle")
      : [
          phase === "day"
            ? t("round", { current: round, total: view.rounds })
            : t(
                phase === "night"
                  ? "night"
                  : phase === "vote"
                    ? "vote"
                    : "reveal",
              ),
          view.human ? t("seatLabel", { seat: view.human }) : "",
          status,
        ]
          .filter(Boolean)
          .join(" · ");
  const phases = ["night", "day", "vote", "reveal"];
  $$("[data-phase]").forEach((el) => {
    el.classList.toggle("current", el.dataset.phase === phase);
    el.classList.toggle(
      "complete",
      phases.indexOf(el.dataset.phase) < phases.indexOf(phase),
    );
    if (el.dataset.phase === phase) el.setAttribute("aria-current", "step");
    else el.removeAttribute("aria-current");
  });
  const seats = view.seats.length
    ? view.seats
    : "ABCDE".split("").map((name) => ({ name }));
  $("#seats").innerHTML = seats
    .map(
      (seat) =>
        `<div class="seat ${view.speaker === seat.name && !snapshot.done ? "speaking" : ""}"><img class="seat-image" src="${portrait(seat.name)}" alt=""><div class="seat-label">${esc(seat.name)}${seat.name === view.human ? `<small>${esc(t("you"))}</small>` : ""}</div><div class="seat-status">${esc(view.cards ? roleName(view.cards[seat.name]) : view.speaker === seat.name && !snapshot.done ? t("speaking") : t("waiting"))}</div></div>`,
    )
    .join("");
  $("#center-cards").hidden = view.centerCount === 0;
  $("#center-cards").innerHTML =
    Array.from(
      { length: view.centerCount },
      (_, i) =>
        `<div class="playing-card"><img src="/static/assets/card-back.webp" alt="${esc(t("centerCards"))}"><span>${esc(view.center[i] ? roleName(view.center[i]) : String(i + 1).padStart(2, "0"))}</span></div>`,
    ).join("") + `<p>${esc(t("centerCards"))}</p>`;
  $("#role-name").textContent = roleHidden
    ? t("roleHidden")
    : view.role
      ? roleName(view.role.role)
      : t("roleEmpty");
  $("#role-description").textContent = roleHidden
    ? t("roleHiddenText")
    : view.role
      ? roleHint(view.role.role, view.role.lines.join(" "))
      : t("roleEmptyText");
  $("#private-details").hidden = roleHidden || !view.privateInfo.length;
  $("#private-info").innerHTML = view.privateInfo
    .map((line) => `<p>${esc(gameString(line))}</p>`)
    .join("");
  $("#exact-rules").textContent = view.rules || t("rulesEmpty");
  const messages = $("#messages");
  const nearBottom =
    messages.scrollHeight - messages.scrollTop - messages.clientHeight < 70;
  const markup = view.messages.length
    ? view.messages
        .map((message) => {
          if (message.kind === "gm")
            return `<div class="gm-message"><span class="gm-label">GAME MASTER</span>${esc(gameString(message.text))}</div>`;
          if (message.kind === "votes")
            return `<div class="gm-message"><span class="gm-label">${esc(t("ballots"))}</span>${Object.entries(
              message.ballots,
            )
              .map(([a, b]) => `${esc(a)} → ${esc(choiceName(b))}`)
              .join(" · ")}</div>`;
          if (message.kind === "result")
            return `<section class="result-message"><h3>${esc(gameString(message.headline))}</h3><p>${esc(gameString(message.detail))}</p><p>${esc(t("winners"))}: ${esc(message.winners.join(" · ") || t("noOne"))}</p></section>`;
          return `<article class="message ${message.speaker === view.human ? "self" : ""}"><div class="speaker"><img src="${portrait(message.speaker)}" alt="">${esc(message.speaker)}${message.speaker === view.human ? ` · ${esc(t("you"))}` : ""}</div><div class="bubble">${esc(message.text || t("thinking"))}</div></article>`;
        })
        .join("")
    : `<div class="empty-talk"><i class="bi bi-moon-stars" aria-hidden="true"></i><h3>${esc(t("emptyTitle"))}</h3><p>${esc(t("emptyText"))}</p><span class="tiny">FIVE SEATS. ONE SECRET NIGHT.</span></div>`;
  const messagesChanged = markup !== lastMessageMarkup;
  if (messagesChanged) {
    messages.innerHTML = markup;
    lastMessageMarkup = markup;
    if (nearBottom || force) {
      messages.scrollTop = messages.scrollHeight;
      $("#new-messages").hidden = true;
    } else $("#new-messages").hidden = false;
  }
  const pending = snapshot.pending;
  $("#idle-actions").hidden = active || snapshot.busy || snapshot.done;
  $("#finished-actions").hidden = !snapshot.done || snapshot.busy;
  $("#speech-form").hidden = !pending?.free_text || snapshot.busy;
  $("#choice-form").hidden = !pending || pending.free_text || snapshot.busy;
  $("#stop-game").hidden = !active;
  $("#begin-game").disabled = sending || active || snapshot.busy;
  $("#action-status").textContent = snapshot.error
    ? t("errorHelp")
    : pending?.free_text
      ? t("speechHint")
      : pending
        ? gameString(pending.message) || t("choiceHint")
        : snapshot.busy
          ? t("busyHint")
          : view.outcome
            ? t("endedHint")
            : snapshot.done
              ? t("stoppedHint")
              : "";
  if (snapshot.error) setError(snapshot.error);
  if (pending && !pending.free_text) {
    const signature = JSON.stringify(pending.options) + getLanguage();
    if ($("#choices").dataset.signature !== signature) {
      selectedChoice = "";
      $("#choices").dataset.signature = signature;
      $("#choices").innerHTML =
        `<legend class="sr-only">${esc(t("choose"))}</legend>` +
        (pending.options || [])
          .map(
            (option, i) =>
              `<label><input type="radio" name="choice" value="${esc(option)}"><span>${esc(choiceName(option))}</span></label>`,
          )
          .join("");
    }
    $("#confirm-choice").textContent = t(
      ["vote", "runoff"].includes(pending.kind) ? "confirmVote" : "confirm",
    );
    $("#confirm-choice").disabled = !selectedChoice || sending;
  } else {
    $("#choices").dataset.signature = "";
    selectedChoice = "";
  }
  $('#speech-form button[type="submit"]').disabled =
    sending || !$("#speech").value.trim();
  $("#skip-speech").disabled = sending;
  if (messagesChanged && (nearBottom || force))
    requestAnimationFrame(() => {
      messages.scrollTop = messages.scrollHeight;
    });
}
function accept(data) {
  snapshot = data;
  lastRevision = data.revision;
  render();
}
async function poll() {
  try {
    const data = await api("state");
    online = true;
    if (data.revision !== lastRevision || data.error !== snapshot.error)
      accept(data);
    $("#connection").textContent = t("connected");
  } catch {
    online = false;
    $("#connection").textContent = t("disconnected");
  } finally {
    setTimeout(poll, snapshot.busy ? 500 : 1500);
  }
}
function readConfig() {
  const values = Object.fromEntries(new FormData($("#settings-form")));
  return {
    ...values,
    rounds: Number(values.rounds),
    seed: values.seed === "" ? null : Number(values.seed),
  };
}
function savePreferences(values) {
  const { api_key, ...safe } = values;
  try {
    localStorage.setItem("zinro-preferences", JSON.stringify(safe));
  } catch {}
}
function initializeForm() {
  if (formInitialized) return;
  let saved = {};
  try {
    saved = JSON.parse(localStorage.getItem("zinro-preferences") || "{}");
  } catch {}
  const values = { ...config.defaults, language: getLanguage(), ...saved };
  for (const [name, value] of Object.entries(values)) {
    const field = $("#settings-form").elements.namedItem(name);
    if (field && value !== null) field.value = String(value);
  }
  populateRoles();
  if (saved.role) $("#preferred-role").value = saved.role;
  renderModelPicker();
  formInitialized = true;
}
async function submitReply(value) {
  if (sending || !snapshot.pending) return;
  sending = true;
  setError("");
  render();
  try {
    accept(await api("reply", { value, revision: snapshot.revision }));
    $("#speech").value = "";
  } catch (error) {
    setError(error.message);
    try {
      accept(await api("state"));
    } catch {}
  } finally {
    sending = false;
    render();
  }
}
async function loadHistory() {
  const list = $("#history-list");
  list.textContent = t("loading");
  $("#history-detail").hidden = true;
  try {
    const rows = await api("history");
    list.innerHTML = rows.length
      ? rows
          .map(
            (row) =>
              `<div class="history-row"><div><strong>${esc(new Date(row.date).toLocaleString(getLanguage(), { dateStyle: "medium", timeStyle: "short" }))}</strong><small>${esc(row.variant === "onuw" ? t("standard") : t("classic"))} · ${esc(row.outcome || t("paused"))}</small></div><button class="secondary" data-history-id="${esc(row.id)}" data-resume="${row.resumable}">${esc(t(row.resumable ? "resume" : "review"))}</button></div>`,
          )
          .join("")
      : `<p class="muted">${esc(t("emptyHistory"))}</p>`;
  } catch (error) {
    list.textContent = error.message;
  }
}
$("#history-list").addEventListener("click", async (event) => {
  const button = event.target.closest("[data-history-id]");
  if (!button) return;
  button.disabled = true;
  try {
    if (button.dataset.resume === "true") {
      if (!config) throw new Error(t("networkError"));
      initializeForm();
      accept(
        await api("resume", {
          ...readConfig(),
          game_id: button.dataset.historyId,
        }),
      );
      $("#history-dialog").close();
      setError("");
    } else {
      const data = await api(
        `history/detail?game_id=${encodeURIComponent(button.dataset.historyId)}`,
      );
      $("#history-detail").textContent = data.text;
      $("#history-detail").hidden = false;
      $("#history-detail").scrollIntoView({ block: "start" });
    }
  } catch (error) {
    $("#history-detail").textContent = error.message;
    $("#history-detail").hidden = false;
  } finally {
    button.disabled = false;
  }
});
$("#settings-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (sending) return;
  sending = true;
  $("#settings-error").textContent = "";
  $("#begin-game").disabled = true;
  try {
    const values = readConfig();
    const data = await api("start", values);
    savePreferences(values);
    roleHidden = false;
    setError("");
    accept(data);
    $("#settings-dialog").close();
    $("#actions").focus({ preventScroll: true });
    if (innerWidth <= 780) $("#actions").scrollIntoView({ block: "center" });
    $("#speech").value = "";
  } catch (error) {
    $("#settings-error").textContent = error.message;
  } finally {
    sending = false;
    render();
  }
});
let availableModels = [];
let modelRequest = 0;
let modelStatus = "";
let modelsLoaded = false;
function renderModelPicker() {
  const current = $("#model").value;
  const found = availableModels.includes(current);
  $("#model-picker").innerHTML =
    availableModels
      .map((model) => `<option value="${esc(model)}">${esc(model)}</option>`)
      .join("") + `<option value="">${esc(t("manualModel"))}</option>`;
  $("#model-picker").value = found ? current : "";
  $("#manual-model-field").hidden = found;
  // Keep the canonical form field enabled so FormData includes the selected ID.
  $("#model-status").textContent = modelStatus
    ? t(modelStatus, { count: availableModels.length })
    : "";
}
function invalidateModels() {
  modelRequest++;
  modelsLoaded = false;
  availableModels = [];
  modelStatus = "";
  $("#check-models").disabled = false;
  renderModelPicker();
}
$("#model-picker").addEventListener("change", () => {
  if ($("#model-picker").value) {
    $("#model").value = $("#model-picker").value;
    $("#manual-model-field").hidden = true;
  } else {
    $("#manual-model-field").hidden = false;
    $("#model").focus();
  }
});
async function loadModels({ chooseDefault = false } = {}) {
  const request = ++modelRequest;
  const button = $("#check-models");
  button.disabled = true;
  modelStatus = "checking";
  $("#model-status").textContent = t(modelStatus);
  try {
    const data = await api("models", readConfig());
    if (request !== modelRequest) return;
    availableModels = [
      ...new Set(
        data.models.filter(
          (model) => typeof model === "string" && model.trim(),
        ),
      ),
    ];
    if (
      chooseDefault &&
      availableModels.length &&
      !availableModels.includes($("#model").value)
    )
      $("#model").value = availableModels[0];
    if (modelStatus !== "geminiDefault")
      modelStatus = availableModels.length ? "modelFound" : "noModels";
    modelsLoaded = true;
    // An explicit refresh preserves the current model; connection changes select a valid default.
    renderModelPicker();
  } catch (error) {
    if (request !== modelRequest) return;
    availableModels = [];
    modelStatus = "";
    renderModelPicker();
    $("#model-status").textContent = error.message;
  } finally {
    if (request === modelRequest) button.disabled = false;
  }
}
$("#check-models").addEventListener("click", () => loadModels());
function useGeminiDefaults() {
  invalidateModels();
  $("#base-url").value =
    "https://generativelanguage.googleapis.com/v1beta/openai";
  $("#model").value = "gemini-3.5-flash-lite";
  availableModels = [$("#model").value];
  modelStatus = "geminiDefault";
  modelsLoaded = true;
  renderModelPicker();
}
$("#provider").addEventListener("change", () => {
  if ($("#provider").value === "custom") {
    useGeminiDefaults();
  } else {
    $("#base-url").value = "http://localhost:11434";
    $("#model").value = config?.defaults.model || "qwen3.8:27b";
    invalidateModels();
    loadModels({ chooseDefault: true });
  }
});
$("#base-url").addEventListener("input", invalidateModels);
$("#base-url").addEventListener("change", () => {
  if ($("#base-url").validity.valid) loadModels({ chooseDefault: true });
});
$("#model").addEventListener("input", () => {
  modelRequest++;
  $("#check-models").disabled = false;
  modelStatus = "";
  $("#model-status").textContent = "";
});
$("[name=api_key]").addEventListener("input", invalidateModels);
$("#variant").addEventListener("change", populateRoles);
$("#deck").addEventListener("change", populateRoles);
$("#speech-form").addEventListener("submit", (event) => {
  event.preventDefault();
  if ($("#speech").value.trim()) submitReply($("#speech").value.trim());
});
$("#speech").addEventListener("input", () => {
  $('#speech-form button[type="submit"]').disabled =
    sending || !$("#speech").value.trim();
});
$("#speech").addEventListener("keydown", (event) => {
  if (
    !event.isComposing &&
    (event.ctrlKey || event.metaKey) &&
    event.key === "Enter"
  ) {
    event.preventDefault();
    $("#speech-form").requestSubmit();
  }
});
$("#skip-speech").addEventListener("click", () => submitReply(""));
$("#choice-form").addEventListener("change", (event) => {
  selectedChoice = event.target.value;
  $("#confirm-choice").disabled = false;
});
$("#choice-form").addEventListener("submit", (event) => {
  event.preventDefault();
  if (selectedChoice) submitReply(selectedChoice);
});
$("#stop-game").addEventListener("click", () => openDialog("#confirm-dialog"));
$("#confirm-stop").addEventListener("click", async () => {
  try {
    accept(await api("stop", {}));
    $("#confirm-dialog").close();
  } catch (error) {
    setError(error.message);
    $("#confirm-dialog").close();
  }
});
$("#hide-role").addEventListener("click", () => {
  roleHidden = !roleHidden;
  render();
});
$("#new-messages").addEventListener("click", () => {
  $("#messages").scrollTop = $("#messages").scrollHeight;
  $("#new-messages").hidden = true;
});
$("#messages").addEventListener("scroll", () => {
  const el = $("#messages");
  if (el.scrollHeight - el.scrollTop - el.clientHeight < 70)
    $("#new-messages").hidden = true;
});
for (const id of ["#settings-open", "#start-open", "#new-game"])
  $(id).addEventListener("click", () => {
    if (config) initializeForm();
    $("#settings-error").textContent = "";
    openDialog("#settings-dialog");
    if (config && !modelsLoaded) loadModels({ chooseDefault: true });
  });
$("#history-open").addEventListener("click", () => {
  openDialog("#history-dialog");
  loadHistory();
});
$("#rules-open").addEventListener("click", () => openDialog("#rules-dialog"));
$("#play-nav").addEventListener("click", () => {
  $("#table-stage").scrollIntoView({ block: "center", behavior: "smooth" });
});
$$("[data-close]").forEach((button) =>
  button.addEventListener("click", () => button.closest("dialog").close()),
);
$("#language").addEventListener("change", () => {
  setLanguage($("#language").value);
  applyLanguage();
  if ($("#history-dialog").open) loadHistory();
});
applyLanguage();
try {
  config = await api("bootstrap");
  $("#variant").innerHTML = Object.entries(config.variants)
    .map(
      ([id, variant]) =>
        `<option value="${esc(id)}"${["onuw", "classic"].includes(id) ? ` data-i18n="${id === "onuw" ? "standard" : "classic"}"` : ""}>${esc(id === "onuw" ? t("standard") : id === "classic" ? t("classic") : variant.title)}</option>`,
    )
    .join("");
  initializeForm();
  accept(await api("state"));
} catch (error) {
  online = false;
  setError(error.message);
}
poll();
