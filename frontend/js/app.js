/* =========================================================================
 * StudyMate AI — frontend logic (vanilla JavaScript)
 * -------------------------------------------------------------------------
 * This single file wires the dashboard UI to the FastAPI backend.
 * It is written in plain JavaScript with small, readable helper functions so
 * it is easy to follow if you are new to frontend code.
 *
 * The backend API used here:
 *   GET    /api/health
 *   GET    /api/settings
 *   GET    /api/stats
 *   GET    /api/documents
 *   POST   /api/documents/upload          (multipart form, field name "files")
 *   DELETE /api/documents/{id}
 *   POST   /api/documents/{id}/reprocess
 *   POST   /api/chat
 *   GET    /api/chat/sessions
 *   GET    /api/chat/sessions/{id}
 *   DELETE /api/chat/sessions/{id}
 *   POST   /api/study/summary | /notes | /explain | /quiz | /quiz/score
 *   POST   /api/agent                     (autonomous agent: plans + calls tools)
 *   GET    /api/agent/tools
 *
 * Administrator-only (every route is also guarded on the server):
 *   GET    /api/admin/overview
 *   GET    /api/admin/users               (search + pagination)
 *   GET    /api/admin/users/{id}
 *   GET    /api/admin/users/{id}/activity
 *   POST   /api/admin/users/{id}/disable | /reactivate | /revoke-sessions
 *   GET    /api/admin/activity
 * ========================================================================= */

/* ---------- Tiny DOM helpers ---------- */
const el = (id) => document.getElementById(id);

function escapeHtml(value) {
  return String(value == null ? "" : value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

/* ---------- Toast notifications ---------- */
let toastTimer = null;
function toast(message, type = "") {
  const node = el("toast");
  node.textContent = message;
  node.className = "toast show" + (type ? " " + type : "");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    node.className = "toast" + (type ? " " + type : "");
  }, 4200);
}

/* ---------- API wrapper ---------- */
async function api(path, options = {}) {
  const response = await fetch(path, options);
  const text = await response.text();
  let data = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch (err) {
      data = { detail: text };
    }
  }
  if (!response.ok) {
    // A missing or expired session sends the visitor back to the sign-in screen.
    if (response.status === 401) handleUnauthorized();
    throw new Error(errorDetail(data, response.status));
  }
  return data;
}

/* Turn an API error body into a readable message. */
function errorDetail(data, status) {
  let detail = (data && (data.detail || data.message)) || "Request failed (" + status + ")";
  if (Array.isArray(detail)) {
    detail = detail.map((item) => (item && (item.msg || item.detail)) || "Invalid value").join("; ");
  } else if (typeof detail !== "string") {
    detail = JSON.stringify(detail);
  }
  return detail;
}

/* JSON request helper used by the authentication screens. */
async function request(path, { method = "GET", body } = {}) {
  const options = { method };
  if (body !== undefined) {
    options.headers = { "Content-Type": "application/json" };
    options.body = JSON.stringify(body);
  }
  const response = await fetch(path, options);
  const text = await response.text();
  let data = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch (err) {
      data = { detail: text };
    }
  }
  if (!response.ok) {
    const error = new Error(errorDetail(data, response.status));
    error.status = response.status;
    throw error;
  }
  return data;
}

/* ---------------------------------------------------------------- *
 * Minimal markdown -> HTML converter (safe: text is escaped first)
 * Supports # headings, **bold**, *italic*, `code`, - lists, 1. lists.
 * ---------------------------------------------------------------- */
function renderInline(text) {
  return text
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/\*([^*]+)\*/g, "<em>$1</em>");
}

function renderMarkdown(text) {
  if (!text) return "";
  const lines = escapeHtml(text).split(/\r?\n/);
  let html = "";
  let listType = null;
  const closeList = () => {
    if (listType) {
      html += "</" + listType + ">";
      listType = null;
    }
  };

  for (const raw of lines) {
    const line = raw.trim();
    if (!line) {
      closeList();
      continue;
    }
    let match;
    if ((match = line.match(/^(#{1,6})\s+(.*)$/))) {
      closeList();
      const level = Math.min(match[1].length, 3);
      html += "<h" + level + ">" + renderInline(match[2]) + "</h" + level + ">";
    } else if ((match = line.match(/^[-*+]\s+(.*)$/))) {
      if (listType !== "ul") {
        closeList();
        html += "<ul>";
        listType = "ul";
      }
      html += "<li>" + renderInline(match[1]) + "</li>";
    } else if ((match = line.match(/^\d+[.)]\s+(.*)$/))) {
      if (listType !== "ol") {
        closeList();
        html += "<ol>";
        listType = "ol";
      }
      html += "<li>" + renderInline(match[1]) + "</li>";
    } else {
      closeList();
      html += "<p>" + renderInline(line) + "</p>";
    }
  }
  closeList();
  return html;
}

/* ---------- Citation rendering ---------- */
function renderCitations(citations) {
  if (!citations || !citations.length) return "";
  const items = citations
    .map((cite) => {
      const page = cite.page != null ? ", page " + cite.page : "";
      let score = "";
      if (typeof cite.score === "number" && cite.score > 0 && cite.score < 1) {
        score = " · " + Math.round(cite.score * 100) + "% match";
      }
      return (
        '<div class="citation">' +
        '<div class="src">' +
        escapeHtml(cite.filename) +
        page +
        score +
        "</div>" +
        '<div class="snip">' +
        escapeHtml(cite.snippet || "") +
        "</div>" +
        "</div>"
      );
    })
    .join("");
  return '<div class="citations"><div class="head">Sources</div>' + items + "</div>";
}

/* ---------- Shared state ---------- */
const state = {
  view: "dashboard",
  documents: [],
  notesSelection: new Set(), // document ids selected on the notes page
  quizSelection: new Set(), // document ids selected on the quiz page
  chatSessionId: null,
  agentSessionId: null, // conversation id used by the AI Agent view
  quiz: null, // the quiz currently displayed
  pollTimer: null,
  timer: { running: false, remaining: 25 * 60, handle: null },
  theme: "light", // "light", "dark" or "system"
  profile: null, // the signed-in user's profile (name, avatar, theme ...)
  // Administrator dashboard: current page, filters and loaded accounts.
  admin: { page: 1, pageSize: 20, total: 0, query: "", status: "all", users: [], detailId: null },
};

const VIEW_META = {
  dashboard: ["Dashboard", "Your study overview"],
  chat: ["AI Chat", "Ask questions grounded in your documents"],
  agent: ["AI Agent", "An autonomous assistant that plans and uses tools"],
  documents: ["My Documents", "Upload, index and manage your library"],
  notes: ["Study Notes", "Summaries, revision notes and explanations"],
  quiz: ["Quiz Center", "Test yourself with generated questions"],
  exam: ["Exam Preparation", "Focus timer and practice exams"],
  profile: ["My Profile", "Your account details and picture"],
  account: ["Account Settings", "Password, appearance and preferences"],
  settings: ["Settings", "Engine status and configuration"],
  admin: ["Admin Dashboard", "Users, sessions and activity monitoring"],
};

/* ===================================================================== *
 * Navigation
 * ===================================================================== */
function switchView(view) {
  state.view = view;
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.view === view);
  });
  document.querySelectorAll(".view").forEach((section) => {
    section.classList.toggle("active", section.id === "view-" + view);
  });

  const meta = VIEW_META[view] || ["StudyMate AI", ""];
  el("page-title").textContent = meta[0];
  el("page-subtitle").textContent = meta[1];
  const crumbs = el("crumbs");
  if (crumbs) crumbs.textContent = "StudyMate AI / " + meta[0];

  // Close the mobile sidebar after a navigation click.
  el("sidebar").classList.remove("open");
  const backdrop = el("sidebar-backdrop");
  if (backdrop) backdrop.classList.remove("show");

  // Load fresh data for the view we just opened.
  if (view === "dashboard") loadStats();
  if (view === "documents") loadDocuments();
  if (view === "chat") loadSessions();
  if (view === "agent") loadAgentView();
  if (view === "notes") renderNotesDocDropdown();
  if (view === "quiz") renderDocumentChips();
  if (view === "profile") loadProfileView();
  if (view === "account") loadAccountView();
  if (view === "settings") loadSettings();
  if (view === "admin") loadAdminView();
}

/* ===================================================================== *
 * Health / system status (sidebar footer + settings page)
 * ===================================================================== */
async function loadHealth() {
  try {
    const health = await api("/api/health");
    el("sb-status").className = "status-dot ok";
    el("sb-status-text").textContent = "Online";
    el("sb-version").textContent = "v" + health.version + " · " + health.documents_indexed + " indexed";
    el("dash-system").innerHTML =
      '<div class="inline" style="flex-wrap:wrap;gap:28px;">' +
      '<div><div class="muted">Embedding model</div><div><strong>' +
      escapeHtml(health.embedding_model) +
      "</strong></div></div>" +
      '<div><div class="muted">Answer model</div><div><strong>' +
      escapeHtml(health.llm_model) +
      "</strong></div></div>" +
      '<div><div class="muted">Gemini</div><div>' +
      (health.gemini_configured
        ? '<span class="badge indexed">configured</span>'
        : '<span class="badge failed">missing API key</span>') +
      "</div></div>" +
      "</div>";
  } catch (err) {
    el("sb-status").className = "status-dot warn";
    el("sb-status-text").textContent = "Offline";
    console.error(err);
  }
}

/* ===================================================================== *
 * Dashboard
 * ===================================================================== */
async function loadStats() {
  try {
    const stats = await api("/api/stats");
    el("stat-documents").textContent = stats.documents;
    el("stat-indexed").textContent = stats.indexed_documents;
    el("stat-chunks").textContent = stats.chunks;
    el("stat-sessions").textContent = stats.chat_sessions;

    if (!stats.recent_documents.length) {
      el("dash-recent").innerHTML = '<div class="empty">No documents yet. Upload one to get started.</div>';
    } else {
      el("dash-recent").innerHTML =
        '<div class="table-wrap"><table><thead><tr><th>File</th><th>Status</th><th>Chunks</th></tr></thead><tbody>' +
        stats.recent_documents
          .map(
            (doc) =>
              '<tr><td><div class="file-cell"><span class="file-icon">' +
              fileIcon(doc.file_type) +
              '</span><span class="file-name">' +
              escapeHtml(doc.filename) +
              "</span></div></td><td>" +
              statusBadge(doc.status) +
              "</td><td>" +
              doc.num_chunks +
              "</td></tr>"
          )
          .join("") +
        "</tbody></table></div>";
    }
    loadHealth();
  } catch (err) {
    toast(err.message, "error");
  }
}

