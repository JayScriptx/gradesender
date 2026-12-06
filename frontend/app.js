// Frontend and backend are now served from the same origin (this backend
// serves the frontend files too), so we just use relative paths.
const API_BASE = "";

const views = {
  login: document.getElementById("loginView"),
  upload: document.getElementById("uploadView"),
  sending: document.getElementById("sendingView"),
  results: document.getElementById("resultsView"),
};

function showView(name) {
  Object.values(views).forEach(v => v.classList.add("hidden"));
  views[name].classList.remove("hidden");
}

let currentUser = null;
let currentPreview = null; // { upload_token, rows, ... }

async function api(path, options = {}) {
  const res = await fetch(`${API_BASE}${path}`, {
    credentials: "include",
    ...options,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || "Request failed");
  }
  return res.json();
}

const OAUTH_ERROR_MESSAGES = {
  no_refresh_token: "Google did not grant offline access. Please sign in again and allow mail sending.",
  oauth_failed: "Google sign-in was cancelled or failed. Please try again.",
  missing_userinfo: "Could not retrieve your Google profile email. Please try again.",
};

function showLoginErrorFromUrl() {
  const params = new URLSearchParams(window.location.search);
  const code = params.get("error");
  if (!code) return;

  const box = document.getElementById("loginError");
  box.textContent = OAUTH_ERROR_MESSAGES[code] || "Sign-in failed. Please try again.";
  box.classList.remove("hidden");
  window.history.replaceState({}, "", window.location.pathname);
}

async function init() {
  showLoginErrorFromUrl();
  try {
    currentUser = await api("/api/me");
    renderUser();
    showView("upload");
    loadJobs();
  } catch {
    showView("login");
  }
}

function renderUser() {
  document.getElementById("userBox").classList.remove("hidden");
  document.getElementById("userName").textContent = currentUser.name || currentUser.email;
  document.getElementById("userPic").src = currentUser.picture || "";
  document.getElementById("creditCount").textContent = currentUser.credits;
}

document.getElementById("loginBtn").addEventListener("click", () => {
  window.location.href = `${API_BASE}/auth/login`;
});

document.getElementById("logoutBtn").addEventListener("click", async () => {
  await api("/auth/logout", { method: "POST" });
  currentUser = null;
  document.getElementById("userBox").classList.add("hidden");
  showView("login");
});

// ===== Upload / dropzone =====
const dropzone = document.getElementById("dropzone");
const fileInput = document.getElementById("fileInput");

dropzone.addEventListener("click", () => fileInput.click());
dropzone.addEventListener("dragover", e => { e.preventDefault(); dropzone.classList.add("drag-over"); });
dropzone.addEventListener("dragleave", () => dropzone.classList.remove("drag-over"));
dropzone.addEventListener("drop", e => {
  e.preventDefault();
  dropzone.classList.remove("drag-over");
  if (e.dataTransfer.files.length) handleFile(e.dataTransfer.files[0]);
});
fileInput.addEventListener("change", () => {
  if (fileInput.files.length) handleFile(fileInput.files[0]);
});

