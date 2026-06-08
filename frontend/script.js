// script.js — RAG Assistant Frontend
// Handles: file upload, chat, document list, session management, Google Auth

const API = ""; // Empty string for relative paths, since FastAPI now serves this frontend directly
const GOOGLE_CLIENT_ID = "614329159325-c4dkcrm3dibte7eotonjc6tumf90iqub.apps.googleusercontent.com"; // <--- User must configure this in backend .env and here

// ── State ─────────────────────────────────────────────────────────────────────
let activeFile = null;        // File object waiting to be uploaded
let jwtToken = localStorage.getItem("rag_jwt") || null;
let userProfile = JSON.parse(localStorage.getItem("rag_user")) || null;
let searchMode = "documents"; // "documents" | "web"

// Load from localStorage if available
let activeDocument = localStorage.getItem("rag_activeDocument") || null;
let currentSessionId = localStorage.getItem(`rag_session_${activeDocument || "global"}`) || null;
let webSessionId = localStorage.getItem("rag_web_session") || null; // separate session for web search

function saveChatState() {
  const key = activeDocument || "global";
  if (currentSessionId) {
    localStorage.setItem(`rag_session_${key}`, currentSessionId);
  } else {
    localStorage.removeItem(`rag_session_${key}`);
  }
  if (messages.innerHTML.trim()) {
    localStorage.setItem(`rag_html_${key}`, messages.innerHTML);
  }
}

function loadChatState() {
  const key = activeDocument || "global";
  currentSessionId = localStorage.getItem(`rag_session_${key}`) || null;
  const savedHtml = localStorage.getItem(`rag_html_${key}`);
  
  if (savedHtml) {
    messages.innerHTML = savedHtml;
    const welcome = document.getElementById("welcome");
    if (welcome && savedHtml.includes("message bubble")) {
      welcome.style.display = "none";
    }
  } else {
    resetToWelcome();
  }
  messages.scrollTop = messages.scrollHeight;
}

function resetToWelcome() {
  messages.innerHTML = `
    <div class="welcome" id="welcome">
      <div class="welcome-icon">◈</div>
      <h2>Ask Anything — Documents or the Web</h2>
      <p>Click <strong>+</strong> to upload a file, or switch to Web Search for live internet answers.</p>
      <div class="feature-grid">
        <div class="feature-card">🔍 Semantic vector search</div>
        <div class="feature-card">🌐 Live web search via DuckDuckGo</div>
        <div class="feature-card">🖼️ Image understanding via Gemini Vision</div>
        <div class="feature-card">⚡ Real-time streaming answers</div>
      </div>
    </div>
  `;
}

// ── DOM References ────────────────────────────────────────────────────────────
// Attach / Upload
const attachBtn         = document.getElementById("attachBtn");
const fileInput         = document.getElementById("fileInput");
const attachPreview     = document.getElementById("attachPreview");
const attachPreviewName = document.getElementById("attachPreviewName");
const attachPreviewIcon = document.getElementById("attachPreviewIcon");
const removeFile        = document.getElementById("removeFile");

// Quote preview
const quotePreview     = document.getElementById("quotePreview");
const quotePreviewText = document.getElementById("quotePreviewText");
const removeQuote      = document.getElementById("removeQuote");

const docsList    = document.getElementById("docsList");
const refreshDocs = document.getElementById("refreshDocs");

const messages      = document.getElementById("messages");
const welcome       = document.getElementById("welcome");
const questionInput = document.getElementById("questionInput");
const sendBtn       = document.getElementById("sendBtn");
const sendIcon      = document.getElementById("sendIcon");
const sendSpinner   = document.getElementById("sendSpinner");

const sourcesPanel = document.getElementById("sourcesPanel");
const sourcesList  = document.getElementById("sourcesList");
const clearChat    = document.getElementById("clearChat");
const sidebarToggle = document.getElementById("sidebarToggle");
const sidebar      = document.getElementById("sidebar");

const statusDot  = document.getElementById("statusDot");
const statusText = document.getElementById("statusText");
const toastContainer = document.getElementById("toastContainer");

// Mode toggle DOM
const modeDocuments = document.getElementById("modeDocuments");
const modeWebSearch = document.getElementById("modeWebSearch");
const inputHint     = document.getElementById("inputHint");