/* ===================================================================== *
 * Documents
 * ===================================================================== */
function statusBadge(status) {
  return '<span class="badge ' + escapeHtml(status) + '">' + escapeHtml(status) + "</span>";
}

function formatBytes(bytes) {
  if (!bytes) return "0 B";
  const units = ["B", "KB", "MB"];
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return value.toFixed(unit === 0 ? 0 : 1) + " " + units[unit];
}

function formatDate(iso) {
  if (!iso) return "";
  const date = new Date(iso);
  if (isNaN(date)) return "";
  return date.toLocaleString();
}

/* Small inline SVG marked per file type (PDF / DOCX / plain text). */
function fileIcon(type) {
  const value = String(type || "").toLowerCase();
  if (value.includes("pdf")) {
    return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M14 3v5h5"/><path d="M6 2h8l5 5v13a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V3a1 1 0 0 1 1-1Z"/><path d="M8.5 13h7M8.5 16.5h4"/></svg>';
  }
  if (value.includes("doc")) {
    return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M14 3v5h5"/><path d="M6 2h8l5 5v13a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V3a1 1 0 0 1 1-1Z"/><path d="M8.5 12h7M8.5 15h7M8.5 18h4"/></svg>';
  }
  return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M14 3v5h5"/><path d="M6 2h8l5 5v13a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V3a1 1 0 0 1 1-1Z"/><path d="M8.5 13h7M8.5 16.5h2.5"/></svg>';
}

async function loadDocuments() {
  try {
    state.documents = await api("/api/documents");
    renderDocuments();
    updateDocumentSelectors();
    schedulePollIfProcessing();
  } catch (err) {
    toast(err.message, "error");
  }
}

function renderDocuments() {
  const container = el("documents-table");
  if (!state.documents.length) {
    container.innerHTML = '<div class="empty">Your library is empty. Upload a PDF, DOCX or TXT file above.</div>';
    return;
  }

  const rows = state.documents
    .map((doc) => {
      const error = doc.error ? '<div class="muted">' + escapeHtml(doc.error) + "</div>" : "";
      const canReprocess = doc.status === "failed" || doc.status === "pending";
      return (
        "<tr>" +
        "<td>" +
        '<div class="file-cell"><span class="file-icon">' +
        fileIcon(doc.file_type) +
        '</span><span class="file-name">' +
        escapeHtml(doc.filename) +
        "</span></div>" +
        error +
        "</td>" +
        '<td><span class="badge type">' +
        escapeHtml(doc.file_type) +
        "</span></td>" +
        "<td>" +
        statusBadge(doc.status) +
        "</td>" +
        "<td>" +
        doc.num_pages +
        "</td>" +
        "<td>" +
        doc.num_chunks +
        "</td>" +
        "<td>" +
        formatBytes(doc.size_bytes) +
        "</td>" +
        "<td>" +
        formatDate(doc.uploaded_at) +
        "</td>" +
        '<td><div class="btn-row">' +
        (canReprocess
          ? '<button class="btn small" data-action="reprocess" data-id="' + doc.id + '">Reprocess</button>'
          : "") +
        '<button class="btn danger small" data-action="delete" data-id="' + doc.id + '">Delete</button>' +
        "</div></td>" +
        "</tr>"
      );
    })
    .join("");

  container.innerHTML =
    '<div class="table-wrap"><table><thead><tr>' +
    "<th>File</th><th>Type</th><th>Status</th><th>Pages</th><th>Chunks</th><th>Size</th><th>Uploaded</th><th></th>" +
    "</tr></thead><tbody>" +
    rows +
    "</tbody></table></div>";
}

// Refresh the list every few seconds while background indexing is still running.
function schedulePollIfProcessing() {
  const processing = state.documents.some((doc) => doc.status === "processing" || doc.status === "pending");
  if (state.pollTimer) {
    clearInterval(state.pollTimer);
    state.pollTimer = null;
  }
  if (processing) {
    state.pollTimer = setInterval(loadDocuments, 2500);
  }
}

async function uploadFiles(fileList) {
  const files = Array.from(fileList || []);
  if (!files.length) return;

  const form = new FormData();
  files.forEach((file) => form.append("files", file));

  el("upload-progress").innerHTML = '<span class="spinner"></span> Uploading ' + files.length + " file(s)…";
  try {
    const result = await api("/api/documents/upload", { method: "POST", body: form });
    const parts = [];
    if (result.documents.length) parts.push(result.documents.length + " uploaded");
    if (result.duplicates.length) parts.push(result.duplicates.length + " duplicate");
    if (result.rejected.length) parts.push(result.rejected.length + " rejected");
    el("upload-progress").textContent = result.message + (parts.length ? " (" + parts.join(", ") + ")" : "");
    toast(result.message, result.documents.length ? "success" : "");
    await loadDocuments();
  } catch (err) {
    el("upload-progress").textContent = "";
    toast(err.message, "error");
  }
}

async function deleteDocument(id) {
  const doc = state.documents.find((item) => item.id === id);
  const name = doc ? doc.filename : "this document";
  if (!confirm("Delete \"" + name + "\"? This removes its chunks and vectors.")) return;
  try {
    await api("/api/documents/" + id, { method: "DELETE" });
    toast("Deleted " + name, "success");
    state.notesSelection.delete(id);
    state.quizSelection.delete(id);
    await loadDocuments();
  } catch (err) {
    toast(err.message, "error");
  }
}

async function reprocessDocument(id) {
  try {
    await api("/api/documents/" + id + "/reprocess", { method: "POST" });
    toast("Re-indexing started.", "success");
    await loadDocuments();
  } catch (err) {
    toast(err.message, "error");
  }
}

/* Update the chat + agent scope selects and the notes/quiz chip lists. */
function fillScopeSelect(selectId, previous) {
  const select = el(selectId);
  if (!select) return;
  const options = ['<option value="">All documents</option>'];
  state.documents
    .filter((doc) => doc.status === "indexed")
    .forEach((doc) => {
      options.push('<option value="' + doc.id + '">' + escapeHtml(doc.filename) + "</option>");
    });
  select.innerHTML = options.join("");
  if (previous && state.documents.some((doc) => doc.id === previous)) select.value = previous;
}

function updateDocumentSelectors() {
  const chatSelect = el("chat-doc-select");
  fillScopeSelect("chat-doc-select", chatSelect.value);
  updateChatScopeLabel();

  const agentSelect = el("agent-doc-select");
  fillScopeSelect("agent-doc-select", agentSelect ? agentSelect.value : "");
  updateAgentScopeLabel();
}

function updateChatScopeLabel() {
  const select = el("chat-doc-select");
  const option = select.options[select.selectedIndex];
  el("chat-scope").textContent = "Searching: " + (option ? option.textContent : "all documents");
}

/* Render the clickable document "chips" used on the quiz page. */
function renderDocumentChips() {
  const container = el("quiz-doc-chips");
  if (!container) return;
  const indexed = state.documents.filter((doc) => doc.status === "indexed");
  if (!indexed.length) {
    container.innerHTML = '<span class="muted">No indexed documents yet.</span>';
    return;
  }
  container.innerHTML = indexed
    .map(
      (doc) =>
        '<span class="chip' +
        (state.quizSelection.has(doc.id) ? " selected" : "") +
        '" data-id="' +
        doc.id +
        '">' +
        escapeHtml(doc.filename) +
        "</span>"
    )
    .join("");
}

/* Study Notes uses a multi-select dropdown to choose which documents to use. */
function renderNotesDocDropdown() {
  const panel = el("notes-doc-panel");
  if (!panel) return;
  const indexed = state.documents.filter((doc) => doc.status === "indexed");

  // Forget any selection whose document was deleted.
  Array.from(state.notesSelection).forEach((id) => {
    if (!indexed.some((doc) => doc.id === id)) state.notesSelection.delete(id);
  });

  if (!indexed.length) {
    panel.innerHTML = '<div class="dropdown-empty">No indexed documents yet.</div>';
    updateNotesDocLabel();
    return;
  }

  panel.innerHTML =
    '<div class="dropdown-actions">' +
    '<button type="button" class="link-btn" data-doc-action="all">Select all</button>' +
    '<button type="button" class="link-btn" data-doc-action="none">Clear</button>' +
    "</div>" +
    indexed
      .map(
        (doc) =>
          '<label class="dropdown-item">' +
          '<input type="checkbox" value="' +
          doc.id +
          '"' +
          (state.notesSelection.has(doc.id) ? " checked" : "") +
          " />" +
          '<span class="di-name">' +
          escapeHtml(doc.filename) +
          "</span>" +
          '<span class="di-meta">' +
          doc.num_chunks +
          " chunks</span></label>"
      )
      .join("");
  updateNotesDocLabel();
}

/* Update the dropdown button text to summarise the current selection. */
function updateNotesDocLabel() {
  const label = el("notes-doc-value");
  if (!label) return;
  const count = state.notesSelection.size;
  if (!count) {
    label.textContent = "All indexed documents";
  } else if (count === 1) {
    const doc = state.documents.find((item) => state.notesSelection.has(item.id));
    label.textContent = doc ? doc.filename : "1 document selected";
  } else {
    label.textContent = count + " documents selected";
  }
}

function toggleChip(event, selection) {
  const chip = event.target.closest(".chip");
  if (!chip) return;
  const id = chip.dataset.id;
  if (selection.has(id)) selection.delete(id);
  else selection.add(id);
  chip.classList.toggle("selected", selection.has(id));
}

/* ===================================================================== *
 * Chat
 * ===================================================================== */
async function loadSessions() {
  try {
    const sessions = await api("/api/chat/sessions");
    const container = el("session-list");
    if (!sessions.length) {
      container.innerHTML = '<div class="empty">No conversations yet.</div>';
      return;
    }
    container.innerHTML = sessions
      .map(
        (session) =>
          '<div class="session-item' +
          (session.id === state.chatSessionId ? " active" : "") +
          '" data-id="' +
          session.id +
          '">' +
          '<div class="title">' +
          escapeHtml(session.title) +
          "</div>" +
          '<div class="meta"><span>' +
          session.message_count +
          " msgs</span><span>" +
          formatDate(session.updated_at) +
          "</span></div>" +
          "</div>"
      )
      .join("");
  } catch (err) {
    toast(err.message, "error");
  }
}

