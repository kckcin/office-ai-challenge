const state = {
  token: localStorage.getItem("token") || "",
  apiKey: localStorage.getItem("apiKey") || "",
  sessionId: localStorage.getItem("chatSessionId") || "",
  lastPayload: null,
};

const authPanel = document.getElementById("auth-panel");
const chatLayout = document.getElementById("chat-layout");
const appFooter = document.getElementById("app-footer");
const messagesEl = document.getElementById("messages");
const phaseEl = document.getElementById("phase");
const agentModeEl = document.getElementById("agent-mode");
const sessionIdEl = document.getElementById("session-id");
const agentCreativeBtn = document.getElementById("agent-creative-btn");
const agentPlannerBtn = document.getElementById("agent-planner-btn");
const agentCard = document.getElementById("agent-card");
const planMetaCard = document.getElementById("plan-meta-card");
const newChatBtn = document.getElementById("new-chat-btn");
const pdpImageEl = document.getElementById("pdp-image");
const pdpImageWrap = document.getElementById("pdp-image-wrap");
const pdpPreviewTitle = document.getElementById("pdp-preview-title");
const creativeImageEl = document.getElementById("creative-image");
const creativeImageWrap = document.getElementById("creative-image-wrap");
const creativeMetaEl = document.getElementById("creative-meta");
const planMetaEl = document.getElementById("plan-meta");
const publishBtn = document.getElementById("publish-btn");
const chatForm = document.getElementById("chat-form");
const messageInput = document.getElementById("message-input");

const metaHeaderBtn = document.getElementById("meta-header-btn");
const metaHeaderDot = document.getElementById("meta-header-dot");
const metaModal = document.getElementById("meta-modal");
const metaModalBackdrop = document.getElementById("meta-modal-backdrop");
const metaModalClose = document.getElementById("meta-modal-close");
const metaStatusEl = document.getElementById("meta-status");
const metaSetupHintEl = document.getElementById("meta-setup-hint");
const metaConnectBtn = document.getElementById("meta-connect-btn");
const metaDisconnectBtn = document.getElementById("meta-disconnect-btn");
const metaSelectPanel = document.getElementById("meta-select-panel");
const metaAdAccountSelect = document.getElementById("meta-ad-account");
const metaPageSelect = document.getElementById("meta-page");
const metaSaveBtn = document.getElementById("meta-save-btn");

const planAdAccountSelect = document.getElementById("plan-ad-account");
const planPageSelect = document.getElementById("plan-page");
const planMetaContinueBtn = document.getElementById("plan-meta-continue");

function headers() {
  const value = {};
  if (state.token) {
    value.Authorization = `Bearer ${state.token}`;
  } else if (state.apiKey) {
    value["X-API-Key"] = state.apiKey;
  }
  value["Content-Type"] = "application/json";
  return value;
}

function openMetaModal() {
  metaModal.classList.remove("hidden");
  refreshMetaStatus();
}

function closeMetaModal() {
  metaModal.classList.add("hidden");
}

function showChatLayout() {
  authPanel.classList.add("hidden");
  chatLayout.classList.remove("hidden");
  appFooter.classList.remove("hidden");
}

function startNewChat() {
  state.sessionId = "";
  state.lastPayload = null;
  localStorage.removeItem("chatSessionId");
  messagesEl.innerHTML = "";
  agentCard.classList.remove("hidden");
  planMetaCard.classList.add("hidden");
  updateAgentButtons(null);
  clearPreviewPanels();
  agentModeEl.textContent = "—";
  phaseEl.textContent = "selecting_agent";
  sessionIdEl.textContent = "—";
  publishBtn.classList.add("hidden");
}

function appendMessage(role, text) {
  const node = document.createElement("div");
  node.className = `message ${role}`;
  node.textContent = text;
  messagesEl.appendChild(node);
  messagesEl.scrollTop = messagesEl.scrollHeight;
}

function clearPreviewPanels() {
  pdpImageWrap.classList.add("hidden");
  pdpPreviewTitle.classList.add("hidden");
  pdpImageEl.removeAttribute("src");
  creativeImageWrap.classList.add("hidden");
  creativeImageEl.removeAttribute("src");
  creativeMetaEl.textContent = "No creative yet.";
  planMetaEl.textContent = "No plan yet.";
}