// Auth DOM
const authOverlay = document.getElementById("authOverlay");
const sidebarUser = document.getElementById("sidebarUser");
const userAvatar = document.getElementById("userAvatar");
const userName = document.getElementById("userName");
const userEmail = document.getElementById("userEmail");
const logoutBtn = document.getElementById("logoutBtn");

// ── Authenticated Fetch Wrapper ───────────────────────────────────────────────

async function apiFetch(endpoint, options = {}) {
  if (!jwtToken) {
    showAuth();
    throw new Error("Not authenticated");
  }

  const headers = new Headers(options.headers || {});
  headers.set("Authorization", `Bearer ${jwtToken}`);

  const res = await fetch(`${API}${endpoint}`, { ...options, headers });
  
  if (res.status === 401) {
    handleLogout(); // Token expired or invalid
    throw new Error("Session expired. Please sign in again.");
  }
  
  return res;
}

// ── Auth Logic ────────────────────────────────────────────────────────────────

function showAuth() {
  authOverlay.classList.remove("hidden");
  sidebarUser.style.display = "none";
}

function hideAuth() {
  authOverlay.classList.add("hidden");
  sidebarUser.style.display = "flex";
  userAvatar.src = userProfile?.picture || "";
  userName.textContent = userProfile?.name || "User";
  userEmail.textContent = userProfile?.email || "";
}

function handleLogout() {
  jwtToken = null;
  userProfile = null;
  localStorage.removeItem("rag_jwt");
  localStorage.removeItem("rag_user");
  showAuth();
}

logoutBtn.addEventListener("click", () => {
  if (confirm("Are you sure you want to sign out?")) {
    handleLogout();
  }
});

// Google Identity Callback
window.handleCredentialResponse = async (response) => {
  try {
    const res = await fetch(`${API}/auth/google`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ credential: response.credential }),
    });

    if (!res.ok) {
      const errorData = await res.json().catch(() => ({}));
      throw new Error(errorData.detail || "Google login failed on backend");
    }

    const data = await res.json();
    jwtToken = data.access_token;
    userProfile = data.user;
    
    localStorage.setItem("rag_jwt", jwtToken);
    localStorage.setItem("rag_user", JSON.stringify(userProfile));
    
    hideAuth();
    initializeApp(); // Start loading data now that we are auth'd
  } catch (err) {
    showToast("Login failed: " + err.message, "error");
  }
};

function initAuth() {
  if (jwtToken && userProfile) {
    hideAuth();
    initializeApp();
  } else {
    showAuth();
  }
}

// ── Mode Toggle ───────────────────────────────────────────────────────────────

function setMode(mode) {
  searchMode = mode;
  if (mode === "web") {
    modeDocuments.classList.remove("active");
    modeWebSearch.classList.add("active");
    questionInput.placeholder = "Search the internet...";
    inputHint.textContent = "🌐 Web Search Mode · DuckDuckGo + Gemini · Live internet results";
    sendBtn.disabled = false;
  } else {
    modeWebSearch.classList.remove("active");
    modeDocuments.classList.add("active");
    questionInput.placeholder = "Ask a question about your documents...";
    inputHint.textContent = "📄 Document Mode · Llama 4 Scout · Answers based only on uploaded documents";
    checkHealth(); // Re-evaluate send button based on backend health
  }
}

modeDocuments.addEventListener("click", () => setMode("documents"));
modeWebSearch.addEventListener("click", () => setMode("web"));

// ── File Attach (+ Button) — Auto-uploads like ChatGPT/Claude ──────────────────────────────

attachBtn.addEventListener("click", () => fileInput.click());

fileInput.addEventListener("change", () => {
  if (fileInput.files[0]) setSelectedFile(fileInput.files[0]);
});

function getFileEmoji(filename) {
  const ext = filename.split('.').pop().toLowerCase();
  if (['png','jpg','jpeg','webp','gif'].includes(ext)) return '🖼️';
  if (ext === 'pdf') return '📕';
  if (['docx','doc'].includes(ext)) return '📘';
  if (['pptx','ppt'].includes(ext)) return '📊';
  if (ext === 'txt') return '📝';
  return '📄';
}

function showAttachPill(icon, name, state = 'uploading') {
  attachPreviewIcon.textContent = icon;
  attachPreviewName.textContent = name;
  attachPreview.className = 'attach-preview';
  if (state === 'uploading') attachPreview.classList.add('uploading');
  if (state === 'success')   attachPreview.classList.add('success');
  if (state === 'error')     attachPreview.classList.add('error');
  attachPreview.classList.remove('hidden');
}