function clearMessages() {
  el("messages").innerHTML = "";
}

function addMessage(role, content, citations, options = {}) {
  const messages = el("messages");
  const node = document.createElement("div");
  node.className = "msg " + role;
  const avatar = role === "user" ? "You" : "AI";
  let body;
  if (options.html) {
    body = content;
  } else if (role === "assistant") {
    body = '<div class="markdown">' + renderMarkdown(content) + "</div>";
  } else {
    body = "<div>" + escapeHtml(content) + "</div>";
  }
  node.innerHTML =
    '<div class="avatar">' +
    avatar +
    '</div><div class="bubble">' +
    body +
    (options.insufficient
      ? '<div class="insufficient">Not enough evidence in the documents to answer confidently.</div>'
      : "") +
    renderCitations(citations) +
    "</div>";
  messages.appendChild(node);
  messages.scrollTop = messages.scrollHeight;
  return node;
}

async function openSession(sessionId) {
  try {
    const detail = await api("/api/chat/sessions/" + sessionId);
    state.chatSessionId = sessionId;
    clearMessages();
    detail.messages.forEach((message) => {
      addMessage(message.role, message.content, message.citations);
    });
    if (!detail.messages.length) {
      addMessage("assistant", "Hi! Ask me anything about your uploaded documents.", []);
    }
    await loadSessions();
  } catch (err) {
    toast(err.message, "error");
  }
}

function startNewChat() {
  state.chatSessionId = null;
  clearMessages();
  addMessage("assistant", "New chat started. What would you like to study?", []);
  loadSessions();
}

async function sendMessage() {
  const input = el("chat-input");
  const question = input.value.trim();
  if (!question) {
    toast("Please type a question first.", "error");
    return;
  }

  const sendBtn = el("send-btn");
  sendBtn.disabled = true;
  input.value = "";
  addMessage("user", question, []);

  // Show a temporary "thinking" bubble.
  const thinking = addMessage("assistant", '<span class="spinner"></span> Thinking…', [], { html: true });

  const documentIds = el("chat-doc-select").value ? [el("chat-doc-select").value] : null;

  try {
    const response = await api("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        question: question,
        session_id: state.chatSessionId,
        document_ids: documentIds,
      }),
    });

    thinking.remove();
    state.chatSessionId = response.session_id;
    addMessage("assistant", response.answer, response.citations, {
      insufficient: response.insufficient_evidence,
    });
    await loadSessions();
  } catch (err) {
    thinking.remove();
    addMessage("assistant", "Sorry, something went wrong: " + err.message, []);
    toast(err.message, "error");
  } finally {
    sendBtn.disabled = false;
    input.focus();
  }
}

async function deleteChatSession(sessionId) {
  if (!confirm("Delete this conversation?")) return;
  try {
    await api("/api/chat/sessions/" + sessionId, { method: "DELETE" });
    if (state.chatSessionId === sessionId) startNewChat();
    else await loadSessions();
  } catch (err) {
    toast(err.message, "error");
  }
}

/* ===================================================================== *
 * AI Agent Mode
 * ===================================================================== */
function updateAgentScopeLabel() {
  const select = el("agent-doc-select");
  const label = el("agent-scope");
  if (!select || !label) return;
  const option = select.options[select.selectedIndex];
  label.textContent = "Scope: " + (option ? option.textContent : "all documents");
}

async function loadAgentTools() {
  try {
    const tools = await api("/api/agent/tools");
    el("agent-tools").innerHTML = tools
      .map(
        (tool) =>
          '<span class="chip" title="' +
          escapeHtml(tool.description) +
          '">' +
          escapeHtml(tool.name) +
          "</span>"
      )
      .join("");
  } catch (err) {
    el("agent-tools").innerHTML = '<span class="muted">Could not load tools.</span>';
  }
}

function loadAgentView() {
  updateDocumentSelectors();
  if (!el("agent-messages").children.length) startNewAgentRun();
}

function startNewAgentRun() {
  state.agentSessionId = null;
  el("agent-messages").innerHTML = "";
  el("agent-status").textContent = "";
  el("agent-trace").innerHTML =
    '<div class="empty">The agent\'s plan, tool calls and observations will appear here.</div>';
  addAgentMessage(
    "assistant",
    "Hi! Tell me what you want to do and I'll plan the steps, then use my tools. " +
      'For example: "Summarize chapter 2, then quiz me on the key ideas."',
    []
  );
}

function addAgentMessage(role, content, citations, options = {}) {
  const messages = el("agent-messages");
  const node = document.createElement("div");
  node.className = "msg " + role;
  const avatar = role === "user" ? "You" : "AG";
  let body;
  if (options.html) {
    body = content;
  } else if (role === "assistant") {
    body = '<div class="markdown">' + renderMarkdown(content) + "</div>";
  } else {
    body = "<div>" + escapeHtml(content) + "</div>";
  }
  node.innerHTML =
    '<div class="avatar">' +
    avatar +
    '</div><div class="bubble">' +
    body +
    (options.insufficient
      ? '<div class="insufficient">The agent stopped before finishing — try a more specific request.</div>'
      : "") +
    renderCitations(citations) +
    "</div>";
  messages.appendChild(node);
  messages.scrollTop = messages.scrollHeight;
  return node;
}

function renderAgentTrace(steps, stoppedReason) {
  const container = el("agent-trace");
  if (!steps || !steps.length) {
    container.innerHTML = '<div class="empty">No steps were recorded.</div>';
    return;
  }
  container.innerHTML = steps
    .map((step) => {
      const isFinal = step.tool === "final_answer";
      const label = isFinal ? "Final answer" : escapeHtml(step.tool);
      const hasArgs = step.arguments && Object.keys(step.arguments).length;
      const args = hasArgs
        ? '<div class="args">input: ' + escapeHtml(JSON.stringify(step.arguments)) + "</div>"
        : "";
      return (
        '<div class="trace-step' +
        (isFinal ? " final" : "") +
        '">' +
        '<div class="head"><span class="tool">' +
        label +
        '</span><span class="muted">Step ' +
        step.step +
        "</span></div>" +
        (step.thought ? '<div class="thought">' + escapeHtml(step.thought) + "</div>" : "") +
        args +
        '<div class="obs">' +
        escapeHtml(step.observation || "") +
        "</div>" +
        "</div>"
      );
    })
    .join("");
  if (stoppedReason === "max_steps") {
    container.innerHTML +=
      '<div class="insufficient">Stopped after reaching the step limit.</div>';
  }
}

async function sendAgentMessage() {
  const input = el("agent-input");
  const message = input.value.trim();
  if (!message) {
    toast("Tell the agent what you need first.", "error");
    return;
  }

  const button = el("agent-send-btn");
  button.disabled = true;
  input.value = "";
  addAgentMessage("user", message, []);

  const thinking = addAgentMessage(
    "assistant",
    '<span class="spinner"></span> Planning and choosing tools…',
    [],
    { html: true }
  );
  el("agent-status").innerHTML = '<span class="spinner"></span> Working…';

  const documentIds = el("agent-doc-select").value ? [el("agent-doc-select").value] : null;

  try {
    const response = await api("/api/agent", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        message: message,
        session_id: state.agentSessionId,
        document_ids: documentIds,
      }),
    });

    thinking.remove();
    state.agentSessionId = response.session_id;
    addAgentMessage("assistant", response.answer, response.citations, {
      insufficient: response.stopped_reason === "max_steps",
    });
    renderAgentTrace(response.steps, response.stopped_reason);
    el("agent-status").textContent = response.tools_used.length
      ? response.tools_used.length + " tool call(s)"
      : "answered directly";
  } catch (err) {
    thinking.remove();
    addAgentMessage("assistant", "Sorry, something went wrong: " + err.message, []);
    el("agent-status").textContent = "";
    toast(err.message, "error");
  } finally {
    button.disabled = false;
    input.focus();
  }
}

/* ===================================================================== *
 * Study notes / summaries / explanations
 * ===================================================================== */
function selectedOrNull(set) {
  return set.size ? Array.from(set) : null;
}

async function runStudy(endpoint, payload, statusEl, outputEl, citationEl) {
  statusEl.innerHTML = '<span class="spinner"></span> Working…';
  try {
    const result = await api(endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    outputEl.innerHTML = renderMarkdown(result.summary || "");
    citationEl.innerHTML = renderCitations(result.citations);
    statusEl.textContent = result.cached ? "Loaded from cache" : "Done";
  } catch (err) {
    statusEl.textContent = "";
    toast(err.message, "error");
  }
}

function generateSummary(mode) {
  runStudy(
    "/api/study/summary",
    { document_ids: selectedOrNull(state.notesSelection), mode: mode },
    el("notes-status"),
    el("notes-output"),
    el("notes-citations")
  );
}

function generateNotes() {
  runStudy(
    "/api/study/notes",
    { document_ids: selectedOrNull(state.notesSelection) },
    el("notes-status"),
    el("notes-output"),
    el("notes-citations")
  );
}

function explainTopicFromNotes() {
  const topic = el("notes-topic").value.trim();
  if (!topic) {
    toast("Type a topic to explain.", "error");
    return;
  }
  runStudy(
    "/api/study/explain",
    { document_ids: selectedOrNull(state.notesSelection), question: topic },
    el("notes-status"),
    el("notes-output"),
    el("notes-citations")
  );
}

/* ===================================================================== *
 * Quiz
 * ===================================================================== */
async function generateQuiz() {
  const statusEl = el("quiz-status");
  statusEl.innerHTML = '<span class="spinner"></span> Building quiz…';
  try {
    const quiz = await api("/api/study/quiz", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        document_ids: selectedOrNull(state.quizSelection),
        num_mcq: Number(el("quiz-mcq").value) || 0,
        num_true_false: Number(el("quiz-tf").value) || 0,
        num_short_answer: Number(el("quiz-sa").value) || 0,
      }),
    });
    state.quiz = quiz;
    statusEl.textContent = quiz.cached ? "Loaded from cache" : "Ready";
    renderQuiz();
  } catch (err) {
    statusEl.textContent = "";
    toast(err.message, "error");
  }
}

