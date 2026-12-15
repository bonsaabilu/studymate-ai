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
    let detail = (data && (data.detail || data.message)) || "Request failed (" + response.status + ")";
    if (typeof detail !== "string") detail = JSON.stringify(detail);
    throw new Error(detail);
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
};

const VIEW_META = {
  dashboard: ["Dashboard", "Your study overview"],
  chat: ["AI Chat", "Ask questions grounded in your documents"],
  agent: ["AI Agent", "An autonomous assistant that plans and uses tools"],
  documents: ["My Documents", "Upload, index and manage your library"],
  notes: ["Study Notes", "Summaries, revision notes and explanations"],
  quiz: ["Quiz Center", "Test yourself with generated questions"],
  exam: ["Exam Preparation", "Focus timer and practice exams"],
  settings: ["Settings", "Engine status and configuration"],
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
  if (view === "settings") loadSettings();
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
}

async function init() {
  // Restore the sidebar's collapsed state from the previous visit.
  try {
    if (localStorage.getItem("sm-sidebar-collapsed") === "1") {
      document.body.classList.add("sidebar-collapsed");
    }
  } catch (err) {
    /* private mode — ignore */
  }

  wireEvents();
  updateTimerDisplay();
  startNewChat();
  loadAgentTools();
  await loadHealth();
  try {
    state.documents = await api("/api/documents");
    updateDocumentSelectors();
  } catch (err) {
    console.error(err);
  }
  loadStats();
}

document.addEventListener("DOMContentLoaded", init);