function setSelectedFile(file) {
  activeFile = file;
  const emoji = getFileEmoji(file.name);
  // Show pill immediately with uploading state
  showAttachPill('⏳', file.name, 'uploading');
  // Auto-upload right away
  autoUpload(file, emoji);
}

async function autoUpload(file, emoji) {
  if (!jwtToken) { showToast('Please sign in first.', 'error'); return; }

  // Disable attach button during upload
  attachBtn.disabled = true;

  const formData = new FormData();
  formData.append('file', file);

  try {
    const res = await apiFetch('/upload', { method: 'POST', body: formData });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Upload failed');

    // Show success state in pill
    showAttachPill(emoji, `✓ ${data.filename} — ready`, 'success');
    activeDocument = data.filename;
    loadDocuments();
    checkHealth();

    // Auto-hide pill after 2.5 seconds
    setTimeout(() => {
      attachPreview.classList.add('hidden');
      activeFile = null;
      fileInput.value = '';
    }, 2500);

  } catch (err) {
    showAttachPill('❌', `Failed: ${err.message}`, 'error');
    showToast(`❌ Upload failed: ${err.message}`, 'error');
    activeFile = null;
    fileInput.value = '';
    // Hide error pill after 4s
    setTimeout(() => attachPreview.classList.add('hidden'), 4000);
  } finally {
    attachBtn.disabled = false;
  }
}

removeFile.addEventListener('click', () => {
  activeFile = null;
  fileInput.value = '';
  attachPreview.classList.add('hidden');
});

// ── Health Check ──────────────────────────────────────────────────────────────

async function checkHealth() {
  try {
    const res = await apiFetch("/health");
    if (res.ok) {
      const data = await res.json();
      statusDot.className = "status-dot online";
      statusText.textContent = `Online · ${data.total_files} doc${data.total_files !== 1 ? "s" : ""}`;
      sendBtn.disabled = false;
    }
  } catch (err) {
    if (err.message === "Not authenticated" || err.message.includes("expired")) return;
    statusDot.className = "status-dot offline";
    statusText.textContent = "Backend offline";
    sendBtn.disabled = true;
  }
}

// ── Document List ─────────────────────────────────────────────────────────────

async function loadDocuments() {
  try {
    const res = await apiFetch("/documents");
    const data = await res.json();
    renderDocuments(data.documents || []);
  } catch { }
}

function getFileIcon(filename) {
  const ext = filename.split('.').pop().toLowerCase();
  switch (ext) {
    case 'pdf': return '📕';
    case 'docx':
    case 'doc': return '📘';
    case 'pptx':
    case 'ppt': return '📊';
    case 'txt': return '📝';
    default: return '📄';
  }
}

function renderDocuments(docs) {
  if (!docs.length) {
    docsList.innerHTML = '<li class="docs-empty">No documents yet</li>';
    return;
  }

  // Add "All Documents" option at the top
  const allDocsHtml = `
    <li class="doc-item ${!activeDocument ? "active" : ""}" data-doc="">
      <span class="doc-name" title="Search across all documents">📚 All Documents</span>
    </li>
  `;

  const docsHtml = docs.map(doc => `
    <li class="doc-item ${activeDocument === doc ? "active" : ""}" data-doc="${doc}">
      <span class="doc-name" title="${doc}">${getFileIcon(doc)} ${doc}</span>
      <button class="doc-delete" data-doc="${doc}" title="Delete">✕</button>
    </li>
  `).join("");

  docsList.innerHTML = allDocsHtml + docsHtml;

  docsList.querySelectorAll(".doc-item").forEach(item => {
    item.addEventListener("click", (e) => {
      if (e.target.classList.contains("doc-delete")) return;
      
      saveChatState();
      const doc = item.dataset.doc;
      activeDocument = doc || null;
      localStorage.setItem("rag_activeDocument", activeDocument || "");
      loadChatState();
      renderDocuments(docs);
    });
  });

  docsList.querySelectorAll(".doc-delete").forEach(btn => {
    btn.addEventListener("click", async () => {
      const doc = btn.dataset.doc;
      if (!(await showConfirm(`Delete '${doc}' from the database?`))) return;
      try {
        const res = await apiFetch(`/documents/${encodeURIComponent(doc)}`, { method: "DELETE" });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail);
        showToast(`🗑 '${doc}' deleted`, "success");
        
        localStorage.removeItem(`rag_session_${doc}`);
        localStorage.removeItem(`rag_html_${doc}`);
        
        if (activeDocument === doc) {
          activeDocument = null;
          localStorage.removeItem("rag_activeDocument");
          loadChatState();
        }
        
        loadDocuments();
        checkHealth();
      } catch (err) {
        showToast(`❌ ${err.message}`, "error");
      }
    });
  });
}