function renderQuiz() {
  const quiz = state.quiz;
  const area = el("quiz-area");
  if (!quiz || !quiz.questions.length) {
    area.innerHTML = '<div class="empty">Generate a quiz to begin.</div>';
    el("quiz-actions").innerHTML = "";
    return;
  }

  area.innerHTML = quiz.questions.map((question, index) => renderQuestion(question, index)).join("");

  el("quiz-actions").innerHTML =
    '<button class="btn primary" id="submit-quiz-btn">Submit answers</button>' +
    '<button class="btn" id="regenerate-quiz-btn">Generate another</button>';

  el("regenerate-quiz-btn").addEventListener("click", generateQuiz);
  el("submit-quiz-btn").addEventListener("click", submitQuiz);
}

function renderQuestion(question, index) {
  const typeLabel = {
    mcq: "Multiple choice",
    true_false: "True / False",
    short_answer: "Short answer",
  }[question.type] || question.type;

  let body = "";
  if (question.type === "short_answer") {
    body =
      '<textarea data-answer="' +
      question.id +
      '" placeholder="Type your answer…" style="min-height:60px;"></textarea>';
  } else {
    body = question.options
      .map(
        (option, optIndex) =>
          '<label class="option"><input type="radio" name="' +
          question.id +
          '" value="' +
          escapeHtml(option) +
          '" /><span>' +
          String.fromCharCode(65 + optIndex) +
          ". " +
          escapeHtml(option) +
          "</span></label>"
      )
      .join("");
  }

  return (
    '<div class="question" id="question-' +
    question.id +
    '">' +
    '<div class="q-head"><span class="badge type">' +
    escapeHtml(typeLabel) +
    "</span><span class=\"muted\">Q" +
    (index + 1) +
    "</span></div>" +
    '<div class="q-text">' +
    escapeHtml(question.question) +
    "</div>" +
    body +
    '<div class="explanation hidden" id="explanation-' +
    question.id +
    '"></div>' +
    "</div>"
  );
}

function collectAnswers() {
  const answers = {};
  (state.quiz.questions || []).forEach((question) => {
    if (question.type === "short_answer") {
      const field = document.querySelector('[data-answer="' + question.id + '"]');
      answers[question.id] = field ? field.value.trim() : "";
    } else {
      const chosen = document.querySelector('input[name="' + question.id + '"]:checked');
      answers[question.id] = chosen ? chosen.value : "";
    }
  });
  return answers;
}

async function submitQuiz() {
  const button = el("submit-quiz-btn");
  button.disabled = true;
  button.innerHTML = '<span class="spinner"></span> Scoring…';
  try {
    const result = await api("/api/study/quiz/score", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ quiz_id: state.quiz.quiz_id, answers: collectAnswers() }),
    });
    renderQuizResult(result);
  } catch (err) {
    toast(err.message, "error");
    button.disabled = false;
    button.textContent = "Submit answers";
  }
}

function renderQuizResult(result) {
  const percent = result.score;
  const banner =
    '<div class="score-banner"><div class="num">' +
    percent.toFixed(0) +
    '%</div><div class="muted">' +
    result.correct +
    " of " +
    result.total +
    " correct</div></div>";

  const details = result.details
    .map((item) => {
      const question = (state.quiz.questions || []).find((q) => q.id === item.id) || {};
      let options = "";
      if (question.type === "mcq" || question.type === "true_false") {
        options = (question.options || [])
          .map((option) => {
            let cls = "option";
            const isCorrect = option === item.correct_answer;
            const isChosen = option === item.your_answer;
            if (isCorrect) cls += " correct";
            else if (isChosen) cls += " wrong";
            return (
              '<div class="' +
              cls +
              '"><span>' +
              escapeHtml(option) +
              (isCorrect ? " ✓" : "") +
              (isChosen && !isCorrect ? " ✗" : "") +
              "</span></div>"
            );
          })
          .join("");
      } else {
        options =
          '<div class="muted">Your answer: ' +
          escapeHtml(item.your_answer || "(blank)") +
          "</div><div class=\"muted\">Model answer: " +
          escapeHtml(item.correct_answer) +
          "</div>";
      }
      return (
        '<div class="question">' +
        '<div class="q-text">' +
        escapeHtml(item.question) +
        " " +
        (item.correct ? '<span class="badge indexed">Correct</span>' : '<span class="badge failed">Review</span>') +
        "</div>" +
        options +
        (item.explanation ? '<div class="explanation">' + escapeHtml(item.explanation) + "</div>" : "") +
        "</div>"
      );
    })
    .join("");

  el("quiz-area").innerHTML = banner + details;
  el("quiz-actions").innerHTML = '<button class="btn primary" id="new-quiz-btn">New quiz</button>';
  el("new-quiz-btn").addEventListener("click", () => {
    state.quiz = null;
    el("quiz-area").innerHTML = '<div class="empty">Generate a quiz to begin.</div>';
    el("quiz-actions").innerHTML = "";
  });
}

/* ===================================================================== *
 * Exam preparation
 * ===================================================================== */
function updateTimerDisplay() {
  const minutes = Math.floor(state.timer.remaining / 60);
  const seconds = state.timer.remaining % 60;
  const node = el("exam-timer");
  node.textContent = String(minutes).padStart(2, "0") + ":" + String(seconds).padStart(2, "0");
  node.classList.toggle("low", state.timer.remaining <= 60);
}

function startTimer() {
  if (state.timer.running) return;
  state.timer.running = true;
  state.timer.handle = setInterval(() => {
    state.timer.remaining -= 1;
    if (state.timer.remaining <= 0) {
      state.timer.remaining = 0;
      stopTimer();
      toast("Time is up! Take a short break.", "success");
    }
    updateTimerDisplay();
  }, 1000);
}

function stopTimer() {
  state.timer.running = false;
  if (state.timer.handle) {
    clearInterval(state.timer.handle);
    state.timer.handle = null;
  }
}

function resetTimer() {
  stopTimer();
  state.timer.remaining = 25 * 60;
  updateTimerDisplay();
}

function explainTopicExam() {
  const topic = el("exam-topic").value.trim();
  if (!topic) {
    toast("Type a topic to explain.", "error");
    return;
  }
  const output = el("exam-output");
  const citations = el("exam-citations");
  output.innerHTML = '<span class="spinner"></span> Working…';
  api("/api/study/explain", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question: topic }),
  })
    .then((result) => {
      output.innerHTML = renderMarkdown(result.summary || "");
      citations.innerHTML = renderCitations(result.citations);
    })
    .catch((err) => {
      output.innerHTML = '<div class="empty">Could not generate an explanation.</div>';
      toast(err.message, "error");
    });
}

function examPractice() {
  // Reuse the quiz generator with a sensible practice-exam mix.
  el("quiz-mcq").value = 4;
  el("quiz-tf").value = 3;
  el("quiz-sa").value = 3;
  state.quizSelection = new Set();
  switchView("quiz");
  generateQuiz();
}

/* ===================================================================== *
 * Settings
 * ===================================================================== */
async function loadSettings() {
  try {
    const health = await api("/api/health");
    const config = await api("/api/settings");

    el("settings-health").innerHTML =
      '<p><strong>Status:</strong> ' +
      escapeHtml(health.status) +
      "</p>" +
      '<p><strong>Version:</strong> ' +
      escapeHtml(health.version) +
      "</p>" +
      '<p><strong>Documents indexed:</strong> ' +
      health.documents_indexed +
      "</p>" +
      '<p><strong>Total chunks:</strong> ' +
      health.total_chunks +
      "</p>" +
      '<p><strong>Gemini API key:</strong> ' +
      (health.gemini_configured
        ? '<span class="badge indexed">configured</span>'
        : '<span class="badge failed">missing</span>') +
      "</p>";

    el("settings-config").innerHTML =
      '<p><strong>Application:</strong> ' +
      escapeHtml(config.app_name) +
      "</p>" +
      '<p><strong>Answer model:</strong> ' +
      escapeHtml(config.gemini_model) +
      "</p>" +
      '<p><strong>Embedding model (local):</strong> ' +
      escapeHtml(config.embedding_model) +
      "</p>" +
      '<p><strong>Chunk size / overlap:</strong> ' +
      config.chunk_size +
      " / " +
      config.chunk_overlap +
      "</p>" +
      '<p><strong>Top-K retrieval:</strong> ' +
      config.top_k +
      "</p>" +
      '<p><strong>Gemini concurrency:</strong> ' +
      config.gemini_max_concurrency +
      "</p>" +
      '<p><strong>Response cache:</strong> ' +
      (config.gemini_cache_enabled ? "enabled" : "disabled") +
      "</p>" +
      '<p><strong>Max upload size:</strong> ' +
      config.max_upload_mb +
      " MB</p>";
  } catch (err) {
    toast(err.message, "error");
  }
}

/* ===================================================================== *
 * Theme — Light / Dark / System
 * ---------------------------------------------------------------------
 * The preference lives in three places and they are kept in step:
 *   1. <html> gets a "theme-dark" class (all the dark CSS keys off it) and a
 *      "data-theme" attribute, so the whole app — auth screens, dashboard,
 *      admin, dialogs and tables — switches together.
 *   2. localStorage keeps a copy so the very first paint (the inline script
 *      in index.html) can avoid a flash of the wrong theme.
 *   3. The account stores it in the database, so it follows the user to any
 *      device they sign in from. That copy wins once the profile loads.
 * ===================================================================== */
const THEME_KEY = "sm-theme";
const THEME_MODES = ["light", "dark", "system"];

/* Live media query used by "system" mode. */
const darkMedia = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;

/* Should dark currently be shown for this preference? */
function prefersDark(pref) {
  if (pref === "dark") return true;
  if (pref === "light") return false;
  return !!(darkMedia && darkMedia.matches); // "system"
}

/* Paint a preference onto <html>. No storage or network side-effects. */
function paintTheme(pref) {
  const mode = THEME_MODES.indexOf(pref) === -1 ? "light" : pref;
  state.theme = mode;
  document.documentElement.setAttribute("data-theme", mode);
  document.documentElement.classList.toggle("theme-dark", prefersDark(mode));
  syncThemeChoices();
}

/* Change the theme, remember it locally and (when signed in) save it to the
 * account so it is restored on the next sign-in, on any device. */
function setTheme(pref, { persist = true } = {}) {
  paintTheme(pref);
  try {
    localStorage.setItem(THEME_KEY, state.theme);
  } catch (err) {
    /* private mode — ignore */
  }
  if (persist) syncThemeAccount(state.theme);
}

