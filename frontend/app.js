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
    loadHistory();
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

// ===== Sample CSV download =====
document.getElementById("downloadSampleBtn").addEventListener("click", () => {
  const sampleCsv = [
    "email,name,score,grade,remarks",
    "juan.delacruz@gmail.com,Juan Dela Cruz,92,A,Great work",
    "maria.santos@gmail.com,Maria Santos,88,B+,Keep it up",
    "pedro.reyes@gmail.com,Pedro Reyes,75,C,Needs review",
  ].join("\n");
  const blob = new Blob([sampleCsv], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "sample_grades.csv";
  a.click();
  URL.revokeObjectURL(url);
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

async function loadHistory() {
  const section = document.getElementById("historySection");
  const tbody = document.getElementById("historyTableBody");
  try {
    const items = await api("/api/history");
    if (!items.length) {
      section.classList.add("hidden");
      return;
    }
    tbody.innerHTML = "";
    items.slice(0, 20).forEach(item => {
      const tr = document.createElement("tr");
      const creditsText = item.credits_left !== null && item.credits_left !== undefined
        ? `${item.credits_left} credits left`
        : "";
      if (item.type === "credit") {
        tr.classList.add("history-credit-row");
        tr.innerHTML = `
          <td colspan="4">${escapeHtml(item.description)}</td>
          <td>${escapeHtml(creditsText)}</td>
        `;
      } else {
        tr.innerHTML = `
          <td>${escapeHtml(item.filename || "roster.csv")}</td>
          <td>${item.sent_count} sent</td>
          <td>${item.failed_count} Failed</td>
          <td>${item.invalid_email_count} Invalid Address</td>
          <td>${escapeHtml(creditsText)}</td>
        `;
      }
      tbody.appendChild(tr);
    });
    section.classList.remove("hidden");
  } catch {
    section.classList.add("hidden");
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
    loadHistory();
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
  loadHistory();
});

// ===== Credits Pricing & GCash Purchase Modal =====
const pricingModal = document.getElementById("pricingModal");
const pricingPlansStep = document.getElementById("pricingPlansStep");
const gcashPayStep = document.getElementById("gcashPayStep");
const pricingFeedback = document.getElementById("pricingFeedback");
let pricingData = null;
let selectedPlan = null;

function setPricingFeedback(message, type = "ok") {
  if (!message) {
    pricingFeedback.classList.add("hidden");
    pricingFeedback.textContent = "";
    return;
  }
  pricingFeedback.className = `alert ${type === "error" ? "alert-error" : "alert-ok"}`;
  pricingFeedback.textContent = message;
  pricingFeedback.classList.remove("hidden");
}

function showPlansStep() {
  selectedPlan = null;
  gcashPayStep.classList.add("hidden");
  pricingPlansStep.classList.remove("hidden");
}

function openGcashStep(plan) {
  selectedPlan = plan;
  setPricingFeedback("");
  pricingPlansStep.classList.add("hidden");
  gcashPayStep.classList.remove("hidden");

  document.getElementById("selectedPlanBanner").innerHTML = `
    <strong>${escapeHtml(plan.name)}</strong>
    <span>&#8369;${plan.amount_php} &mdash; ${plan.credits} credits</span>
  `;

  const qrWrap = document.getElementById("gcashQrWrap");
  if (pricingData && pricingData.gcash_qr_url) {
    qrWrap.innerHTML = `
      <img src="${escapeHtml(pricingData.gcash_qr_url)}" alt="GCash QR Code" class="gcash-qr-img">
      <p class="hero-note" style="margin: 8px auto 0;">Scan with GCash, pay &#8369;${plan.amount_php}, then enter your reference number below.</p>
    `;
  } else {
    qrWrap.innerHTML = `
      <div class="alert alert-error">GCash QR code is not uploaded yet. Please contact the admin.</div>
    `;
  }

  document.getElementById("gcashRefInput").value = "";
}

async function loadPricingAndRequests() {
  const [pricing, myReqs] = await Promise.all([
    api("/api/pricing"),
    api("/api/purchase-requests").catch(() => []),
  ]);
  pricingData = pricing;

  const grid = document.getElementById("pricingGrid");
  grid.innerHTML = "";
  pricing.plans.forEach(plan => {
    const card = document.createElement("div");
    card.className = "pricing-card";
    card.innerHTML = `
      <div class="pricing-tier">${escapeHtml(plan.name)}</div>
      <div class="pricing-price">&#8369;${plan.amount_php} <span>- ${plan.credits} credits</span></div>
      <p class="pricing-desc">${escapeHtml(plan.description)}</p>
      <button type="button" class="stamp-btn pricing-buy-btn">Purchase</button>
    `;
    card.querySelector(".pricing-buy-btn").addEventListener("click", () => openGcashStep(plan));
    grid.appendChild(card);
  });

  const reqBlock = document.getElementById("myRequestsBlock");
  const reqList = document.getElementById("myRequestsList");
  if (!myReqs.length) {
    reqBlock.classList.add("hidden");
  } else {
    reqList.innerHTML = "";
    myReqs.slice(0, 5).forEach(r => {
      const row = document.createElement("div");
      row.className = "my-request-row";
      row.innerHTML = `
        <span>${escapeHtml(r.plan_name)} (&#8369;${r.amount_php} / ${r.credits} credits) &mdash; Ref: <code>${escapeHtml(r.reference_number)}</code></span>
        <span class="status-badge ${r.status === "approved" ? "status-ok" : r.status === "rejected" ? "status-flag" : "status-pending"}">${escapeHtml(r.status)}</span>
      `;
      reqList.appendChild(row);
    });
    reqBlock.classList.remove("hidden");
  }
}

async function openPricingModal() {
  setPricingFeedback("");
  showPlansStep();
  pricingModal.classList.remove("hidden");
  try {
    await loadPricingAndRequests();
  } catch (e) {
    setPricingFeedback(e.message, "error");
  }
}

document.getElementById("creditPillBtn").addEventListener("click", openPricingModal);

const statCreditsBox = document.getElementById("statCreditsBox");
if (statCreditsBox) {
  statCreditsBox.addEventListener("click", openPricingModal);
  statCreditsBox.addEventListener("keydown", e => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      openPricingModal();
    }
  });
}

document.getElementById("closePricingModalBtn").addEventListener("click", () => {
  pricingModal.classList.add("hidden");
});

pricingModal.addEventListener("click", e => {
  if (e.target === pricingModal) pricingModal.classList.add("hidden");
});

document.getElementById("backToPlansBtn").addEventListener("click", () => {
  setPricingFeedback("");
  showPlansStep();
});

document.getElementById("gcashConfirmForm").addEventListener("submit", async e => {
  e.preventDefault();
  if (!selectedPlan) return;
  const refInput = document.getElementById("gcashRefInput");
  const btn = document.getElementById("confirmPurchaseBtn");
  const reference = refInput.value.trim();
  if (!reference) return;

  btn.disabled = true;
  setPricingFeedback("");
  try {
    await api("/api/purchase-requests", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        plan_id: selectedPlan.id,
        reference_number: reference,
      }),
    });
    showPlansStep();
    await loadPricingAndRequests();
    setPricingFeedback(
      "Purchase request submitted! Your credits will be added once the admin reviews your reference number.",
      "ok"
    );
  } catch (err) {
    setPricingFeedback(err.message, "error");
  } finally {
    btn.disabled = false;
  }
});

init();