refreshDocs.addEventListener("click", loadDocuments);

// ── Chat ──────────────────────────────────────────────────────────────────────

questionInput.addEventListener("input", () => {
  questionInput.style.height = "auto";
  questionInput.style.height = Math.min(questionInput.scrollHeight, 160) + "px";
});

questionInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    if (!sendBtn.disabled) sendMessage();
  }
});

sendBtn.addEventListener("click", sendMessage);

async function sendMessage() {
  let question = questionInput.value.trim();
  if (!question && !currentQuote) return;

  if (currentQuote) {
    const quoteFormatted = currentQuote.split('\n').map(line => `> ${line}`).join('\n');
    question = `${quoteFormatted}\n\n${question}`.trim();
  }

  questionInput.value = "";
  questionInput.style.height = "auto";
  
  // Clear quote preview
  currentQuote = "";
  quotePreview.classList.add("hidden");

  const welcomeEl = document.getElementById("welcome");
  if (welcomeEl) welcomeEl.style.display = "none";
  appendMessage("user", question);

  sendBtn.disabled = true;
  sendIcon.classList.add("hidden");
  sendSpinner.classList.remove("hidden");
  sourcesPanel.classList.add("hidden");

  // Create a streaming assistant bubble
  const { msgEl, bubble } = createStreamingBubble();
  messages.appendChild(msgEl);
  messages.scrollTop = messages.scrollHeight;

  let rawAnswer = "";

  try {
    // Route to /search (web) or /chat (documents) based on mode
    const endpoint = searchMode === "web" ? "/search" : "/chat";
    const body = searchMode === "web"
      ? JSON.stringify({ query: question, filename_filter: activeDocument || null, session_id: webSessionId })
      : JSON.stringify({ question, session_id: currentSessionId, filename_filter: activeDocument || null });

    const res = await apiFetch(endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body,
    });

    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      throw new Error(errData.detail || "Request failed");
    }

    // Read the SSE stream
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });

      // Parse SSE events from buffer
      const parts = buffer.split("\n\n");
      buffer = parts.pop(); // Keep incomplete last chunk

      for (const part of parts) {
        const eventMatch = part.match(/^event: (\w+)/);
        const dataMatch = part.match(/^data: (.+)/m);
        if (!eventMatch || !dataMatch) continue;

        const eventType = eventMatch[1];
        let payload;
        try { payload = JSON.parse(dataMatch[1]); } catch { continue; }

        if (eventType === "token") {
          rawAnswer += payload.text;
          // Live-render markdown as tokens arrive
          bubble.innerHTML = renderMarkdown(rawAnswer);
          // Highlight any complete code blocks
          bubble.querySelectorAll("pre code:not(.hljs)").forEach(el => hljs.highlightElement(el));
          messages.scrollTop = messages.scrollHeight;

        } else if (eventType === "done") {
          if (searchMode === "documents") {
            currentSessionId = payload.session_id || currentSessionId;
            saveChatState();
          } else if (searchMode === "web") {
            // Save web session ID so follow-up questions work
            webSessionId = payload.session_id || webSessionId;
            if (webSessionId) localStorage.setItem("rag_web_session", webSessionId);
          }
          // Intentionally omitting renderSources to keep interface clean

        } else if (eventType === "error") {
          bubble.innerHTML = `<span style="color:var(--error)">⚠️ ${escapeHtml(payload.message)}</span>`;
          showToast(`❌ ${payload.message}`, "error");
        }
      }
    }

    // Final render pass to ensure everything is highlighted
    bubble.querySelectorAll("pre code:not(.hljs)").forEach(el => hljs.highlightElement(el));
    saveChatState();

  } catch (err) {
    bubble.innerHTML = `<span style="color:var(--error)">⚠️ ${escapeHtml(err.message)}</span>`;
    showToast(`❌ ${err.message}`, "error");
  } finally {
    sendBtn.disabled = false;
    sendIcon.classList.remove("hidden");
    sendSpinner.classList.add("hidden");
    questionInput.focus();
    saveChatState();
  }
}