/* Best-effort save of the preference with the signed-in account. The local
 * copy is already applied, so a failure here is harmless. */
async function syncThemeAccount(pref) {
  if (!currentUser) return;
  try {
    await api("/api/profile/me/theme", { method: "PATCH", body: { theme: pref } });
  } catch (err) {
    /* Offline or an expired session — the local preference still stands. */
  }
}

/* The top-bar button flips between light and dark. */
function toggleTheme() {
  setTheme(prefersDark(state.theme) ? "light" : "dark");
}

/* Apply the device preference immediately, then keep "system" mode live. */
function restoreTheme() {
  let saved = null;
  try {
    saved = localStorage.getItem(THEME_KEY);
  } catch (err) {
    /* private mode — ignore */
  }
  paintTheme(THEME_MODES.indexOf(saved) === -1 ? "light" : saved);

  if (darkMedia) {
    const onChange = () => {
      if (state.theme === "system") paintTheme("system");
    };
    if (darkMedia.addEventListener) darkMedia.addEventListener("change", onChange);
    else if (darkMedia.addListener) darkMedia.addListener(onChange); // older Safari
  }
}

/* ===================================================================== *
 * Profile & account settings (every signed-in user, not just admins)
 * ---------------------------------------------------------------------
 * Every request talks to /api/profile/* and acts on the caller's own
 * account, so there is no id in any URL to tamper with. Responses never
 * contain a password hash or a session token.
 * ===================================================================== */