function updateAgentButtons(agentMode) {
  agentCreativeBtn.classList.toggle("active", agentMode === "creative");
  agentPlannerBtn.classList.toggle("active", agentMode === "planner");
}

function formatCreativeSummary(creative) {
  if (!creative) return "No creative yet.";
  return [
    `Product: ${creative.product_title || creative.headline || "—"}`,
    `Price: ${creative.product_price || "—"}`,
    `Headline: ${creative.headline || "—"}`,
    `CTA: ${creative.call_to_action || "—"}`,
    `Status: ${creative.status || "—"}`,
  ].join("\n");
}

function formatPlanSummary(plan) {
  if (!plan) return "No plan yet.";
  return [
    `Campaign: ${plan.campaign_name}`,
    `Strategy: ${plan.ad_set_strategy}`,
    `Daily budget: ${plan.daily_budget}`,
    `Schedule: ${plan.schedule_summary}`,
    `Targeting: ${plan.targeting_summary}`,
    `Status: ${plan.status || "—"}`,
  ].join("\n");
}

function applyPayload(payload) {
  if (!payload) return;
  state.lastPayload = payload;

  phaseEl.textContent = payload.phase || "—";
  agentModeEl.textContent = payload.agent_mode || "—";
  sessionIdEl.textContent = payload.session_id || "—";

  agentCard.classList.remove("hidden");
  updateAgentButtons(payload.agent_mode);

  if (payload.session_id) {
    state.sessionId = payload.session_id;
    localStorage.setItem("chatSessionId", state.sessionId);
  }

  if (payload.requires_meta_selection) {
    planMetaCard.classList.remove("hidden");
    loadPlanMetaOptions();
  } else {
    planMetaCard.classList.add("hidden");
  }

  if (payload.pdp_preview?.extracted_image_url) {
    pdpImageEl.src = payload.pdp_preview.extracted_image_url;
    pdpImageWrap.classList.remove("hidden");
    pdpPreviewTitle.classList.remove("hidden");
  } else if (payload.phase !== "awaiting_pdp_image_confirmation") {
    pdpImageWrap.classList.add("hidden");
    pdpPreviewTitle.classList.add("hidden");
  }

  if (payload.creative) {
    const heroSrc = payload.creative.enhanced_image_url || payload.creative.image_url;
    if (heroSrc) {
      creativeImageEl.src = heroSrc;
      creativeImageWrap.classList.remove("hidden");
    }
    creativeMetaEl.textContent = formatCreativeSummary(payload.creative);
  }

  if (payload.plan) {
    planMetaEl.textContent = formatPlanSummary(payload.plan);
  }

  const showPublish =
    payload.can_publish && payload.phase !== "activated" && !payload.is_activated;
  publishBtn.classList.toggle("hidden", !showPublish);
  publishBtn.disabled = !payload.can_publish;

  if (payload.meta_ready) {
    metaHeaderDot.classList.add("connected");
  } else {
    metaHeaderDot.classList.remove("connected");
  }
}

function parseApiError(text) {
  try {
    const body = JSON.parse(text);
    if (typeof body.detail === "string") {
      return body.detail;
    }
    return text;
  } catch {
    return text;
  }
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: { ...headers(), ...(options.headers || {}) },
  });
  if (!response.ok) {
    const text = await response.text();
    throw new Error(parseApiError(text) || `Request failed (${response.status})`);
  }
  if (response.status === 204) {
    return null;
  }
  return response.json();
}

function renderMetaStatus(status) {
  if (!status.connected) {
    metaStatusEl.textContent = "Not connected";
    metaStatusEl.classList.remove("connected");
    metaDisconnectBtn.classList.add("hidden");
    metaSelectPanel.classList.add("hidden");
    metaHeaderDot.classList.remove("connected", "ready");
    return;
  }

  metaDisconnectBtn.classList.remove("hidden");
  metaHeaderDot.classList.add("connected");

  if (status.ready_for_activation) {
    metaStatusEl.textContent = `Connected: ${status.ad_account_name} / ${status.page_name}`;
    metaStatusEl.classList.add("connected");
    metaSelectPanel.classList.add("hidden");
    metaHeaderDot.classList.add("ready");
    return;
  }

  metaStatusEl.textContent = `Logged in as ${status.meta_user_name || "Meta user"}. Select ad account & page.`;
  metaStatusEl.classList.add("connected");
  metaSelectPanel.classList.remove("hidden");
}