async function handleFile(file) {
  const errBox = document.getElementById("uploadError");
  errBox.classList.add("hidden");
  document.getElementById("previewBlock").classList.add("hidden");

  const formData = new FormData();
  formData.append("file", file);

  try {
    const res = await fetch(`${API_BASE}/api/upload-csv`, {
      method: "POST",
      credentials: "include",
      body: formData,
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(err.detail || "Upload failed");
    }
    currentPreview = await res.json();
    renderPreview(currentPreview);
  } catch (e) {
    errBox.textContent = e.message;
    errBox.classList.remove("hidden");
  }
}

function renderPreview(preview) {
  document.getElementById("statTotal").textContent = preview.total_rows;
  document.getElementById("statValid").textContent = preview.valid_rows;
  document.getElementById("statInvalid").textContent = preview.invalid_rows;
  document.getElementById("statCredits").textContent = preview.credits_available;

  const lowCredits = document.getElementById("lowCreditsAlert");
  lowCredits.classList.toggle("hidden", preview.enough_credits);

  // Build table header dynamically: #, Status, Email, Name, then whatever
  // extra columns this particular CSV had (varies per upload).
  const headRow = document.getElementById("previewTableHead");
  headRow.querySelectorAll(".dynamic-col").forEach(el => el.remove());
  preview.extra_columns.forEach(col => {
    const th = document.createElement("th");
    th.className = "dynamic-col";
    th.textContent = col.label;
    headRow.appendChild(th);
  });

  const tbody = document.getElementById("previewTableBody");
  tbody.innerHTML = "";
  preview.rows.forEach(row => {
    const tr = document.createElement("tr");
    if (!row.valid_email) tr.classList.add("row-flagged");
    let cells = `
      <td>${row.row_number}</td>
      <td>${row.valid_email
        ? '<span class="status-badge status-ok">Valid</span>'
        : `<span class="status-badge status-flag" title="${escapeHtml(row.reason || "")}">Flagged</span>`}</td>
      <td>${escapeHtml(row.email)}</td>
      <td>${escapeHtml(row.name || "")}</td>
    `;
    preview.extra_columns.forEach(col => {
      cells += `<td>${escapeHtml(row.extra[col.key] || "")}</td>`;
    });
    tr.innerHTML = cells;
    tbody.appendChild(tr);
  });

  document.getElementById("previewBlock").classList.remove("hidden");

  // Pre-fill the template editor with backend-computed defaults that match
  // this upload's actual columns.
  document.getElementById("subjectInput").value = preview.default_subject;
  document.getElementById("bodyInput").value = preview.default_body;

  const placeholders = ["name", "email", ...preview.extra_columns.map(c => c.key)];
  document.getElementById("placeholderHint").innerHTML =
    "Available placeholders: " + placeholders.map(p => `<code>{${escapeHtml(p)}}</code>`).join(", ");

  const sendBtn = document.getElementById("sendBtn");
  sendBtn.disabled = !preview.enough_credits || preview.valid_rows === 0;
  sendBtn.textContent = preview.valid_rows === 0
    ? "No valid recipients to send to"
    : `Send to ${preview.valid_rows} valid recipient${preview.valid_rows === 1 ? "" : "s"}`;
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function csvCell(value) {
  let str = String(value ?? "");
  if (/^[=+\-@\t\r]/.test(str)) {
    str = "'" + str;
  }
  return `"${str.replace(/"/g, '""')}"`;
}

async function loadJobs() {
  const block = document.getElementById("historyBlock");
  const tbody = document.getElementById("historyTableBody");
  try {
    const jobs = await api("/api/jobs");
    if (!jobs.length) {
      block.classList.add("hidden");
      return;
    }
    tbody.innerHTML = "";
    jobs.slice(0, 10).forEach(job => {
      const tr = document.createElement("tr");
      const when = job.created_at ? new Date(job.created_at).toLocaleString() : "";
      tr.innerHTML = `
        <td>${escapeHtml(when)}</td>
        <td>${escapeHtml(job.filename || "roster.csv")}</td>
        <td>${escapeHtml(job.status)}</td>
        <td>${job.sent_count}</td>
        <td>${job.failed_count}</td>
        <td>${job.invalid_email_count}</td>
      `;
      tbody.appendChild(tr);
    });
    block.classList.remove("hidden");
  } catch {
    block.classList.add("hidden");
  }
}

// ===== Send =====
document.getElementById("sendBtn").addEventListener("click", async () => {
  if (!currentPreview) return;
  const sendBtn = document.getElementById("sendBtn");
  sendBtn.disabled = true;
  showView("sending");

  const subject = document.getElementById("subjectInput").value;
  const body = document.getElementById("bodyInput").value;

  try {
    const result = await api("/api/send", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        upload_token: currentPreview.upload_token,
        subject_template: subject,
        body_template: body,
      }),
    });
    renderResults(result);
    showView("results");
    loadJobs();
  } catch (e) {
    showView("upload");
    sendBtn.disabled = !currentPreview.enough_credits || currentPreview.valid_rows === 0;
    const errBox = document.getElementById("uploadError");
    errBox.textContent = e.message;
    errBox.classList.remove("hidden");
  }
});

let lastFailedRows = [];

function renderResults(result) {
  document.getElementById("resultSent").textContent = result.sent_count;
  document.getElementById("resultFailed").textContent = result.failed_count;
  document.getElementById("resultInvalid").textContent = result.invalid_email_count;
  document.getElementById("resultCredits").textContent = result.credits_remaining;

  document.getElementById("creditCount").textContent = result.credits_remaining;
  if (currentUser) currentUser.credits = result.credits_remaining;

  lastFailedRows = result.failed_rows;
  const failedBlock = document.getElementById("failedBlock");
  const tbody = document.getElementById("failedTableBody");
  tbody.innerHTML = "";

  if (result.failed_rows.length === 0) {
    failedBlock.classList.add("hidden");
  } else {
    result.failed_rows.forEach(row => {
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td>${escapeHtml(row.email)}</td>
        <td>${escapeHtml(row.name || "")}</td>
        <td>${escapeHtml(row.error_message || row.status)}</td>
      `;
      tbody.appendChild(tr);
    });
    failedBlock.classList.remove("hidden");
  }
}

document.getElementById("downloadFailedBtn").addEventListener("click", () => {
  const header = "email,name,reason\n";
  const csv = header + lastFailedRows
    .map(r => [
      csvCell(r.email),
      csvCell(r.name || ""),
      csvCell(r.error_message || r.status || ""),
    ].join(","))
    .join("\n");
  const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "not_delivered.csv";
  a.click();
  URL.revokeObjectURL(url);
});

document.getElementById("newUploadBtn").addEventListener("click", () => {
  currentPreview = null;
  fileInput.value = "";
  document.getElementById("previewBlock").classList.add("hidden");
  document.getElementById("uploadError").classList.add("hidden");
  showView("upload");
});

init();