function jsonApi(path, method, body) {
  return api(path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

/* Show a profile picture, or fall back to the user's initials. */
function applyAvatarNode(node, profile) {
  if (!node) return;
  if (profile && profile.avatar_url) {
    node.classList.add("has-image");
    node.innerHTML = '<img src="' + escapeHtml(profile.avatar_url) + '" alt="" />';
  } else {
    node.classList.remove("has-image");
    node.textContent = initials(profile && profile.full_name) || "SM";
  }
}

/* Render a small "fact" grid (label + value) reusing the admin card style. */
function renderFacts(container, rows) {
  if (!container) return;
  container.innerHTML = rows
    .map(
      ([label, value]) =>
        '<div class="profile-fact"><span class="muted">' +
        escapeHtml(label) +
        "</span><span>" +
        escapeHtml(value) +
        "</span></div>"
    )
    .join("");
}

/* Highlight the active option in the appearance chooser. */
function syncThemeChoices() {
  const wrap = el("theme-choices");
  if (!wrap) return;
  wrap.querySelectorAll("[data-theme-choice]").forEach((btn) => {
    const active = btn.dataset.themeChoice === state.theme;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-pressed", active ? "true" : "false");
  });
}

function showFormError(box, message) {
  if (box) {
    box.textContent = message;
    box.hidden = false;
  } else {
    toast(message, "error");
  }
}

/* Load the account profile into the top-bar chip/menu and apply the theme the
 * user saved, so the preference follows them onto any device. */
async function refreshProfileIntoUi() {
  let profile = null;
  try {
    profile = await api("/api/profile/me");
  } catch (err) {
    return null;
  }
  state.profile = profile;
  if (profile.theme_preference) {
    try {
      localStorage.setItem(THEME_KEY, profile.theme_preference);
    } catch (err) {
      /* private mode — ignore */
    }
    paintTheme(profile.theme_preference);
  }
  applyAvatarNode(el("user-avatar"), profile);
  applyAvatarNode(el("user-menu-avatar"), profile);
  const menuName = el("user-menu-name");
  if (menuName) menuName.textContent = profile.full_name || "Student";
  const menuEmail = el("user-menu-email");
  if (menuEmail) menuEmail.textContent = profile.email || "";
  return profile;
}

async function loadProfileView() {
  let profile = state.profile;
  if (!profile) {
    try {
      profile = await api("/api/profile/me");
      state.profile = profile;
    } catch (err) {
      toast(err.message, "error");
      return;
    }
  }
  renderProfile(profile);
}

function renderProfile(profile) {
  applyAvatarNode(el("profile-avatar"), profile);
  const nameEl = el("profile-name");
  if (nameEl) nameEl.textContent = profile.full_name || "—";
  const emailEl = el("profile-email");
  if (emailEl) emailEl.textContent = profile.email || "";

  const isAdmin = profile.role === "admin";
  const roleEl = el("profile-role");
  if (roleEl) {
    roleEl.textContent = isAdmin ? "Administrator" : "Student";
    roleEl.classList.toggle("admin", isAdmin);
  }
  const statusEl = el("profile-status");
  if (statusEl) {
    statusEl.innerHTML = profile.is_active
      ? '<span class="badge indexed">Active</span>'
      : '<span class="badge failed">Disabled</span>';
  }

  const nameInput = el("profile-fullname");
  if (nameInput) nameInput.value = profile.full_name || "";
  const emailInput = el("profile-email-readonly");
  if (emailInput) emailInput.value = profile.email || "";

  renderFacts(el("profile-facts"), [
    ["Role", isAdmin ? "Administrator" : "Student"],
    ["Account status", profile.is_active ? "Active" : "Disabled"],
    ["Member since", formatDate(profile.created_at) || "—"],
    ["Last sign-in", formatDate(profile.last_login_at) || "First session"],
    ["Profile updated", formatDate(profile.updated_at) || "—"],
  ]);
}

async function loadAccountView() {
  let profile = state.profile;
  if (!profile) {
    try {
      profile = await api("/api/profile/me");
      state.profile = profile;
    } catch (err) {
      toast(err.message, "error");
      return;
    }
  }
  const isAdmin = profile.role === "admin";
  renderFacts(el("account-facts"), [
    ["Name", profile.full_name || "—"],
    ["Email", profile.email || "—"],
    ["Role", isAdmin ? "Administrator" : "Student"],
    ["Status", profile.is_active ? "Active" : "Disabled"],
    ["Member since", formatDate(profile.created_at) || "—"],
    ["Last sign-in", formatDate(profile.last_login_at) || "First session"],
  ]);
  syncThemeChoices();
}

async function saveProfileName(event) {
  event.preventDefault();
  const input = el("profile-fullname");
  const value = (input.value || "").trim();
  if (value.length < 2) {
    toast("Please enter your full name.", "error");
    input.focus();
    return;
  }
  const button = el("profile-save-btn");
  const label = button.textContent;
  button.disabled = true;
  button.innerHTML = '<span class="spinner"></span> Saving…';
  try {
    const profile = await jsonApi("/api/profile/me", "PATCH", { full_name: value });
    state.profile = profile;
    currentUser = Object.assign({}, currentUser, { full_name: profile.full_name });
    applyAvatarNode(el("user-avatar"), profile);
    applyAvatarNode(el("user-menu-avatar"), profile);
    const nameNode = el("user-name");
    if (nameNode) nameNode.textContent = String(profile.full_name).split(/\s+/)[0] || "Student";
    const menuName = el("user-menu-name");
    if (menuName) menuName.textContent = profile.full_name || "Student";
    renderProfile(profile);
    toast("Profile updated.", "success");
  } catch (err) {
    toast(err.message, "error");
  } finally {
    button.disabled = false;
    button.textContent = label;
  }
}

async function uploadAvatar(event) {
  const input = event.target;
  const file = input.files && input.files[0];
  if (!file) return;
  const form = new FormData();
  form.append("file", file);
  const button = el("avatar-upload-btn");
  const label = button ? button.textContent : "";
  if (button) {
    button.disabled = true;
    button.innerHTML = '<span class="spinner"></span> Uploading…';
  }
  try {
    const profile = await api("/api/profile/me/avatar", { method: "POST", body: form });
    state.profile = profile;
    applyAvatarNode(el("user-avatar"), profile);
    applyAvatarNode(el("user-menu-avatar"), profile);
    renderProfile(profile);
    toast("Profile picture updated.", "success");
  } catch (err) {
    toast(err.message, "error");
  } finally {
    if (button) {
      button.disabled = false;
      button.textContent = label;
    }
    input.value = "";
  }
}

async function removeAvatar() {
  if (!state.profile || !state.profile.avatar_url) {
    toast("There is no profile picture to remove.", "info");
    return;
  }
  try {
    const profile = await api("/api/profile/me/avatar", { method: "DELETE" });
    state.profile = profile;
    applyAvatarNode(el("user-avatar"), profile);
    applyAvatarNode(el("user-menu-avatar"), profile);
    renderProfile(profile);
    toast("Profile picture removed.", "success");
  } catch (err) {
    toast(err.message, "error");
  }
}

async function changePassword(event) {
  event.preventDefault();
  const current = el("password-current").value;
  const next = el("password-new").value;
  const confirm = el("password-confirm").value;
  const errorBox = el("password-error");
  if (errorBox) {
    errorBox.hidden = true;
    errorBox.textContent = "";
  }
  if (!current) return showFormError(errorBox, "Please enter your current password.");
  if (next.length < 8) return showFormError(errorBox, "Your new password must be at least 8 characters.");
  if (next !== confirm) return showFormError(errorBox, "The two passwords do not match.");

  const button = el("password-save-btn");
  const label = button.textContent;
  button.disabled = true;
  button.innerHTML = '<span class="spinner"></span> Updating…';
  try {
    await jsonApi("/api/profile/me/password", "POST", {
      current_password: current,
      new_password: next,
      confirm_password: confirm,
    });
    el("password-form").reset();
    toast("Password updated.", "success");
  } catch (err) {
    showFormError(errorBox, err.message);
  } finally {
    button.disabled = false;
    button.textContent = label;
  }
}

/* "Theme Settings" in the profile menu opens the appearance chooser. */
function openThemeSettings() {
  switchView("account");
  const card = el("account-appearance-card");
  if (card && card.scrollIntoView) card.scrollIntoView({ behavior: "smooth", block: "start" });
}

/* The top-bar avatar opens a small menu. */
function wireUserMenu() {
  const chip = el("user-chip");
  const menu = el("user-menu");
  if (!chip || !menu) return;
  const close = () => {
    menu.hidden = true;
    chip.setAttribute("aria-expanded", "false");
  };
  chip.addEventListener("click", (event) => {
    event.stopPropagation();
    const open = menu.hidden;
    menu.hidden = !open;
    chip.setAttribute("aria-expanded", open ? "true" : "false");
  });
  document.addEventListener("click", (event) => {
    if (!menu.hidden && !event.target.closest("#user-menu-wrap")) close();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") close();
  });
  menu.addEventListener("click", (event) => {
    const viewBtn = event.target.closest("[data-view]");
    if (viewBtn) {
      close();
      switchView(viewBtn.dataset.view);
      return;
    }
    if (event.target.closest("[data-menu-theme]")) {
      close();
      openThemeSettings();
      return;
    }
    if (event.target.closest("[data-menu-logout]")) {
      close();
      signOut();
    }
  });
}

/* ===================================================================== *
 * Admin dashboard (administrators only)
 * ---------------------------------------------------------------------
 * The backend rejects every request here for non-admins with 403, so this
 * code is purely presentation. The nav entry is hidden for ordinary users
 * but never relied on for security.
 * ===================================================================== */
const ADMIN_EVENTS = {
  login_success: ["Signed in", "ok"],
  login_failed: ["Failed sign-in", "danger"],
  logout: ["Signed out", "muted"],
  document_upload: ["Uploaded a document", "info"],
  document_delete: ["Deleted a document", "warn"],
  question_asked: ["Asked the AI assistant", "info"],
  admin_action: ["Admin action", "accent"],
};

function eventMeta(type) {
  return ADMIN_EVENTS[type] || [String(type || "Event").replace(/_/g, " "), "muted"];
}

/* Short "3h ago" style label for recent timestamps. */
function timeAgo(iso) {
  if (!iso) return "";
  const date = new Date(iso);
  if (isNaN(date)) return "";
  const minutes = Math.round((Date.now() - date.getTime()) / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return minutes + "m ago";
  const hours = Math.round(minutes / 60);
  if (hours < 24) return hours + "h ago";
  const days = Math.round(hours / 24);
  if (days < 30) return days + "d ago";
  return date.toLocaleDateString();
}

function loadAdminView() {
  loadAdminOverview();
  loadAdminUsers();
}

/* ---------- Analytics cards + recent lists ---------- */
async function loadAdminOverview() {
  try {
    const data = await api("/api/admin/overview");
    el("adm-total-users").textContent = data.total_users;
    el("adm-users-hint").textContent = data.disabled_users
      ? data.active_users + " active · " + data.disabled_users + " disabled"
      : "Registered accounts";
    el("adm-active-sessions").textContent = data.active_sessions;
    el("adm-new-users").textContent = data.new_registrations_7d;
    el("adm-documents").textContent = data.total_documents;
    el("adm-questions").textContent = data.total_questions;
    el("adm-disabled").textContent = data.disabled_users;
    el("adm-admins").textContent = data.total_admins;
    el("adm-active-users").textContent = data.active_users;

    renderActivityFeed(el("admin-activity"), data.recent_activity, "No activity recorded yet.");
    renderRecentUsers(data.recent_users);
  } catch (err) {
    toast(err.message, "error");
  }
}

function renderActivityFeed(container, events, emptyText) {
  if (!container) return;
  if (!events || !events.length) {
    container.innerHTML = '<div class="empty">' + escapeHtml(emptyText || "No activity.") + "</div>";
    return;
  }
  container.innerHTML = '<div class="activity-feed">' + events.map(activityItem).join("") + "</div>";
}

/* One row in an activity feed. Never shows document contents or secrets. */
function activityItem(event) {
  const meta = eventMeta(event.event_type);
  const who = event.email ? escapeHtml(event.email) : "Unknown user";
  const when = escapeHtml(formatDate(event.created_at) || "");
  const detail = event.detail
    ? ' <span class="activity-detail">' + escapeHtml(event.detail) + "</span>"
    : "";
  return (
    '<div class="activity-item">' +
    '<span class="activity-dot ' + meta[1] + '"></span>' +
    '<div class="activity-main">' +
    '<div class="activity-line"><strong>' + escapeHtml(meta[0]) + "</strong>" + detail + "</div>" +
    '<div class="activity-meta">' + who + " · " + when + "</div>" +
    "</div>" +
    '<span class="activity-time" title="' + when + '">' + escapeHtml(timeAgo(event.created_at)) + "</span>" +
    "</div>"
  );
}

function renderRecentUsers(users) {
  const container = el("admin-recent-users");
  if (!container) return;
  if (!users || !users.length) {
    container.innerHTML = '<div class="empty">No accounts yet.</div>';
    return;
  }
  container.innerHTML =
    '<div class="admin-mini-list">' +
    users
      .map((user) =>
        [
          '<button type="button" class="admin-mini" data-user-id="' + escapeHtml(user.id) + '">',
          '<span class="avatar-mini">' + escapeHtml(initials(user.full_name)) + "</span>",
          '<span class="admin-mini-body"><strong>' + escapeHtml(user.full_name) + "</strong>",
          "<small>" + escapeHtml(user.email) + "</small></span>",
          '<span class="muted">' + escapeHtml(timeAgo(user.created_at)) + "</span>",
          "</button>",
        ].join("")
      )
      .join("") +
    "</div>";
}

/* ---------- Searchable, paginated user table ---------- */
async function loadAdminUsers() {
  const container = el("admin-users");
  container.innerHTML = '<div class="empty"><span class="spinner"></span> Loading accounts…</div>';
  const params = new URLSearchParams({
    q: state.admin.query,
    status: state.admin.status,
    page: String(state.admin.page),
    page_size: String(state.admin.pageSize),
  });
  try {
    const data = await api("/api/admin/users?" + params.toString());
    state.admin.total = data.total;
    state.admin.users = data.items;
    renderAdminUsers();
    renderAdminPager();
  } catch (err) {
    container.innerHTML = '<div class="empty">' + escapeHtml(err.message) + "</div>";
  }
}

function renderAdminUsers() {
  const container = el("admin-users");
  const totalEl = el("admin-users-total");
  if (totalEl) {
    totalEl.textContent = state.admin.total
      ? state.admin.total + " account" + (state.admin.total === 1 ? "" : "s")
      : "";
  }
  if (!state.admin.users.length) {
    container.innerHTML = '<div class="empty">No accounts match your search.</div>';
    return;
  }
  container.innerHTML =
    '<div class="table-wrap"><table><thead><tr>' +
    "<th>User</th><th>Status</th><th>Sessions</th><th>Registered</th><th>Last login</th><th></th>" +
    "</tr></thead><tbody>" +
    state.admin.users.map(adminUserRow).join("") +
    "</tbody></table></div>";
}

function adminUserRow(user) {
  const status = user.is_active
    ? '<span class="badge indexed">active</span>'
    : '<span class="badge failed">disabled</span>';
  const role = user.role === "admin" ? ' <span class="badge type">admin</span>' : "";
  const sessions = user.active_sessions
    ? '<span class="badge processing">' + user.active_sessions + " live</span>"
    : '<span class="muted">—</span>';
  return (
    "<tr>" +
    '<td><button type="button" class="admin-user-cell" data-user-id="' + escapeHtml(user.id) + '">' +
    '<span class="avatar-mini">' + escapeHtml(initials(user.full_name)) + "</span>" +
    '<span class="admin-user-text"><strong>' + escapeHtml(user.full_name) + role + "</strong>" +
    "<small>" + escapeHtml(user.email) + "</small></span>" +
    "</button></td>" +
    "<td>" + status + "</td>" +
    "<td>" + sessions + "</td>" +
    "<td>" + escapeHtml(formatDate(user.created_at) || "—") + "</td>" +
    "<td>" + escapeHtml(formatDate(user.last_login_at) || "Never") + "</td>" +
    '<td><div class="btn-row">' +
    '<button class="btn small" data-admin-action="view" data-user-id="' + escapeHtml(user.id) + '">View</button>' +
    "</div></td>" +
    "</tr>"
  );
}

function renderAdminPager() {
  const pager = el("admin-pager");
  if (!pager) return;
  const pages = Math.max(1, Math.ceil(state.admin.total / state.admin.pageSize));
  if (state.admin.total <= state.admin.pageSize) {
    pager.innerHTML = "";
    return;
  }
  pager.innerHTML =
    '<button class="btn small" data-admin-page="prev"' + (state.admin.page <= 1 ? " disabled" : "") + ">Previous</button>" +
    '<span class="muted">Page ' + state.admin.page + " of " + pages + "</span>" +
    '<button class="btn small" data-admin-page="next"' + (state.admin.page >= pages ? " disabled" : "") + ">Next</button>";
}

function applyAdminFilters() {
  state.admin.query = el("admin-search").value.trim();
  state.admin.status = el("admin-status").value;
  state.admin.page = 1;
  loadAdminUsers();
}

function changeAdminPage(direction) {
  const pages = Math.max(1, Math.ceil(state.admin.total / state.admin.pageSize));
  if (direction === "prev") state.admin.page = Math.max(1, state.admin.page - 1);
  if (direction === "next") state.admin.page = Math.min(pages, state.admin.page + 1);
  loadAdminUsers();
}

/* ---------- User profile drawer ---------- */
async function openUserDetail(userId) {
  state.admin.detailId = userId;
  const drawer = el("admin-drawer");
  const backdrop = el("admin-drawer-backdrop");
  drawer.classList.add("open");
  drawer.setAttribute("aria-hidden", "false");
  backdrop.classList.add("show");
  el("admin-detail-body").innerHTML = '<div class="empty"><span class="spinner"></span> Loading profile…</div>';
  try {
    const user = await api("/api/admin/users/" + encodeURIComponent(userId));
    renderUserDetail(user);
  } catch (err) {
    el("admin-detail-body").innerHTML = '<div class="empty">' + escapeHtml(err.message) + "</div>";
  }
}

function renderUserDetail(user) {
  el("admin-detail-avatar").textContent = initials(user.full_name);
  el("admin-detail-name").textContent = user.full_name;
  el("admin-detail-email").textContent = user.email;

  const isSelf = currentUser && currentUser.id === user.id;
  const toggle = user.is_active
    ? '<button class="btn small danger" data-admin-action="disable" data-user-id="' + escapeHtml(user.id) + '"' +
      (isSelf ? " disabled title=\"You cannot disable your own account\"" : "") +
      ">Disable account</button>"
    : '<button class="btn small primary" data-admin-action="reactivate" data-user-id="' + escapeHtml(user.id) + '">Reactivate account</button>';
  const revoke =
    '<button class="btn small" data-admin-action="revoke" data-user-id="' + escapeHtml(user.id) + '"' +
    (user.active_sessions ? "" : " disabled") +
    ">Revoke sessions</button>";

  const facts =
    '<div class="admin-facts">' +
    adminFact("Status", user.is_active ? '<span class="badge indexed">active</span>' : '<span class="badge failed">disabled</span>') +
    adminFact("Role", user.role === "admin" ? '<span class="badge type">administrator</span>' : "Standard user") +
    adminFact("Registered", escapeHtml(formatDate(user.created_at) || "—")) +
    adminFact("Last login", escapeHtml(formatDate(user.last_login_at) || "Never")) +
    adminFact("Active sessions", user.active_sessions ? '<span class="badge processing">' + user.active_sessions + " live</span>" : "None") +
    "</div>";

  const history =
    '<div class="admin-section"><h4>Activity history</h4>' +
    (user.recent_activity && user.recent_activity.length
      ? '<div class="activity-feed">' + user.recent_activity.map(activityItem).join("") + "</div>"
      : '<div class="empty">No recorded activity for this account.</div>') +
    "</div>";

  el("admin-detail-body").innerHTML =
    '<div class="admin-drawer-actions">' + toggle + revoke + "</div>" + facts + history;
}

function adminFact(label, value) {
  return '<div class="admin-fact"><span class="muted">' + escapeHtml(label) + "</span><span>" + value + "</span></div>";
}

function closeUserDetail() {
  state.admin.detailId = null;
  const drawer = el("admin-drawer");
  const backdrop = el("admin-drawer-backdrop");
  if (drawer) {
    drawer.classList.remove("open");
    drawer.setAttribute("aria-hidden", "true");
  }
  if (backdrop) backdrop.classList.remove("show");
}

/* ---------- Administrative actions ---------- */
const ADMIN_ACTIONS = {
  disable: { path: "disable", confirm: "Disable this account? The user is signed out and blocked from signing in." },
  reactivate: { path: "reactivate" },
  revoke: { path: "revoke-sessions", confirm: "Sign this account out of every device?" },
};

async function runAdminAction(action, userId) {
  const config = ADMIN_ACTIONS[action];
  if (!config) return;
  if (config.confirm && !confirm(config.confirm)) return;
  try {
    const result = await api(
      "/api/admin/users/" + encodeURIComponent(userId) + "/" + config.path,
      { method: "POST" }
    );
    toast(result.message || "Done", "success");
    await loadAdminOverview();
    await loadAdminUsers();
    // Keep the open profile in sync with the change we just made.
    if (state.admin.detailId === userId) {
      const detail = await api("/api/admin/users/" + encodeURIComponent(userId));
      renderUserDetail(detail);
    }
  } catch (err) {
    toast(err.message, "error");
  }
}

/* ===================================================================== *
 * Refresh button — reload data for whichever view is open.
 * ===================================================================== */
function refreshCurrentView() {
  switchView(state.view);
  toast("Refreshed", "success");
}

/* ===================================================================== *
 * Event wiring + start-up
 * ===================================================================== */
function wireEvents() {
  // Sidebar navigation.
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });

  // "Go to page" buttons on the dashboard.
  document.querySelectorAll("[data-goto]").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.goto));
  });

  el("menu-btn").addEventListener("click", () => {
    el("sidebar").classList.toggle("open");
    const backdrop = el("sidebar-backdrop");
    if (backdrop) backdrop.classList.toggle("show", el("sidebar").classList.contains("open"));
  });

  // Clicking the dimmed backdrop closes the mobile sidebar.
  const backdrop = el("sidebar-backdrop");
  if (backdrop) {
    backdrop.addEventListener("click", () => {
      el("sidebar").classList.remove("open");
      backdrop.classList.remove("show");
    });
  }

  // Collapsible sidebar (state persisted between visits).
  const collapseBtn = el("collapse-btn");
  if (collapseBtn) {
    collapseBtn.addEventListener("click", () => {
      const collapsed = document.body.classList.toggle("sidebar-collapsed");
      try {
        localStorage.setItem("sm-sidebar-collapsed", collapsed ? "1" : "0");
      } catch (err) {
        /* private mode — ignore */
      }
    });
  }

  el("refresh-btn").addEventListener("click", refreshCurrentView);

  // --- Documents page ---
  const dropzone = el("dropzone");
  const fileInput = el("file-input");
  dropzone.addEventListener("click", () => fileInput.click());
  fileInput.addEventListener("change", () => {
    uploadFiles(fileInput.files);
    fileInput.value = "";
  });
  ["dragenter", "dragover"].forEach((event) =>
    dropzone.addEventListener(event, (e) => {
      e.preventDefault();
      dropzone.classList.add("dragover");
    })
  );
  ["dragleave", "drop"].forEach((event) =>
    dropzone.addEventListener(event, (e) => {
      e.preventDefault();
      dropzone.classList.remove("dragover");
    })
  );
  dropzone.addEventListener("drop", (e) => uploadFiles(e.dataTransfer.files));
  el("reload-docs-btn").addEventListener("click", loadDocuments);
  el("documents-table").addEventListener("click", (e) => {
    const button = e.target.closest("button[data-action]");
    if (!button) return;
    if (button.dataset.action === "delete") deleteDocument(button.dataset.id);
    if (button.dataset.action === "reprocess") reprocessDocument(button.dataset.id);
  });

  // --- Chat page ---
  el("new-chat-btn").addEventListener("click", startNewChat);
  el("send-btn").addEventListener("click", sendMessage);
  el("chat-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendMessage();
    }
  });
  el("chat-doc-select").addEventListener("change", updateChatScopeLabel);
  el("session-list").addEventListener("click", (e) => {
    const item = e.target.closest(".session-item");
    if (item) openSession(item.dataset.id);
  });
  // Right-click a session to delete it (simple, discoverable enough).
  el("session-list").addEventListener("contextmenu", (e) => {
    const item = e.target.closest(".session-item");
    if (item) {
      e.preventDefault();
      deleteChatSession(item.dataset.id);
    }
  });

  // --- Agent page ---
  el("agent-send-btn").addEventListener("click", sendAgentMessage);
  el("agent-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendAgentMessage();
    }
  });
  el("agent-doc-select").addEventListener("change", updateAgentScopeLabel);
  el("new-agent-btn").addEventListener("click", startNewAgentRun);
  const suggestions = el("agent-suggestions");
  if (suggestions) {
    suggestions.addEventListener("click", (e) => {
      const button = e.target.closest(".suggestion");
      if (!button) return;
      el("agent-input").value = button.dataset.suggest || "";
      sendAgentMessage();
    });
  }

  // --- Notes page ---
  const notesDropdown = el("notes-doc-dropdown");
  const notesToggle = el("notes-doc-toggle");
  const notesPanel = el("notes-doc-panel");
  if (notesDropdown && notesToggle && notesPanel) {
    notesToggle.addEventListener("click", (e) => {
      e.stopPropagation();
      const open = notesDropdown.classList.toggle("open");
      notesToggle.setAttribute("aria-expanded", open ? "true" : "false");
    });
    notesPanel.addEventListener("change", (e) => {
      const box = e.target.closest('input[type="checkbox"]');
      if (!box) return;
      if (box.checked) state.notesSelection.add(box.value);
      else state.notesSelection.delete(box.value);
      updateNotesDocLabel();
    });
    notesPanel.addEventListener("click", (e) => {
      const action = e.target.closest("[data-doc-action]");
      if (!action) return;
      if (action.dataset.docAction === "all") {
        state.documents
          .filter((doc) => doc.status === "indexed")
          .forEach((doc) => state.notesSelection.add(doc.id));
      } else {
        state.notesSelection.clear();
      }
      renderNotesDocDropdown();
    });
    // Close the dropdown when clicking anywhere outside it.
    document.addEventListener("click", (e) => {
      if (!notesDropdown.contains(e.target)) {
        notesDropdown.classList.remove("open");
        notesToggle.setAttribute("aria-expanded", "false");
      }
    });
  }
  el("summary-short-btn").addEventListener("click", () => generateSummary("short"));
  el("summary-detailed-btn").addEventListener("click", () => generateSummary("detailed"));
  el("notes-btn").addEventListener("click", generateNotes);
  el("explain-btn").addEventListener("click", explainTopicFromNotes);

  // --- Quiz page ---
  el("quiz-doc-chips").addEventListener("click", (e) => toggleChip(e, state.quizSelection));
  el("generate-quiz-btn").addEventListener("click", generateQuiz);

  // --- Exam page ---
  el("timer-start-btn").addEventListener("click", startTimer);
  el("timer-pause-btn").addEventListener("click", stopTimer);
  el("timer-reset-btn").addEventListener("click", resetTimer);
  el("exam-quiz-btn").addEventListener("click", examPractice);
  el("exam-explain-btn").addEventListener("click", explainTopicExam);

  // --- Admin dashboard + theme ---
  const themeBtn = el("theme-btn");
  if (themeBtn) themeBtn.addEventListener("click", toggleTheme);

  // --- Profile menu + profile / account settings pages ---
  wireUserMenu();
  const profileForm = el("profile-form");
  if (profileForm) profileForm.addEventListener("submit", saveProfileName);
  const profileReset = el("profile-reset-btn");
  if (profileReset) {
    profileReset.addEventListener("click", () => {
      if (state.profile) el("profile-fullname").value = state.profile.full_name || "";
    });
  }
  const avatarUploadBtn = el("avatar-upload-btn");
  const avatarInput = el("avatar-input");
  if (avatarUploadBtn && avatarInput) {
    avatarUploadBtn.addEventListener("click", () => avatarInput.click());
    avatarInput.addEventListener("change", uploadAvatar);
  }
  const avatarRemoveBtn = el("avatar-remove-btn");
  if (avatarRemoveBtn) avatarRemoveBtn.addEventListener("click", removeAvatar);

  const themeChoices = el("theme-choices");
  if (themeChoices) {
    themeChoices.addEventListener("click", (event) => {
      const choice = event.target.closest("[data-theme-choice]");
      if (choice) setTheme(choice.dataset.themeChoice);
    });
  }

  const passwordForm = el("password-form");
  if (passwordForm) passwordForm.addEventListener("submit", changePassword);
  const accountSignout = el("account-signout-btn");
  if (accountSignout) accountSignout.addEventListener("click", signOut);

  const adminReload = el("admin-reload-btn");
  if (adminReload) {
    adminReload.addEventListener("click", () => {
      loadAdminView();
      toast("Refreshed", "success");
    });
  }

  const adminSearchBtn = el("admin-search-btn");
  if (adminSearchBtn) adminSearchBtn.addEventListener("click", applyAdminFilters);
  const adminStatus = el("admin-status");
  if (adminStatus) adminStatus.addEventListener("change", applyAdminFilters);
  const adminSearch = el("admin-search");
  if (adminSearch) {
    adminSearch.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        applyAdminFilters();
      }
    });
  }

  // One handler covers the account rows, the "View" button and the drawer actions.
  const handleAdminClick = (event) => {
    const cell = event.target.closest(".admin-user-cell");
    if (cell) return openUserDetail(cell.dataset.userId);
    const actionBtn = event.target.closest("[data-admin-action]");
    if (actionBtn) {
      if (actionBtn.dataset.adminAction === "view") openUserDetail(actionBtn.dataset.userId);
      else runAdminAction(actionBtn.dataset.adminAction, actionBtn.dataset.userId);
    }
  };
  const adminUsers = el("admin-users");
  if (adminUsers) adminUsers.addEventListener("click", handleAdminClick);
  const drawerBody = el("admin-detail-body");
  if (drawerBody) drawerBody.addEventListener("click", handleAdminClick);

  const recentUsers = el("admin-recent-users");
  if (recentUsers) {
    recentUsers.addEventListener("click", (event) => {
      const item = event.target.closest("[data-user-id]");
      if (item) openUserDetail(item.dataset.userId);
    });
  }

  const pager = el("admin-pager");
  if (pager) {
    pager.addEventListener("click", (event) => {
      const button = event.target.closest("[data-admin-page]");
      if (button && !button.disabled) changeAdminPage(button.dataset.adminPage);
    });
  }

  const drawerClose = el("admin-drawer-close");
  if (drawerClose) drawerClose.addEventListener("click", closeUserDetail);
  const drawerBackdrop = el("admin-drawer-backdrop");
  if (drawerBackdrop) drawerBackdrop.addEventListener("click", closeUserDetail);
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && state.admin.detailId) closeUserDetail();
  });
}