// ── Clipboard Image Paste (Ctrl+V) ────────────────────────────────────────────────────

document.addEventListener("paste", (e) => {
  const items = e.clipboardData?.items;
  if (!items) return;
  for (const item of items) {
    if (item.type.startsWith("image/")) {
      const file = item.getAsFile();
      if (file) {
        // Give it a timestamped name
        const ext = item.type.split("/")[1] || "png";
        const namedFile = new File([file], `screenshot_${Date.now()}.${ext}`, { type: item.type });
        setSelectedFile(namedFile);
        showToast("🖼️ Screenshot pasted! Click \"Upload & Process\" to analyse it.", "info", 5000);
        e.preventDefault();
        break;
      }
    }
  }
});

// ── Message Rendering ─────────────────────────────────────────────────────────

/** Global copy functions for inline onclick handlers */
window.copyEncodedText = function(btn, encoded) {
  const text = decodeURIComponent(encoded);
  navigator.clipboard.writeText(text).catch(()=>{});
  const original = btn.innerHTML;
  btn.innerHTML = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="20 6 9 17 4 12"></polyline></svg> Copied!';
  setTimeout(() => btn.innerHTML = original, 2000);
};

window.copyMessageText = function(btn) {
  // Find the bubble sibling
  const msgEl = btn.closest('.message');
  const bubble = msgEl.querySelector('.message-bubble');
  const text = bubble.innerText;
  navigator.clipboard.writeText(text).catch(()=>{});
  const original = btn.innerHTML;
  btn.innerHTML = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="20 6 9 17 4 12"></polyline></svg>';
  setTimeout(() => btn.innerHTML = original, 2000);
};

window.editMessageText = function(btn) {
  const msgEl = btn.closest('.message');
  const bubble = msgEl.querySelector('.message-bubble');
  questionInput.value = bubble.innerText;
  questionInput.focus();
  questionInput.style.height = "auto";
  questionInput.style.height = Math.min(questionInput.scrollHeight, 160) + "px";
};

if (typeof marked !== "undefined") {
  const renderer = new marked.Renderer();
  renderer.code = function(tokenOrCode, language, isEscaped) {
    const isTokenObj = typeof tokenOrCode === 'object' && tokenOrCode !== null;
    const rawCode = isTokenObj ? tokenOrCode.text : tokenOrCode;
    const rawLang = isTokenObj ? tokenOrCode.lang : language;
    
    let lang = rawLang || '';
    let highlighted = rawCode;
    if (lang && hljs.getLanguage(lang)) {
      try { highlighted = hljs.highlight(rawCode, { language: lang }).value; } catch {}
    } else {
      try { highlighted = hljs.highlightAuto(rawCode).value; } catch {}
    }
    const encoded = encodeURIComponent(rawCode);
    return `
      <div class="code-block-wrapper">
        <div class="code-header">
          <span class="code-lang">${lang}</span>
          <button class="btn-copy-code" onclick="copyEncodedText(this, '${encoded}')" title="Copy code">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path></svg>
            Copy code
          </button>
        </div>
        <pre class="custom-wrapped"><code class="hljs ${lang}">${highlighted}</code></pre>
      </div>`;
  };

  marked.setOptions({
    renderer: renderer,
    breaks: true,
    gfm: true
  });
}

function renderMarkdown(text) {
  if (typeof marked === "undefined") return escapeHtml(text);
  // marked.parse returns HTML — safe because Gemini output is trusted
  return marked.parse(text);
}

