// Point this at your backend. During local dev with the default setup,
// this matches backend/.env's BACKEND_BASE_URL.
const API_BASE = "https://gradesender-backend.onrender.com";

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

async function init() {
  try {
    currentUser = await api("/api/me");
    renderUser();
    showView("upload");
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
        : `<span class="status-badge status-flag" title="${row.reason || ""}">Flagged</span>`}</td>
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
    "Available placeholders: " + placeholders.map(p => `<code>{${p}}</code>`).join(", ");

  const sendBtn = document.getElementById("sendBtn");
  sendBtn.disabled = !preview.enough_credits || preview.valid_rows === 0;
  sendBtn.textContent = preview.valid_rows === 0
    ? "No valid recipients to send to"
    : `Send to ${preview.valid_rows} valid recipient${preview.valid_rows === 1 ? "" : "s"}`;
}

function escapeHtml(str) {
  const div = document.createElement("div");
  div.textContent = str;
  return div.innerHTML;
}

// ===== Send =====
document.getElementById("sendBtn").addEventListener("click", async () => {
  if (!currentPreview) return;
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
  } catch (e) {
    showView("upload");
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
    .map(r => `${r.email},${r.name || ""},"${(r.error_message || r.status || "").replace(/"/g, '""')}"`)
    .join("\n");
  const blob = new Blob([csv], { type: "text/csv" });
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