/* ===================================================================== *
 * Authentication (sign in / sign up / session handling)
 * ===================================================================== */
const EMAIL_RE = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

function setAuthError(id, message) {
  const node = el(id);
  if (!node) return;
  node.textContent = message || "";
  node.hidden = !message;
}

function markInvalid(id, invalid) {
  const node = el(id);
  if (node) node.classList.toggle("invalid", !!invalid);
}

/* Swap between the sign-in and sign-up forms. */
function showAuthForm(which) {
  const signin = el("signin-form");
  const signup = el("signup-form");
  if (!signin || !signup) return;
  const wantSignup = which === "signup";
  signin.hidden = wantSignup;
  signup.hidden = !wantSignup;
  setAuthError("signin-error", "");
  setAuthError("signup-error", "");
  const focusField = wantSignup ? el("signup-name") : el("signin-email");
  if (focusField) focusField.focus();
}

let currentUser = null;

function showAuthScreen() {
  currentUser = null;
  const signin = el("signin-form");
  const signup = el("signup-form");
  if (signin) signin.reset();
  if (signup) signup.reset();
  closeUserDetail();
  const adminNav = el("admin-nav");
  if (adminNav) adminNav.classList.add("hidden");
  document.body.classList.remove("auth-loading");
  document.body.classList.add("auth-open");
  showAuthForm("signin");
}