async function populateMetaSelects(accountSelect, pageSelect) {
  const [accounts, pages] = await Promise.all([
    api("/auth/meta/ad-accounts"),
    api("/auth/meta/pages"),
  ]);

  accountSelect.innerHTML = accounts
    .map((a) => `<option value="${a.id}">${a.name} (${a.id})</option>`)
    .join("");
  pageSelect.innerHTML = pages
    .map((p) => `<option value="${p.id}">${p.name}</option>`)
    .join("");
  return { accounts, pages };
}

async function loadMetaOptions() {
  await populateMetaSelects(metaAdAccountSelect, metaPageSelect);
}

async function loadPlanMetaOptions() {
  try {
    await populateMetaSelects(planAdAccountSelect, planPageSelect);
  } catch (error) {
    appendMessage("assistant", `Could not load Meta accounts: ${error.message}`);
  }
}

async function refreshMetaSetup() {
  try {
    const setup = await api("/auth/meta/setup");
    metaSetupHintEl.textContent = setup.setup_hint;
    metaConnectBtn.disabled = !setup.configured;
    if (!setup.configured) {
      metaStatusEl.textContent = "Meta OAuth not configured on server";
      metaStatusEl.classList.remove("connected");
    }
    return setup.configured;
  } catch (error) {
    metaSetupHintEl.textContent = `Could not read Meta setup: ${error.message}`;
    metaConnectBtn.disabled = true;
    return false;
  }
}

async function refreshMetaStatus() {
  if (!state.token && !state.apiKey) return;
  const oauthReady = await refreshMetaSetup();
  if (!oauthReady) return;
  try {
    const status = await api("/auth/meta/status");
    renderMetaStatus(status);
    if (status.connected && !status.ready_for_activation) {
      await loadMetaOptions();
    }
  } catch (error) {
    metaStatusEl.textContent = `Meta status error: ${error.message}`;
  }
}

async function connectMeta() {
  const payload = await api("/auth/meta/login-url");
  window.location.href = payload.url;
}

async function saveMetaSelection() {
  const accountOption = metaAdAccountSelect.selectedOptions[0];
  const pageOption = metaPageSelect.selectedOptions[0];
  const status = await api("/auth/meta/select", {
    method: "POST",
    body: JSON.stringify({
      ad_account_id: metaAdAccountSelect.value,
      page_id: metaPageSelect.value,
    }),
  });
  renderMetaStatus(status);
  appendMessage(
    "assistant",
    `Meta connected: ${status.ad_account_name} / ${status.page_name}`
  );
  if (state.lastPayload) {
    applyPayload({ ...state.lastPayload, meta_ready: true });
  }
}

async function disconnectMeta() {
  await api("/auth/meta/disconnect", { method: "DELETE" });
  renderMetaStatus({ connected: false });
}

async function continuePlanMeta() {
  if (!state.sessionId) {
    appendMessage("assistant", "Start a chat session first.");
    return;
  }
  const accountOption = planAdAccountSelect.selectedOptions[0];
  const pageOption = planPageSelect.selectedOptions[0];
  const payload = await api(`/chat/${state.sessionId}/plan-meta`, {
    method: "POST",
    body: JSON.stringify({
      ad_account_id: planAdAccountSelect.value,
      page_id: planPageSelect.value,
      ad_account_name: accountOption?.textContent?.split(" (")[0] || undefined,
      page_name: pageOption?.textContent || undefined,
    }),
  });
  appendMessage("assistant", payload.reply);
  applyPayload(payload);
}

async function publishCampaign() {
  if (!state.sessionId) return;
  publishBtn.disabled = true;
  try {
    const payload = await api(`/chat/${state.sessionId}/publish`, { method: "POST" });
    appendMessage("assistant", payload.reply);
    applyPayload(payload);
  } catch (error) {
    appendMessage("assistant", `Publish failed: ${error.message}`);
    publishBtn.disabled = false;
  }
}