function appendMessage(role, text) {
  const msgEl = document.createElement("div");
  msgEl.className = `message ${role}`;
  if (role === "user") {
    const modeBadge = searchMode === "web"
      ? `<span class="mode-badge web">🌐 Web Search</span>`
      : `<span class="mode-badge doc">📄 Document AI</span>`;
    msgEl.innerHTML = `
      <span class="message-role">You ${modeBadge}</span>
      <div class="message-bubble">${escapeHtml(text)}</div>
      <div class="message-actions">
        <button class="btn-action" onclick="copyMessageText(this)" title="Copy message">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path></svg>
        </button>
        <button class="btn-action" onclick="editMessageText(this)" title="Edit message">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9"></path><path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z"></path></svg>
        </button>
      </div>
    `;
  } else {
    msgEl.innerHTML = `
      <span class="message-role">Assistant</span>
      <div class="message-bubble markdown-body">${renderMarkdown(text)}</div>
      <div class="message-actions">
        <button class="btn-action" onclick="copyMessageText(this)" title="Copy message">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path></svg>
        </button>
      </div>
    `;
    msgEl.querySelectorAll("pre code:not(.hljs)").forEach(el => hljs.highlightElement(el));
  }
  messages.appendChild(msgEl);
  messages.scrollTop = messages.scrollHeight;
  return msgEl;
}

/** Creates an empty streaming assistant bubble. Returns {msgEl, bubble}. */
function createStreamingBubble() {
  const msgEl = document.createElement("div");
  msgEl.className = "message assistant";
  const label = document.createElement("span");
  label.className = "message-role";
  const isWeb = searchMode === "web";
  const modeBadge = isWeb
    ? `<span class="mode-badge web">🌐 Web Search</span>`
    : `<span class="mode-badge doc">📄 Document AI</span>`;
  label.innerHTML = `Assistant ${modeBadge}`;
  const bubble = document.createElement("div");
  bubble.className = "message-bubble markdown-body streaming";
  // Start with a blinking cursor
  bubble.innerHTML = '<span class="cursor">▍</span>';
  
  const actions = document.createElement("div");
  actions.className = "message-actions";
  actions.innerHTML = `
    <button class="btn-action" onclick="copyMessageText(this)" title="Copy message">
      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path></svg>
    </button>
  `;

  msgEl.appendChild(label);
  msgEl.appendChild(bubble);
  msgEl.appendChild(actions);
  return { msgEl, bubble };
}

function showTyping() {
  const el = document.createElement("div");
  el.className = "message assistant";
  el.innerHTML = `
    <span class="message-role">Assistant</span>
    <div class="typing-indicator">
      <div class="typing-dot"></div>
      <div class="typing-dot"></div>
      <div class="typing-dot"></div>
    </div>
  `;
  messages.appendChild(el);
  messages.scrollTop = messages.scrollHeight;
  return el;
}

function renderSources(sources, type) {
  if (type === "web") {
    // Render web sources as clickable cards
    sourcesList.innerHTML = `<div class="web-sources">${
      sources.map(s => `
        <div class="web-source-card">
          <a href="${escapeHtml(s.url)}" target="_blank" rel="noopener noreferrer" title="${escapeHtml(s.title)}">
            🌐 ${escapeHtml(s.title)}
          </a>
          <p>${escapeHtml(s.snippet)}</p>
        </div>`).join("")
    }</div>`;
  } else {
    // Render document sources as tags
    sourcesList.innerHTML = sources.map(s =>
      `<span class="source-tag">📄 ${escapeHtml(s.filename)} — Page ${s.page}</span>`
    ).join("");
  }
  sourcesPanel.classList.remove("hidden");
}

// ── Clear Chat ────────────────────────────────────────────────────────────────

clearChat.addEventListener("click", async () => {
  if (!(await showConfirm("Are you sure you want to clear this chat history?"))) return;

  if (currentSessionId) {
    await apiFetch("/chat/clear", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: currentSessionId }),
    }).catch(() => {});
  }

  currentSessionId = null;
  const key = activeDocument || "global";
  localStorage.removeItem(`rag_session_${key}`);
  localStorage.removeItem(`rag_html_${key}`);
  
  resetToWelcome();
  sourcesPanel.classList.add("hidden");
  showToast("Chat history cleared", "info");
});

// ── Sidebar Toggle ────────────────────────────────────────────────────────────

sidebarToggle.addEventListener("click", () => {
  if (window.innerWidth <= 640) {
    sidebar.classList.toggle("open");
  } else {
    sidebar.classList.toggle("collapsed");
  }
});

// ── Toast & Modal ─────────────────────────────────────────────────────────────

function showToast(message, type = "info", duration = 4000) {
  const toast = document.createElement("div");
  toast.className = `toast ${type}`;
  toast.textContent = message;
  toastContainer.appendChild(toast);
  setTimeout(() => {
    toast.style.opacity = "0";
    toast.style.transition = "opacity 0.3s";
    setTimeout(() => toast.remove(), 300);
  }, duration);
}

