function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    credentials: "include",
    ...options,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || "Request failed");
  }
  return res.json();
}

const adminGate = document.getElementById("adminGate");
const adminDashboard = document.getElementById("adminDashboard");
const adminHeaderActions = document.getElementById("adminHeaderActions");
const adminAlert = document.getElementById("adminAlert");

function showAdminAlert(message, type = "ok") {
  if (!message) {
    adminAlert.classList.add("hidden");
    adminAlert.textContent = "";
    return;
  }
  adminAlert.className = `alert ${type === "error" ? "alert-error" : "alert-ok"}`;
  adminAlert.textContent = message;
  adminAlert.classList.remove("hidden");
}

function setUnlocked(unlocked) {
  adminGate.classList.toggle("hidden", unlocked);
  adminDashboard.classList.toggle("hidden", !unlocked);
  adminHeaderActions.classList.toggle("hidden", !unlocked);
}

async function initAdmin() {
  try {
    const me = await api("/api/admin/me");
    if (me.authenticated) {
      setUnlocked(true);
      await loadDashboard();
    } else {
      setUnlocked(false);
    }
  } catch {
    setUnlocked(false);
  }
}

async function loadDashboard() {
  const data = await api("/api/admin/dashboard");
  renderRequestsGrid(data.requests);
  renderUsers(data.users);
  renderQrPreview(data.gcash_qr_url);
}

function renderRequestsGrid(requests) {
  const grid = document.getElementById("requestsGrid");
  const emptyNote = document.getElementById("noRequestsNote");
  grid.innerHTML = "";

  if (!requests.length) {
    emptyNote.classList.remove("hidden");
    return;
  }
  emptyNote.classList.add("hidden");

  requests.forEach(req => {
    const card = document.createElement("div");
    card.className = `request-card ${req.status === "pending" ? "is-pending" : ""}`;
    const badgeClass =
      req.status === "approved" ? "status-ok" :
      req.status === "rejected" ? "status-flag" : "status-pending";
    const when = req.created_at ? new Date(req.created_at).toLocaleString() : "";

    card.innerHTML = `
      <div class="request-card-top">
        <strong>${escapeHtml(req.plan_name)}</strong>
        <span class="status-badge ${badgeClass}">${escapeHtml(req.status)}</span>
      </div>
      <div class="request-email">${escapeHtml(req.user_email)}</div>
      <div style="font-size:0.82rem;color:var(--chalk-dim);">
        &#8369;${req.amount_php} &rarr; <strong>+${req.credits} credits</strong>
        (current: ${req.user_credits})
      </div>
      <div class="request-ref">Ref: ${escapeHtml(req.reference_number)}</div>
      <div style="font-size:0.74rem;color:var(--chalk-dim);">${escapeHtml(when)}</div>
    `;

    if (req.status === "pending") {
      const actions = document.createElement("div");
      actions.className = "request-actions";

      const acceptBtn = document.createElement("button");
      acceptBtn.type = "button";
      acceptBtn.className = "btn-accept";
      acceptBtn.textContent = "Accept";
      acceptBtn.addEventListener("click", async () => {
        acceptBtn.disabled = true;
        try {
          const res = await api(`/api/admin/purchase-requests/${req.id}/accept`, { method: "POST" });
          showAdminAlert(`Approved ${res.user_email}: +${res.credits_added} credits (now ${res.new_credits}).`, "ok");
          await loadDashboard();
        } catch (err) {
          showAdminAlert(err.message, "error");
          acceptBtn.disabled = false;
        }
      });

      const rejectBtn = document.createElement("button");
      rejectBtn.type = "button";
      rejectBtn.className = "btn-reject";
      rejectBtn.textContent = "Reject";
      rejectBtn.addEventListener("click", async () => {
        rejectBtn.disabled = true;
        try {
          await api(`/api/admin/purchase-requests/${req.id}/reject`, { method: "POST" });
          showAdminAlert(`Rejected request #${req.id}.`, "ok");
          await loadDashboard();
        } catch (err) {
          showAdminAlert(err.message, "error");
          rejectBtn.disabled = false;
        }
      });

      actions.appendChild(acceptBtn);
      actions.appendChild(rejectBtn);
      card.appendChild(actions);
    }

    grid.appendChild(card);
  });
}

function renderUsers(users) {
  const tbody = document.getElementById("adminUsersBody");
  tbody.innerHTML = "";
  users.forEach(u => {
    const tr = document.createElement("tr");
    tr.style.cursor = "pointer";
    tr.innerHTML = `
      <td>${escapeHtml(u.email)}</td>
      <td>${escapeHtml(u.name || "")}</td>
      <td>${u.credits}</td>
    `;
    tr.addEventListener("click", () => {
      document.getElementById("adjustEmail").value = u.email;
    });
    tbody.appendChild(tr);
  });
}

function renderQrPreview(url) {
  const wrap = document.getElementById("adminQrPreview");
  if (url) {
    wrap.innerHTML = `<img src="${escapeHtml(url)}" alt="Current GCash QR" class="gcash-qr-img">`;
  } else {
    wrap.innerHTML = `<p class="hero-note" style="margin:0;">No GCash QR uploaded yet.</p>`;
  }
}

document.getElementById("adminLoginForm").addEventListener("submit", async e => {
  e.preventDefault();
  const errBox = document.getElementById("adminLoginError");
  errBox.classList.add("hidden");
  const passcode = document.getElementById("adminPassInput").value;
  try {
    await api("/api/admin/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ passcode }),
    });
    document.getElementById("adminPassInput").value = "";
    setUnlocked(true);
    await loadDashboard();
  } catch (err) {
    errBox.textContent = err.message;
    errBox.classList.remove("hidden");
  }
});

document.getElementById("adminLogoutBtn").addEventListener("click", async () => {
  await api("/api/admin/logout", { method: "POST" });
  setUnlocked(false);
  showAdminAlert("");
});

document.getElementById("refreshAdminBtn").addEventListener("click", async () => {
  showAdminAlert("");
  await loadDashboard();
});

document.getElementById("adjustCreditsForm").addEventListener("submit", async e => {
  e.preventDefault();
  const email = document.getElementById("adjustEmail").value.trim();
  const mode = document.getElementById("adjustMode").value;
  const amount = parseInt(document.getElementById("adjustAmount").value, 10);
  const note = document.getElementById("adjustNote").value.trim();

  try {
    const res = await api("/api/admin/credits", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, mode, amount, note: note || null }),
    });
    showAdminAlert(`Updated ${res.email}: now ${res.credits} credits.`, "ok");
    document.getElementById("adjustNote").value = "";
    await loadDashboard();
  } catch (err) {
    showAdminAlert(err.message, "error");
  }
});

document.getElementById("qrUploadForm").addEventListener("submit", async e => {
  e.preventDefault();
  const fileInput = document.getElementById("qrFileInput");
  if (!fileInput.files.length) return;

  const formData = new FormData();
  formData.append("file", fileInput.files[0]);

  try {
    const res = await fetch("/api/admin/gcash-qr", {
      method: "POST",
      credentials: "include",
      body: formData,
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(err.detail || "Upload failed");
    }
    const data = await res.json();
    renderQrPreview(data.gcash_qr_url);
    fileInput.value = "";
    showAdminAlert("GCash QR code updated and saved to database.", "ok");
  } catch (err) {
    showAdminAlert(err.message, "error");
  }
});

initAdmin();