function initials(name) {
  const parts = String(name || "").trim().split(/\s+/).filter(Boolean);
  if (!parts.length) return "SM";
  const first = parts[0].charAt(0);
  const last = parts.length > 1 ? parts[parts.length - 1].charAt(0) : "";
  return (first + last).toUpperCase() || "SM";
}

function showApp(user) {
  currentUser = user || {};
  applyAvatarNode(el("user-avatar"), currentUser);
  applyAvatarNode(el("user-menu-avatar"), currentUser);
  const name = el("user-name");
  if (name) {
    name.textContent = String(currentUser.full_name || "Student").trim().split(/\s+/)[0] || "Student";
  }
  const menuName = el("user-menu-name");
  if (menuName) menuName.textContent = currentUser.full_name || "Student";
  const menuEmail = el("user-menu-email");
  if (menuEmail) menuEmail.textContent = currentUser.email || "";
  const chip = el("user-chip");
  if (chip) chip.title = currentUser.email || "";
  // The Admin entry is shown only to administrators. This is a convenience —
  // the server still authorises every admin request.
  const adminNav = el("admin-nav");
  if (adminNav) adminNav.classList.toggle("hidden", currentUser.role !== "admin");
  document.body.classList.remove("auth-loading");
  document.body.classList.remove("auth-open");
}

function resetAppState() {
  if (state.pollTimer) {
    clearInterval(state.pollTimer);
    state.pollTimer = null;
  }
  state.documents = [];
  state.notesSelection = new Set();
  state.quizSelection = new Set();
  state.chatSessionId = null;
  state.agentSessionId = null;
  state.quiz = null;
  state.profile = null;
  state.admin = { page: 1, pageSize: 20, total: 0, query: "", status: "all", users: [], detailId: null };
}

/* Called from api() whenever the backend answers 401. */
function handleUnauthorized() {
  if (document.body.classList.contains("auth-open")) return;
  resetAppState();
  showAuthScreen();
  toast("Your session expired. Please sign in again.", "error");
}

async function handleSignIn(event) {
  event.preventDefault();
  const email = el("signin-email").value.trim();
  const password = el("signin-password").value;
  const remember = el("signin-remember").checked;

  markInvalid("signin-email", false);
  markInvalid("signin-password", false);
  setAuthError("signin-error", "");

  if (!EMAIL_RE.test(email)) {
    markInvalid("signin-email", true);
    setAuthError("signin-error", "Please enter a valid email address.");
    return;
  }
  if (!password) {
    markInvalid("signin-password", true);
    setAuthError("signin-error", "Please enter your password.");
    return;
  }

  const button = el("signin-submit");
  const label = button.textContent;
  button.disabled = true;
  button.innerHTML = '<span class="spinner"></span> Signing in…';
  try {
    const data = await request("/api/auth/login", { method: "POST", body: { email, password, remember } });
    showApp(data.user);
    await startApp();
  } catch (err) {
    setAuthError("signin-error", err.message);
    markInvalid("signin-password", true);
  } finally {
    button.disabled = false;
    button.textContent = label;
  }
}

async function handleSignUp(event) {
  event.preventDefault();
  const fullName = el("signup-name").value.trim();
  const email = el("signup-email").value.trim();
  const password = el("signup-password").value;
  const confirm = el("signup-confirm").value;

  ["signup-name", "signup-email", "signup-password", "signup-confirm"].forEach((id) =>
    markInvalid(id, false)
  );
  setAuthError("signup-error", "");

  if (fullName.length < 2) {
    markInvalid("signup-name", true);
    setAuthError("signup-error", "Please enter your full name.");
    return;
  }
  if (!EMAIL_RE.test(email)) {
    markInvalid("signup-email", true);
    setAuthError("signup-error", "Please enter a valid email address.");
    return;
  }
  if (password.length < 8) {
    markInvalid("signup-password", true);
    setAuthError("signup-error", "Your password must be at least 8 characters.");
    return;
  }
  if (password !== confirm) {
    markInvalid("signup-confirm", true);
    setAuthError("signup-error", "The two passwords do not match.");
    return;
  }

  const button = el("signup-submit");
  const label = button.textContent;
  button.disabled = true;
  button.innerHTML = '<span class="spinner"></span> Creating account…';
  try {
    const data = await request("/api/auth/register", {
      method: "POST",
      body: { full_name: fullName, email, password },
    });
    showApp(data.user);
    await startApp();
  } catch (err) {
    setAuthError("signup-error", err.message);
  } finally {
    button.disabled = false;
    button.textContent = label;
  }
}

async function signOut() {
  try {
    await request("/api/auth/logout", { method: "POST" });
  } catch (err) {
    /* Sign out locally even if the request fails. */
  }
  resetAppState();
  showAuthScreen();
  toast("You have been signed out.", "success");
}

function wireAuthEvents() {
  const signin = el("signin-form");
  const signup = el("signup-form");
  if (signin) signin.addEventListener("submit", handleSignIn);
  if (signup) signup.addEventListener("submit", handleSignUp);

  // Show / hide password buttons.
  document.querySelectorAll(".pw-toggle").forEach((button) => {
    button.addEventListener("click", () => {
      const input = el(button.dataset.target);
      if (!input) return;
      const reveal = input.type === "password";
      input.type = reveal ? "text" : "password";
      button.classList.toggle("active", reveal);
      button.setAttribute("aria-label", reveal ? "Hide password" : "Show password");
    });
  });

  const goSignup = el("go-signup");
  if (goSignup) goSignup.addEventListener("click", () => showAuthForm("signup"));
  const goSignin = el("go-signin");
  if (goSignin) goSignin.addEventListener("click", () => showAuthForm("signin"));

  const logout = el("logout-btn");
  if (logout) logout.addEventListener("click", signOut);
}

/* ===================================================================== *
 * Start-up
 * ===================================================================== */
let wired = false;

/* Load everything the dashboard needs once the visitor is signed in. */
async function startApp() {
  startNewChat();
  loadAgentTools();
  // Load the account profile (avatar + saved theme) right after sign-in.
  refreshProfileIntoUi();
  await loadHealth();
  try {
    state.documents = await api("/api/documents");
    updateDocumentSelectors();
  } catch (err) {
    console.error(err);
  }
  loadStats();
}

async function boot() {
  // Restore the sidebar's collapsed state from the previous visit.
  try {
    if (localStorage.getItem("sm-sidebar-collapsed") === "1") {
      document.body.classList.add("sidebar-collapsed");
    }
  } catch (err) {
    /* private mode — ignore */
  }

  // Apply the saved theme (light by default, dark if the user chose it).
  restoreTheme();

  if (!wired) {
    wireAuthEvents();
    wireEvents();
    updateTimerDisplay();
    wired = true;
  }

  // The session cookie is sent automatically, so this tells us who is signed in.
  let user = null;
  try {
    user = await request("/api/auth/me");
  } catch (err) {
    user = null;
  }

  if (user) {
    showApp(user);
    await startApp();
  } else {
    showAuthScreen();
  }
}

document.addEventListener("DOMContentLoaded", boot);