async function restoreSession() {
  if (!state.sessionId) return;
  try {
    const payload = await api(`/chat/${state.sessionId}`);
    applyPayload(payload);
    if (payload.requires_meta_selection) {
      await loadPlanMetaOptions();
    }
  } catch {
    state.sessionId = "";
    localStorage.removeItem("chatSessionId");
  }
}

async function sendMessage(message) {
  appendMessage("user", message);
  const payload = await api("/chat", {
    method: "POST",
    body: JSON.stringify({
      message,
      session_id: state.sessionId || null,
    }),
  });
  appendMessage("assistant", payload.reply);
  applyPayload(payload);
  if (payload.requires_meta_selection) {
    await loadPlanMetaOptions();
  }
}

async function beginChatAfterAuth() {
  showChatLayout();
  refreshMetaStatus();
  startNewChat();
  appendMessage(
    "assistant",
    "Welcome! Pick **Creative Agent** or **Campaign Planner** in the sidebar. Completed creative and plan stay in the preview until you publish or start a new chat."
  );
}

document.getElementById("login-btn").addEventListener("click", async () => {
  const username = document.getElementById("username").value.trim();
  const password = document.getElementById("password").value;
  const payload = await api("/auth/login", {
    method: "POST",
    body: JSON.stringify({ username, password }),
  });
  state.token = payload.access_token;
  localStorage.setItem("token", state.token);
  await beginChatAfterAuth();
});

document.getElementById("api-key-btn").addEventListener("click", async () => {
  state.apiKey = document.getElementById("api-key").value.trim();
  localStorage.setItem("apiKey", state.apiKey);
  await beginChatAfterAuth();
});

metaHeaderBtn.addEventListener("click", openMetaModal);
metaModalBackdrop.addEventListener("click", closeMetaModal);
metaModalClose.addEventListener("click", closeMetaModal);

metaConnectBtn.addEventListener("click", async () => {
  try {
    await connectMeta();
  } catch (error) {
    appendMessage("assistant", `Meta connect error: ${error.message}`);
  }
});

metaSaveBtn.addEventListener("click", async () => {
  try {
    await saveMetaSelection();
  } catch (error) {
    appendMessage("assistant", `Meta save error: ${error.message}`);
  }
});

metaDisconnectBtn.addEventListener("click", async () => {
  try {
    await disconnectMeta();
  } catch (error) {
    appendMessage("assistant", `Meta disconnect error: ${error.message}`);
  }
});

planMetaContinueBtn.addEventListener("click", async () => {
  try {
    await continuePlanMeta();
  } catch (error) {
    appendMessage("assistant", `Plan setup error: ${error.message}`);
  }
});

publishBtn.addEventListener("click", publishCampaign);

chatForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const message = messageInput.value.trim();
  if (!message) return;
  messageInput.value = "";
  try {
    await sendMessage(message);
  } catch (error) {
    appendMessage("assistant", `Error: ${error.message}`);
  }
});

document.querySelectorAll(".chip[data-msg]").forEach((button) => {
  button.addEventListener("click", async () => {
    messageInput.value = button.dataset.msg;
    chatForm.requestSubmit();
  });
});

document.querySelectorAll(".agent-btn").forEach((button) => {
  button.addEventListener("click", async () => {
    try {
      await sendMessage(button.dataset.agent);
    } catch (error) {
      appendMessage("assistant", `Error: ${error.message}`);
    }
  });
});

newChatBtn.addEventListener("click", beginChatAfterAuth);

if (state.token || state.apiKey) {
  showChatLayout();
  refreshMetaStatus();

  const params = new URLSearchParams(window.location.search);
  if (params.get("meta_connected") === "1") {
    beginChatAfterAuth();
    openMetaModal();
    appendMessage("assistant", "Meta login successful. Select your ad account and Facebook Page.");
    window.history.replaceState({}, "", "/");
  } else if (state.sessionId) {
    restoreSession().then(() => {
      appendMessage(
        "assistant",
        "Welcome back. Your saved creative and plan are restored in the preview panel."
      );
    });
  } else {
    beginChatAfterAuth();
  }
}