const confirmModal = document.getElementById("confirmModal");
const confirmMessage = document.getElementById("confirmMessage");
const btnConfirmOk = document.getElementById("btnConfirmOk");
const btnConfirmCancel = document.getElementById("btnConfirmCancel");

function showConfirm(message) {
  return new Promise((resolve) => {
    confirmMessage.textContent = message;
    confirmModal.classList.remove("hidden");
    const handleOk = () => { cleanup(); resolve(true); };
    const handleCancel = () => { cleanup(); resolve(false); };
    const cleanup = () => {
      confirmModal.classList.add("hidden");
      btnConfirmOk.removeEventListener("click", handleOk);
      btnConfirmCancel.removeEventListener("click", handleCancel);
    };
    btnConfirmOk.addEventListener("click", handleOk);
    btnConfirmCancel.addEventListener("click", handleCancel);
  });
}

function escapeHtml(text) {
  return text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

// ── Init ──────────────────────────────────────────────────────────────────────

function initializeApp() {
  loadChatState();
  checkHealth();
  // Don't fetch documents initially if not logged in
  if (userProfile) loadDocuments();
}

// ── Text Selection "Ask System" Feature ──────────────────────────────────────

const askPopup = document.createElement("div");
askPopup.id = "askPopup";
askPopup.className = "ask-popup hidden";
askPopup.innerHTML = `
  <button class="ask-popup-btn" id="askPopupCopy">
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path></svg> Copy
  </button>
  <div class="ask-popup-divider"></div>
  <button class="ask-popup-btn" id="askPopupReply">
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="9 17 4 12 9 7"></polyline><path d="M20 18v-2a4 4 0 0 0-4-4H4"></path></svg> Ask RAG
  </button>
`;
document.body.appendChild(askPopup);

document.addEventListener("selectionchange", () => {
  const selection = window.getSelection();
  const text = selection.toString().trim();
  
  if (text.length > 0 && selection.anchorNode && selection.anchorNode.parentElement) {
    // Show only if selection is inside an assistant message bubble
    const assistantBubble = selection.anchorNode.parentElement.closest('.message.assistant');
    if (assistantBubble && messages.contains(assistantBubble)) {
      const range = selection.getRangeAt(0);
      const rect = range.getBoundingClientRect();
      
      // Position the popup exactly centered above the selection
      askPopup.style.top = `${rect.top + window.scrollY - 40}px`;
      askPopup.style.left = `${rect.left + window.scrollX + (rect.width / 2)}px`;
      askPopup.classList.remove("hidden");
      askPopup.classList.add("visible");
      return;
    }
  }
  
  // Hide if invalid selection
  askPopup.classList.remove("visible");
  askPopup.classList.add("hidden");
});

let currentQuote = "";

askPopup.addEventListener("click", (e) => {
  const selectedText = window.getSelection().toString().trim();
  if (!selectedText) return;

  const btnCopy = e.target.closest('#askPopupCopy');
  const btnReply = e.target.closest('#askPopupReply');

  if (btnCopy) {
    // Copy to clipboard
    navigator.clipboard.writeText(selectedText).catch(()=>{});
    const originalHtml = btnCopy.innerHTML;
    btnCopy.innerHTML = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="20 6 9 17 4 12"></polyline></svg> Copied!';
    setTimeout(() => {
      askPopup.classList.remove("visible");
      askPopup.classList.add("hidden");
      window.getSelection().removeAllRanges();
      btnCopy.innerHTML = originalHtml;
    }, 1000);
  } else if (btnReply) {
    // Reply / Quote text
    currentQuote = selectedText;
    quotePreviewText.textContent = selectedText.length > 100 ? selectedText.substring(0, 100) + "..." : selectedText;
    quotePreview.classList.remove("hidden");
    
    questionInput.focus();
    
    // Hide popup and clear selection
    askPopup.classList.remove("visible");
    askPopup.classList.add("hidden");
    window.getSelection().removeAllRanges();
  }
});

removeQuote.addEventListener("click", () => {
  currentQuote = "";
  quotePreview.classList.add("hidden");
});

initializeApp();

// Start sequence
window.onload = initAuth;
