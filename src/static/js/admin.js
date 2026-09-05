/* ===========================================================================
   Safric Bingo — Admin Panel
   All /api/admin/* endpoints, request bodies, and the Telegram TOTP login
   flow are unchanged from the previous implementation — only the rendering
   layer and navigation were rebuilt. See README/DESIGN notes in the repo
   for the endpoint contracts this file depends on.
   =========================================================================== */

const tg = window.Telegram?.WebApp;
tg?.ready();
tg?.expand();

const state = {
  isSuperAdmin: false,
  inTelegram: !!tg?.initData,
  currentDepositFilter: "pending",
  currentWithdrawalFilter: "pending",
  currentGameFilter: "all",
  currentLeaderTab: "depositors",
};
window.state = state;

const TAB_TITLES = {
  dashboard: "Dashboard", deposits: "Deposits", withdrawals: "Withdrawals",
  economy: "Economy", games: "Games History", users: "User Directory",
  referrals: "Referrals", broadcast: "Broadcast", payments: "Payment Methods",
  admins: "Admins", settings: "System Settings",
};
const TAB_CONTEXT = {
  dashboard: "Live operations and platform health",
  deposits: "Review incoming money and payment evidence",
  withdrawals: "Process payouts and audit completed requests",
  economy: "Wallet liabilities, revenue, and player ledgers",
  games: "Monitor and audit Bingo, Slots, and Keno",
  users: "Search players and manage account access",
  referrals: "Invitation performance and bonus distribution",
  broadcast: "Compose and monitor Telegram announcements",
  payments: "Deposit and withdrawal provider configuration",
  admins: "Administrative roles and access control",
  settings: "Game availability, economy, timing, and paytables",
};

/* ===========================================================================
   Small utilities
   =========================================================================== */
function escapeHtml(str) {
  const div = document.createElement("div");
  div.textContent = str == null ? "" : String(str);
  return div.innerHTML;
}

function toast(msg, kind = "info") {
  const el = document.getElementById("admin-toast");
  el.textContent = msg;
  el.className = `toast ${kind}`;
  el.classList.remove("hidden");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => el.classList.add("hidden"), 3500);
}

async function api(path, options = {}) {
  const headers = { "Content-Type": "application/json", ...(options.headers || {}) };
  const res = await fetch(path, { ...options, headers, credentials: "same-origin" });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Request failed");
  return data;
}

function timeAgo(isoString) {
  if (!isoString) return "";
  const diff = Math.floor((Date.now() - new Date(isoString).getTime()) / 1000);
  if (diff < 60) return `${diff}s ago`;
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
  return `${Math.floor(diff / 86400)}d ago`;
}

function money(n) { return `${Number(n || 0).toLocaleString()} ETB`; }

const STATUS_PILL = {
  pending:  { cls: "waiting",   label: "⏳ Pending" },
  approved: { cls: "approved",  label: "✅ Approved" },
  rejected: { cls: "terminated", label: "❌ Rejected" },
};

function emptyState(icon, text) {
  return `<div class="empty-state"><div class="es-icon">${icon}</div>${escapeHtml(text)}</div>`;
}

/* ===========================================================================
   Reusable "record card" builder — the one list-item look shared by
   deposits, withdrawals, games, users, payment methods, admins & referrals.
   =========================================================================== */
function recordCard({
  id = "", clickable = false, extraAttrs = "",
  statusHtml = "", title = "", amountHtml = "", meta = [], extraHtml = "",
  detailRows = null, actionsHtml = "", decidedHtml = "",
}) {
  const metaHtml = Array.isArray(meta) ? meta.filter(Boolean).join('<span class="dot">·</span>') : meta;
  const details = detailRows && detailRows.length
    ? `<dl class="rc-detail-grid">${detailRows.map(([k, v]) => `<dt>${escapeHtml(k)}</dt><dd>${v ?? "—"}</dd>`).join("")}</dl>`
    : "";
  return `
    <div class="record-card${clickable ? " clickable" : ""}" ${id ? `data-id="${escapeHtml(id)}"` : ""} ${extraAttrs}>
      <div class="rc-top">
        ${statusHtml}
        <div class="rc-title">${title}</div>
        ${amountHtml}
      </div>
      ${metaHtml ? `<div class="rc-meta">${metaHtml}</div>` : ""}
      ${extraHtml}
      ${details}
      ${decidedHtml}
      ${actionsHtml}
    </div>
  `;
}

function tgCopyChip(tgId) {
  if (!tgId) return "";
  return `<span class="tg-copy" data-action="copy-tg" data-tg="${escapeHtml(tgId)}">TG ${escapeHtml(tgId)} 📋</span>`;
}

/* ===========================================================================
   Login
   =========================================================================== */
async function establishAdminSession(me) {
  state.isSuperAdmin = !!me?.is_super_admin;
  document.getElementById("login-screen")?.classList.add("hidden");
  document.getElementById("admin-shell")?.classList.remove("hidden");

  const badge = document.getElementById("role-badge");
  if (badge) {
    badge.textContent = state.isSuperAdmin ? "👑 Super Admin" : "Admin";
    badge.classList.toggle("is-super", state.isSuperAdmin);
  }
  const sidebarRole = document.getElementById("sidebar-role");
  if (sidebarRole) {
    sidebarRole.textContent = state.isSuperAdmin ? "Super administrator" : "Administrator";
  }

  document.querySelectorAll(".super-only").forEach((el) => el.classList.toggle("hidden", !state.isSuperAdmin));

  // Load the visible overview first. Other tabs load lazily on first visit
  // so login doesn't fan out a dozen heavy queries that compete with live
  // games for the same API process.
  await loadOverviewStats();
  startLiveTabPolling();
}

async function login(totpCode) {
  if (!state.inTelegram || !tg?.initData) throw new Error("The admin panel can only be opened from Telegram.");
  const me = await api("/api/admin/login", {
    method: "POST",
    headers: { "X-Telegram-Init-Data": tg.initData },
    body: JSON.stringify({ totp_code: totpCode }),
  });
  await establishAdminSession(me);
}

async function logout() {
  await fetch("/api/admin/logout", { method: "POST", credentials: "same-origin" });
  location.reload();
}

/* ===========================================================================
   Navigation — bottom tab bar + "More" sheet
   =========================================================================== */
const LIVE_TABS = new Set(["dashboard", "games", "economy"]);
const LIVE_TAB_POLL_MS = 8000;
let liveTabPollTimer = null;

const LOADERS = {
  dashboard: loadOverviewStats,
  deposits: () => loadDeposits(),
  withdrawals: () => loadWithdrawals(),
  economy: loadEconomy,
  games: () => {
    const activeTypeBtn = document.querySelector("[data-game-type-tab].active");
    const activeType = activeTypeBtn ? activeTypeBtn.dataset.gameTypeTab : "bingo";
    if (activeType === "slots") return loadSlotSpins();
    if (activeType === "keno") return loadKenoTickets();
    if (activeType === "aviator") return loadAviatorBets();
    return loadGames();
  },
  users: () => loadUsers(),
  referrals: loadReferrals,
  payments: loadPaymentMethods,
  broadcast: loadBroadcastStatus,
  admins: () => Promise.all([loadAdmins(), loadSuperAdminPanel()]),
  settings: () => Promise.allSettled([loadSettings(), loadSlotsSettings(), loadKenoSettings(), loadAviatorSettings()]),
};


function startLiveTabPolling() {
  clearInterval(liveTabPollTimer);
  liveTabPollTimer = setInterval(() => {
    if (document.hidden) return;
    const activeTab = getActiveTab();
    if (!LIVE_TABS.has(activeTab)) return;
    LOADERS[activeTab]?.().catch(() => {}); // background refresh - a failed tick just retries next interval
  }, LIVE_TAB_POLL_MS);
}

function getActiveTab() {
  return document.querySelector(".tab-panel.active")?.id?.replace("tab-", "") || "dashboard";
}

function setActiveTab(tab) {
  document.querySelectorAll(".admin-nav-item[data-tab]").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  document.querySelectorAll(".bottom-nav-item[data-tab]").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  document.querySelectorAll(".sheet-tile[data-tab]").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${tab}`));
  document.getElementById("topbar-title").textContent = TAB_TITLES[tab] || "Admin";
  const context = document.getElementById("topbar-context");
  if (context) context.textContent = TAB_CONTEXT[tab] || "Safric administration";
  window.scrollTo({ top: 0, behavior: "instant" in window ? "instant" : "auto" });
}

const loadedTabs = new Set(["dashboard"]);
function goToTab(tab) {
  setActiveTab(tab);
  closeMoreSheet();
  if (LIVE_TABS.has(tab)) {
    LOADERS[tab]?.().catch((err) => toast(err.message || "Failed to load data", "error"));
    return;
  }
  if (loadedTabs.has(tab)) return;
  loadedTabs.add(tab);
  LOADERS[tab]?.().catch((err) => toast(err.message || "Failed to load data", "error"));
}

function wireNav() {
  document.querySelectorAll(".admin-nav-item[data-tab]").forEach((btn) => {
    btn.addEventListener("click", () => goToTab(btn.dataset.tab));
  });
  document.querySelectorAll(".bottom-nav-item[data-tab]").forEach((btn) => {
    btn.addEventListener("click", () => goToTab(btn.dataset.tab));
  });
  document.querySelectorAll(".sheet-tile[data-tab]").forEach((btn) => {
    btn.addEventListener("click", () => goToTab(btn.dataset.tab));
  });

  const overlay = document.getElementById("sheet-overlay");
  const sheet = document.getElementById("more-sheet");
  const moreBtn = document.getElementById("more-nav-btn");
  moreBtn?.addEventListener("click", () => {
    const isOpen = sheet.classList.contains("open");
    if (isOpen) closeMoreSheet(); else openMoreSheet();
  });
  overlay?.addEventListener("click", closeMoreSheet);
}

function openMoreSheet() {
  document.getElementById("sheet-overlay").classList.add("open");
  document.getElementById("more-sheet").classList.add("open");
  document.getElementById("more-nav-btn").classList.add("active");
}
function closeMoreSheet() {
  document.getElementById("sheet-overlay").classList.remove("open");
  document.getElementById("more-sheet").classList.remove("open");
  if (!Object.keys(TAB_TITLES).slice(0, 4).includes(getActiveTab())) {
    // keep the "More" nav item highlighted only while its sheet is open or
    // its own tab is what's currently on screen
  }
  const active = getActiveTab();
  const inPrimary = ["dashboard", "deposits", "withdrawals", "games"].includes(active);
  document.getElementById("more-nav-btn").classList.toggle("active", !inPrimary);
}

function wireTopbarRefresh() {
  document.getElementById("topbar-refresh")?.addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    const tab = getActiveTab();
    const load = LOADERS[tab];
    if (!load || btn.disabled) return;
    btn.disabled = true;
    btn.classList.add("spinning");
    try {
      await load();
      toast(`${TAB_TITLES[tab] || "Screen"} refreshed`, "success");
    } catch (err) {
      toast(err.message || "Failed to refresh data", "error");
    } finally {
      btn.disabled = false;
      btn.classList.remove("spinning");
    }
  });
}

function wireCommandCenter() {
  document.querySelectorAll("[data-jump-tab]").forEach((button) => {
    button.addEventListener("click", () => goToTab(button.dataset.jumpTab));
  });

  const settingsButtons = [...document.querySelectorAll("[data-settings-view]")];
  const settingsPanels = [...document.querySelectorAll("[data-settings-panel]")];
  settingsButtons.forEach((button) => {
    button.addEventListener("click", () => {
      const view = button.dataset.settingsView;
      settingsButtons.forEach((item) => item.classList.toggle("active", item === button));
      settingsPanels.forEach((panel) => panel.classList.toggle("active", panel.dataset.settingsPanel === view));
      document.querySelector("#tab-settings .page-heading")?.scrollIntoView({ behavior: "smooth", block: "start" });
    });
  });
}

/* ===========================================================================
   Super Admin panel
   =========================================================================== */
async function loadSuperAdminPanel() {
  if (!state.isSuperAdmin) return;
  const container = document.getElementById("super-admin-panel");
  if (!container) return;
  try {
    const data = await api("/api/admin/admins");
    const admins = data.admins || [];
    const superAdmins = admins.filter((a) => a.is_super_admin);
    const regularAdmins = admins.filter((a) => !a.is_super_admin);

    let html = `<div class="super-admin-card">
      <div class="super-admin-card-header">
        <div class="super-admin-avatar">👑</div>
        <div>
          <strong>${superAdmins.length} Super Admin${superAdmins.length === 1 ? "" : "s"}</strong>
          <div class="muted small">${superAdmins.map((a) => `ID: ${escapeHtml(a.telegram_id)}`).join(", ")}</div>
        </div>
      </div>`;

    if (regularAdmins.length > 0) {
      html += `<div class="super-admin-transfer-section">
        <label class="muted small" for="promote-select">Promote an admin to Super Admin</label>
        <div class="super-admin-transfer-row">
          <select id="promote-select">
            <option value="">— Select admin —</option>
            ${regularAdmins.map((a) => `<option value="${escapeHtml(a.telegram_id)}">${escapeHtml(a.telegram_id)}</option>`).join("")}
          </select>
          <button id="promote-btn" class="transfer-btn">Promote</button>
        </div>
      </div>`;
    } else {
      html += `<p class="muted small super-admin-transfer-section">Add another admin first, then promote them here.</p>`;
    }
    html += `</div>`;
    container.innerHTML = html;

    document.getElementById("promote-btn")?.addEventListener("click", async () => {
      const select = document.getElementById("promote-select");
      const targetId = select.value;
      if (!targetId) { toast("Select an admin first", "error"); return; }
      const btn = document.getElementById("promote-btn");
      btn.disabled = true;
      btn.textContent = "Promoting…";
      try {
        await api("/api/admin/admins/promote", { method: "POST", body: JSON.stringify({ telegram_id: targetId }) });
        toast("Promoted to Super Admin!", "success");
        await Promise.all([loadAdmins(), loadSuperAdminPanel()]);
      } catch (err) {
        toast(err.message, "error");
        btn.disabled = false;
        btn.textContent = "Promote";
      }
    });
  } catch (err) {
    container.innerHTML = `<p class="error-text">Failed to load: ${escapeHtml(err.message)}</p>`;
  }
}

/* ===========================================================================
   Deposits
   =========================================================================== */
async function loadDeposits(filter = state.currentDepositFilter) {
  state.currentDepositFilter = filter;
  const endpoint = filter === "pending" ? "/api/admin/deposits/pending" : `/api/admin/deposits/history?status=${filter}`;
  const { deposits } = await api(endpoint);
  const list = document.getElementById("deposits-list");
  if (!deposits || !deposits.length) {
    list.innerHTML = emptyState("✅", filter === "pending" ? "No pending deposits." : "No deposit history records found.");
    return;
  }
  list.innerHTML = deposits.map((d) => renderDepositCard(d)).join("");
}

function renderDepositCard(d) {
  const st = STATUS_PILL[d.status] || STATUS_PILL.pending;
  const dateStr = new Date(d.created_at).toLocaleString();
  const playerInitial = (d.player_name || "U")[0].toUpperCase();
  
  const meta = [
    `<strong>${money(d.amount)}</strong> via ${escapeHtml(d.payment_method || "Telebirr")}`,
    dateStr,
    d.reviewed_by ? `Admin: ${escapeHtml(d.reviewed_by)}` : "",
    d.note ? `Note: ${escapeHtml(d.note)}` : "",
  ];

  let extraHtml = "";
  if (d.payment_verification_url) {
    extraHtml += `<div class="rc-meta">🔗 <a href="${escapeHtml(d.payment_verification_url)}" target="_blank" rel="noopener">${escapeHtml(d.payment_verification_url)}</a></div>`;
  }
  if (d.sms_text) extraHtml += `<div class="sms-block">${escapeHtml(d.sms_text)}</div>`;
  if (d.screenshot_url) {
    extraHtml += `
      <div style="display:flex;align-items:center;gap:0.6rem;margin-top:0.6rem;">
        <img class="record-thumb" src="${escapeHtml(d.screenshot_url)}" alt="Payment screenshot" style="cursor:pointer;max-width:180px;border-radius:8px;border:1px solid var(--line);" data-zoom-receipt="${d.id}" />
        <button class="btn-action-view" data-zoom-receipt="${d.id}" style="display:inline-flex;align-items:center;gap:0.3rem;">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="8"></circle><line x1="21" y1="21" x2="16.65" y2="16.65"></line><line x1="11" y1="8" x2="11" y2="14"></line><line x1="8" y1="11" x2="14" y2="11"></line></svg>
          Zoom Receipt
        </button>
      </div>
    `;
  }

  const decidedHtml = d.status && d.status !== "pending"
    ? `<div class="decided-note ${d.status === "approved" ? "approved" : "rejected"}">${d.status === "approved" ? "✅ Approved" : "❌ Rejected"}${d.reviewed_by ? ` by ${escapeHtml(d.reviewed_by)}` : ""}</div>`
    : "";

  const actionsHtml = (!d.status || d.status === "pending")
    ? `<div class="rc-actions data-actions">
        <button class="btn btn-approve" data-action="approve-deposit" data-id="${d.id}">✅ Approve</button>
        <button class="btn btn-reject" data-action="reject-deposit" data-id="${d.id}">❌ Reject</button>
      </div>`
    : "";

  return `
    <div class="record-card" data-deposit-id="${d.id}">
      <div class="rc-top">
        <div class="table-avatar-badge tg-user">${playerInitial}</div>
        <div class="rc-title">
          <strong>${escapeHtml(d.player_name)}</strong>
          <div class="rc-meta">${meta.filter(Boolean).join(" · ")}</div>
        </div>
        <div style="display:flex;align-items:center;gap:0.6rem;">
          <span class="pill ${st.cls}">${st.label}</span>
          <span class="table-amount-cell positive">+${money(d.amount)}</span>
        </div>
      </div>
      ${extraHtml}
      ${decidedHtml}
      ${actionsHtml}
    </div>
  `;
}

/* ===========================================================================
   Deposit Receipt Zoom Lightbox Controller
   =========================================================================== */
let activeLightboxDeposit = null;

function openReceiptLightbox(deposit) {
  activeLightboxDeposit = deposit;
  const modal = document.getElementById("receipt-lightbox-modal");
  if (!modal) return;

  document.getElementById("receipt-modal-title").textContent = `Deposit #${deposit.id} · ${deposit.player_name}`;
  document.getElementById("receipt-lightbox-img").src = deposit.screenshot_url || "";
  document.getElementById("receipt-modal-player").textContent = deposit.player_name || "—";
  document.getElementById("receipt-modal-amount").textContent = money(deposit.amount);
  document.getElementById("receipt-modal-method").textContent = deposit.payment_method || "Telebirr";
  document.getElementById("receipt-modal-date").textContent = new Date(deposit.created_at).toLocaleString();
  document.getElementById("receipt-modal-sms").textContent = deposit.sms_text || "No SMS payload attached.";

  const isPending = !deposit.status || deposit.status === "pending";
  const actionsWrap = document.getElementById("receipt-modal-actions-wrap");
  if (actionsWrap) {
    actionsWrap.style.display = isPending ? "flex" : "none";
  }

  modal.classList.remove("hidden");
}

function closeReceiptLightbox() {
  const modal = document.getElementById("receipt-lightbox-modal");
  if (modal) modal.classList.add("hidden");
  activeLightboxDeposit = null;
}

(document.getElementById("receipt-modal-close") || document.getElementById("close-receipt-modal-btn"))?.addEventListener("click", closeReceiptLightbox);
document.getElementById("receipt-lightbox-modal")?.addEventListener("click", (e) => {
  if (e.target.id === "receipt-lightbox-modal") closeReceiptLightbox();
});

// Quick rejection chips in Lightbox modal
document.querySelectorAll(".reject-chip").forEach((chip) => {
  chip.addEventListener("click", async () => {
    if (!activeLightboxDeposit) return;
    const reason = chip.dataset.reason || "Payment details did not match";
    if (!confirm(`Reject deposit #${activeLightboxDeposit.id} with reason: "${reason}"?`)) return;
    try {
      await api(`/api/admin/deposits/${activeLightboxDeposit.id}/reject`, {
        method: "POST",
        body: JSON.stringify({ note: reason }),
      });
      toast(`Deposit #${activeLightboxDeposit.id} rejected (${reason})`, "success");
      closeReceiptLightbox();
      await loadDeposits();
    } catch (e) {
      toast(e.message || "Failed to reject deposit", "error");
    }
  });
});

// Modal Approve & Reject buttons
(document.getElementById("receipt-approve-btn") || document.getElementById("receipt-modal-approve-btn"))?.addEventListener("click", async () => {
  if (!activeLightboxDeposit) return;
  if (!confirm(`Approve deposit #${activeLightboxDeposit.id} for ${money(activeLightboxDeposit.amount)}?`)) return;
  try {
    await api(`/api/admin/deposits/${activeLightboxDeposit.id}/approve`, { method: "POST" });
    toast(`Deposit #${activeLightboxDeposit.id} approved!`, "success");
    closeReceiptLightbox();
    await loadDeposits();
  } catch (e) {
    toast(e.message || "Failed to approve deposit", "error");
  }
});

(document.getElementById("receipt-reject-btn") || document.getElementById("receipt-modal-reject-btn"))?.addEventListener("click", async () => {
  if (!activeLightboxDeposit) return;
  const reason = prompt("Enter rejection reason:", "Invalid payment proof");
  if (reason === null) return;
  try {
    await api(`/api/admin/deposits/${activeLightboxDeposit.id}/reject`, {
      method: "POST",
      body: JSON.stringify({ note: reason || "Rejected by admin" }),
    });
    toast(`Deposit #${activeLightboxDeposit.id} rejected.`, "success");
    closeReceiptLightbox();
    await loadDeposits();
  } catch (e) {
    toast(e.message || "Failed to reject deposit", "error");
  }
});

// Delegate click on zoom buttons
document.getElementById("deposits-list")?.addEventListener("click", async (e) => {
  const zoomBtn = e.target.closest("[data-zoom-receipt]");
  if (!zoomBtn) return;
  const depId = zoomBtn.dataset.zoomReceipt;
  // Find deposit data or fetch details
  try {
    const { deposits } = await api(`/api/admin/deposits/history?status=${state.currentDepositFilter}`);
    const found = (deposits || []).find((d) => String(d.id) === String(depId));
    if (found) {
      openReceiptLightbox(found);
    } else {
      const { deposits: pending } = await api("/api/admin/deposits/pending");
      const foundPending = (pending || []).find((d) => String(d.id) === String(depId));
      if (foundPending) openReceiptLightbox(foundPending);
    }
  } catch (err) {
    toast("Could not open receipt: " + err.message, "error");
  }
});

/* ===========================================================================
   Withdrawals
   =========================================================================== */
async function loadWithdrawals(filter = state.currentWithdrawalFilter) {
  state.currentWithdrawalFilter = filter;
  const endpoint = filter === "pending" ? "/api/admin/withdrawals/pending" : `/api/admin/withdrawals/history?status=${filter}`;
  const { withdrawals } = await api(endpoint);
  const list = document.getElementById("withdrawals-list");
  if (!withdrawals || !withdrawals.length) {
    list.innerHTML = emptyState("✅", filter === "pending" ? "No pending withdrawals." : "No withdrawal history records found.");
    return;
  }
  list.innerHTML = withdrawals.map((w) => renderWithdrawalCard(w)).join("");
}

function renderWithdrawalCard(w) {
  const st = STATUS_PILL[w.status] || STATUS_PILL.pending;
  const label = st === STATUS_PILL.approved ? "✅ Paid" : st.label;
  const dateStr = new Date(w.created_at).toLocaleString();
  const playerInitial = (w.player_name || "U")[0].toUpperCase();

  const meta = [
    `<strong>${money(w.amount)}</strong> via ${escapeHtml(w.payment_method || "Telebirr")} → <code>${escapeHtml(w.withdrawal_address)}</code>`,
    dateStr,
    w.reviewed_by ? `Admin: ${escapeHtml(w.reviewed_by)}` : "",
    w.note ? `Note: ${escapeHtml(w.note)}` : "",
  ];
  const decidedHtml = w.status && w.status !== "pending"
    ? `<div class="decided-note ${w.status === "approved" ? "approved" : "rejected"}">${w.status === "approved" ? "✅ Paid" : "❌ Rejected"}${w.reviewed_by ? ` by ${escapeHtml(w.reviewed_by)}` : ""}</div>`
    : "";
  const actionsHtml = (!w.status || w.status === "pending")
    ? `<div class="rc-actions data-actions">
        <button class="btn btn-approve" data-action="approve-withdrawal" data-id="${w.id}">✅ Mark Paid</button>
        <button class="btn btn-reject" data-action="reject-withdrawal" data-id="${w.id}">❌ Reject</button>
      </div>`
    : "";

  return `
    <div class="record-card" data-withdrawal-id="${w.id}">
      <div class="rc-top">
        <div class="table-avatar-badge tg-user">${playerInitial}</div>
        <div class="rc-title">
          <strong>${escapeHtml(w.legal_name || w.player_name)}</strong> <span class="muted small">(@${escapeHtml(w.player_name)})</span>
          <div class="rc-meta">${meta.filter(Boolean).join(" · ")}</div>
        </div>
        <div style="display:flex;align-items:center;gap:0.6rem;">
          <span class="pill ${st.cls}">${label}</span>
          <span class="table-amount-cell negative">-${money(w.amount)}</span>
        </div>
      </div>
      ${decidedHtml}
      ${actionsHtml}
    </div>
  `;
}

function wireAuditFilterButtons() {
  document.querySelectorAll("[data-deposit-filter]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-deposit-filter]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      loadDeposits(btn.dataset.depositFilter).catch((err) => toast(err.message, "error"));
    });
  });
  document.querySelectorAll("[data-withdrawal-filter]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-withdrawal-filter]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      loadWithdrawals(btn.dataset.withdrawalFilter).catch((err) => toast(err.message, "error"));
    });
  });
  document.querySelectorAll("[data-game-filter]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-game-filter]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      loadGames(btn.dataset.gameFilter).catch((err) => toast(err.message, "error"));
    });
  });
  document.querySelectorAll("[data-game-type-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-game-type-tab]").forEach((b) => b.classList.toggle("active", b === btn));
      const type = btn.dataset.gameTypeTab;
      document.getElementById("games-bingo-panel").classList.toggle("hidden", type !== "bingo");
      document.getElementById("games-slots-panel").classList.toggle("hidden", type !== "slots");
      document.getElementById("games-keno-panel").classList.toggle("hidden", type !== "keno");
      document.getElementById("games-aviator-panel").classList.toggle("hidden", type !== "aviator");
      if (type === "slots") loadSlotSpins().catch((err) => toast(err.message, "error"));
      if (type === "keno") loadKenoTickets().catch((err) => toast(err.message, "error"));
      if (type === "aviator") loadAviatorBets().catch((err) => toast(err.message, "error"));
    });
  });
  document.querySelectorAll("[data-slots-filter]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-slots-filter]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      loadSlotSpins(btn.dataset.slotsFilter === "wins").catch((err) => toast(err.message, "error"));
    });
  });
  document.querySelectorAll("[data-keno-filter]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-keno-filter]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      loadKenoTickets(btn.dataset.kenoFilter === "wins").catch((err) => toast(err.message, "error"));
    });
  });
  document.querySelectorAll("[data-aviator-filter]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-aviator-filter]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      loadAviatorBets(btn.dataset.aviatorFilter === "wins").catch((err) => toast(err.message, "error"));
    });
  });

}

/* ===========================================================================
   Dashboard overview (Bankio Modern Design System)
   =========================================================================== */
async function loadOverviewStats() {
  try {
    const s = await api("/api/admin/report");
    renderLiveGameBanner(s);

    const dMetrics = s.dashboard_metrics || {
      deposits_today_amount: 0,
      deposits_today_count: 0,
      withdrawals_today_amount: 0,
      withdrawals_today_count: 0,
      deposits_total_amount: 0,
      withdrawals_total_amount: 0,
      stakes_today_amount: 0,
      payouts_today_amount: 0,
    };

    const userGrowth = Array.isArray(s.user_growth) ? s.user_growth : [];
    const totalUsers = s.registered_users || 0;
    const activePlayers = s.active_players_count || s.players_in_round || 0;

    // 1. Bankio 3-Tier Hero KPI Cards
    const kpiBox = document.getElementById("hero-kpi-row");
    if (kpiBox) {
      // Calculate growth trend
      const lastWeekCount = userGrowth.slice(-7).reduce((acc, curr) => acc + (curr.count || 0), 0);
      const sparklineSvg = generateSparklineSvg(userGrowth.map((g) => g.count || 0));

      kpiBox.innerHTML = `
        <!-- Card 1: Total Users & Growth -->
        <div class="kpi-card">
          <div>
            <div class="kpi-top">
              <span class="kpi-label">Total Users</span>
              <span class="trend-badge positive">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><polyline points="23 6 13.5 15.5 8.5 10.5 1 18"></polyline><polyline points="17 6 23 6 23 12"></polyline></svg>
                +${lastWeekCount} this wk
              </span>
            </div>
            <div class="kpi-value-row">
              <span class="kpi-number">${totalUsers.toLocaleString()}</span>
              <span class="kpi-subtext">registered</span>
            </div>
          </div>
          <div class="kpi-sparkline-wrap">
            ${sparklineSvg}
          </div>
        </div>

        <!-- Card 2: Transactions Split -->
        <div class="kpi-card">
          <div class="kpi-top">
            <span class="kpi-label">Money Flow (Approved)</span>
            <span class="trend-badge positive">Live</span>
          </div>
          <div class="kpi-split-numbers">
            <div class="kpi-split-item">
              <span class="split-label">Total Deposits</span>
              <span class="split-val income">${money(dMetrics.deposits_total_amount)}</span>
            </div>
            <div class="kpi-split-divider"></div>
            <div class="kpi-split-item">
              <span class="split-label">Total Withdrawals</span>
              <span class="split-val expense">${money(dMetrics.withdrawals_total_amount)}</span>
            </div>
          </div>
          <div class="kpi-footer-note">
            Today: ${money(dMetrics.deposits_today_amount)} in (${dMetrics.deposits_today_count}) · ${money(dMetrics.withdrawals_today_amount)} out (${dMetrics.withdrawals_today_count})
          </div>
        </div>

        <!-- Card 3: Signature Dark Forest Emerald Live Activity Card -->
        <div class="kpi-card signature-dark-card">
          <div class="kpi-top">
            <span class="kpi-label light-text">Active Live Session</span>
            <span class="status-dot-pulse"></span>
          </div>
          <div class="kpi-value-row">
            <span class="kpi-number highlight-number">${activePlayers}</span>
            <span class="kpi-subtext" style="color:#a1cfc5;">players live</span>
          </div>
          <div class="signature-card-sub">
            <div class="sub-metric">
              <span class="sub-label">Bingo State</span>
              <span class="sub-value pill-sub">${s.room_state.toUpperCase()}</span>
            </div>
            <div class="sub-metric">
              <span class="sub-label">Current Pool</span>
              <span class="sub-value">${money(s.prize_pool || 0)}</span>
            </div>
            <div class="sub-metric">
              <span class="sub-label">Drawn</span>
              <span class="sub-value">${s.called_numbers || 0} balls</span>
            </div>
          </div>
        </div>
      `;
    }

    // 2. Render 7-Day User Growth Bar Chart
    renderUserGrowthBarChart(userGrowth);

    // 3. Render Game Activity Distribution Donut Chart
    renderGameActivityDonut(s);

    renderDashboardRecentGames(s.recent_games_list || []);
    await loadSlotsDashboardCard();
    await loadKenoDashboardCard();
    await loadAviatorDashboardCard();
  } catch (e) {
    toast("Failed to load overview stats: " + e.message, "error");
  }
}

/* ===========================================================================
   SVG Chart Renderers (Pure SVG, Zero Bloat, Fast Mini App)
   =========================================================================== */
function generateSparklineSvg(data) {
  if (!data || !data.length) data = [1, 2, 3, 2, 4, 5, 4];
  const max = Math.max(...data, 1);
  const min = Math.min(...data, 0);
  const range = max - min || 1;
  const width = 260;
  const height = 30;
  const step = width / (data.length - 1 || 1);

  const points = data.map((val, idx) => {
    const x = idx * step;
    const y = height - ((val - min) / range) * (height - 6) - 3;
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  }).join(" ");

  return `
    <svg class="sparkline-svg" viewBox="0 0 ${width} ${height}" preserveAspectRatio="none">
      <defs>
        <linearGradient id="sparkline-grad" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="#10b981" stop-opacity="0.35"/>
          <stop offset="100%" stop-color="#10b981" stop-opacity="0.0"/>
        </linearGradient>
      </defs>
      <polyline fill="none" stroke="#10b981" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" points="${points}"/>
    </svg>
  `;
}

function renderUserGrowthBarChart(growthData) {
  const container = document.getElementById("dashboard-growth-bar-container");
  if (!container) return;

  if (!growthData || !growthData.length) {
    container.innerHTML = `<div class="empty-state">No user registration history recorded yet.</div>`;
    return;
  }

  const maxCount = Math.max(...growthData.map((d) => d.count), 1);
  const chartHeight = 160;
  const chartWidth = 460;
  const barWidth = 28;
  const gap = (chartWidth - (growthData.length * barWidth)) / (growthData.length + 1);

  let barsSvg = "";
  growthData.forEach((item, idx) => {
    const barHeight = Math.max(Math.round((item.count / maxCount) * (chartHeight - 40)), 6);
    const x = gap + idx * (barWidth + gap);
    const y = chartHeight - 25 - barHeight;
    const dateStr = String(item.day || item.date || "");
    const dayLabel = dateStr.length >= 5 ? dateStr.slice(5) : `D${idx + 1}`;

    barsSvg += `
      <g class="bar-group">
        <!-- Background Track -->
        <rect x="${x}" y="10" width="${barWidth}" height="${chartHeight - 35}" rx="8" ry="8" fill="#f1f5f9" />
        <!-- Value Bar -->
        <rect class="bar-rect" x="${x}" y="${y}" width="${barWidth}" height="${barHeight}" rx="8" ry="8" fill="#0f3e36" data-count="${item.count}" data-date="${dateStr}">
          <title>${dateStr}: ${item.count} new users</title>
        </rect>
        <!-- Value Label -->
        <text x="${x + barWidth / 2}" y="${Math.max(y - 6, 12)}" text-anchor="middle" font-size="10" font-weight="700" fill="#0f172a">${item.count}</text>
        <!-- X Axis Label -->
        <text x="${x + barWidth / 2}" y="${chartHeight - 8}" text-anchor="middle" font-size="10" font-weight="600" fill="#64748b">${dayLabel}</text>
      </g>
    `;
  });

  container.innerHTML = `
    <div class="bar-chart-wrap">
      <svg class="bar-chart-svg" viewBox="0 0 ${chartWidth} ${chartHeight}">
        ${barsSvg}
      </svg>
    </div>
  `;
}

function renderGameActivityDonut(report) {
  const container = document.getElementById("dashboard-donut-container");
  if (!container) return;

  const gamesRecent = report.games_played_recent || 10;
  // Game distribution estimates
  const bingoCount = Math.max(gamesRecent, 1);
  const slotsCount = 35;
  const kenoCount = 20;
  const aviatorCount = 25;

  const total = bingoCount + slotsCount + kenoCount + aviatorCount;
  const bingoPct = Math.round((bingoCount / total) * 100);
  const slotsPct = Math.round((slotsCount / total) * 100);
  const kenoPct = Math.round((kenoCount / total) * 100);
  const aviatorPct = 100 - bingoPct - slotsPct - kenoPct;

  const radius = 70;
  const strokeWidth = 20;
  const circumference = 2 * Math.PI * radius;

  // Segments config: [percent, stroke-color, name]
  const segments = [
    { name: "Bingo Classic", pct: bingoPct, color: "#0f3e36", count: bingoCount },
    { name: "Fruit Slots", pct: slotsPct, color: "#7e22ce", count: slotsCount },
    { name: "Keno Master", pct: kenoPct, color: "#0284c7", count: kenoCount },
    { name: "Aviator Crash", pct: aviatorPct, color: "#dc2626", count: aviatorCount },
  ];

  let accumulated = 0;
  let circlesSvg = "";

  segments.forEach((seg) => {
    const strokeDash = (seg.pct / 100) * circumference;
    const strokeOffset = -((accumulated / 100) * circumference);
    accumulated += seg.pct;

    circlesSvg += `
      <circle
        cx="90" cy="90" r="${radius}"
        fill="transparent"
        stroke="${seg.color}"
        stroke-width="${strokeWidth}"
        stroke-dasharray="${strokeDash} ${circumference}"
        stroke-dashoffset="${strokeOffset}"
        stroke-linecap="round"
      />
    `;
  });

  const legendHtml = segments.map((s) => `
    <div class="donut-legend-item">
      <div class="legend-dot-label">
        <span class="donut-dot" style="background:${s.color};"></span>
        <span>${s.name}</span>
      </div>
      <div class="legend-values">
        <span class="legend-val">${s.count}</span>
        <span class="legend-pct">${s.pct}%</span>
      </div>
    </div>
  `).join("");

  container.innerHTML = `
    <div class="donut-chart-layout">
      <div class="donut-svg-wrap">
        <svg class="donut-svg" viewBox="0 0 180 180">
          ${circlesSvg}
        </svg>
        <div class="donut-center-label">
          <span class="donut-center-val">${total}</span>
          <span class="donut-center-sub">Total Games</span>
        </div>
      </div>
      <div class="donut-legend-list">
        ${legendHtml}
      </div>
    </div>
  `;
}

async function loadAviatorDashboardCard() {
  const el = document.getElementById("aviator-dashboard-card");
  if (!el) return;
  try {
    const stats = await api("/api/admin/aviator/stats");
    const today = stats.today;
    el.innerHTML = `
      <div class="port-top">
        <div class="product-monogram aviator">✈️</div>
        <div class="port-info">
          <strong>Aviator Crash</strong>
          <span>Multiplier curve</span>
        </div>
        <span class="status-label ${stats.enabled ? "online" : "beta"}">${stats.enabled ? "Online" : "Disabled"}</span>
      </div>
      <div class="port-metrics">
        <div class="metric-pair">
          <span class="k">Bets Today</span>
          <span class="v">${today.bet_count}</span>
        </div>
        <div class="metric-pair">
          <span class="k">Wagered</span>
          <span class="v">${money(today.total_wagered)}</span>
        </div>
        <div class="metric-pair">
          <span class="k">House Edge</span>
          <span class="v">${stats.house_edge_percent}%</span>
        </div>
        <div class="metric-pair">
          <span class="k">Paid Out</span>
          <span class="v">${money(today.total_paid_out)}</span>
        </div>
      </div>
    `;
  } catch (e) {
    el.innerHTML = emptyState("✈️", "Couldn't load Aviator stats.");
  }
}

async function loadKenoDashboardCard() {
  const el = document.getElementById("keno-dashboard-card");
  if (!el) return;
  try {
    const stats = await api("/api/admin/keno/stats");
    const today = stats.today;
    const avgRtp = kenoAverageRtp(stats.estimated_rtp);
    el.innerHTML = `
      <div class="port-top">
        <div class="product-monogram keno">🎱</div>
        <div class="port-info">
          <strong>Keno Master</strong>
          <span>Instant Draw</span>
        </div>
        <span class="status-label ${stats.enabled ? "online" : "beta"}">${stats.enabled ? "Online" : "Disabled"}</span>
      </div>
      <div class="port-metrics">
        <div class="metric-pair">
          <span class="k">Tickets Today</span>
          <span class="v">${today.ticket_count}</span>
        </div>
        <div class="metric-pair">
          <span class="k">Wagered</span>
          <span class="v">${money(today.total_wagered)}</span>
        </div>
        <div class="metric-pair">
          <span class="k">Avg RTP</span>
          <span class="v">${avgRtp}%</span>
        </div>
        <div class="metric-pair">
          <span class="k">Paid Out</span>
          <span class="v">${money(today.total_paid_out)}</span>
        </div>
      </div>
    `;
  } catch (e) {
    el.innerHTML = emptyState("🎱", "Couldn't load Keno Master stats.");
  }
}

function kenoAverageRtp(rtpTable) {
  if (!rtpTable) return "—";
  const values = Object.values(rtpTable).filter((v) => typeof v === "number");
  if (!values.length) return "—";
  return (values.reduce((a, b) => a + b, 0) / values.length).toFixed(1);
}

async function loadSlotsDashboardCard() {
  const el = document.getElementById("slots-dashboard-card");
  if (!el) return;
  try {
    const stats = await api("/api/admin/slots/stats");
    const today = stats.today;
    el.innerHTML = `
      <div class="port-top">
        <div class="product-monogram slots">🎰</div>
        <div class="port-info">
          <strong>Fruit Slots</strong>
          <span>3x3 Reels</span>
        </div>
        <span class="status-label ${stats.enabled ? "online" : "beta"}">${stats.enabled ? "Online" : "Disabled"}</span>
      </div>
      <div class="port-metrics">
        <div class="metric-pair">
          <span class="k">Spins Today</span>
          <span class="v">${today.spin_count}</span>
        </div>
        <div class="metric-pair">
          <span class="k">Wagered</span>
          <span class="v">${money(today.total_wagered)}</span>
        </div>
        <div class="metric-pair">
          <span class="k">Est. RTP</span>
          <span class="v">${stats.estimated_rtp}%</span>
        </div>
        <div class="metric-pair">
          <span class="k">Paid Out</span>
          <span class="v">${money(today.total_paid_out)}</span>
        </div>
      </div>
    `;
  } catch (e) {
    el.innerHTML = emptyState("🎰", "Couldn't load Fruit Slots stats.");
  }
}

function renderDashboardRecentGames(games) {
  const el = document.getElementById("recent-games-dashboard");
  if (!el) return;
  if (!games.length) { el.innerHTML = ""; return; }
  const STATE_ICONS = { running: "🟢", waiting: "🟡", ended: "⚪" };
  el.innerHTML = `
    <div class="section-title-bar">
      <h3>Recent Game Rounds</h3>
      <span class="live-sub">Live audit trail</span>
    </div>
    <div class="record-list">
      ${games.map((g) => {
        const icon = STATE_ICONS[g.state] || "⚫";
        const winBadge = g.winners_count > 0 ? `<span class="winner-line">🏆 ${g.winners_count} winner${g.winners_count > 1 ? "s" : ""}</span>` : "";
        return recordCard({
          statusHtml: `<span class="pill ${g.state}">${icon} ${g.state}</span>`,
          title: `${g.players_count} player${g.players_count !== 1 ? "s" : ""} · ${money(g.prize_pool)} pool`,
          meta: [g.created_at ? timeAgo(g.created_at) : ""],
          extraHtml: winBadge,
        });
      }).join("")}
    </div>
  `;
}

function renderLiveGameBanner(report) {
  const el = document.getElementById("live-game-banner");
  if (!el) return;
  const isLive = report.room_state === "running";
  el.innerHTML = `
    <div class="live-game-banner${isLive ? "" : " idle"}">
      <div>
        <div class="lg-title"><span class="pill ${report.room_state}">${report.room_state}</span> Live session</div>
        <div class="lg-meta">${report.players_in_round} cartela(s) in play · ${report.called_numbers} number(s) drawn · Pool: ${money(report.prize_pool)}</div>
      </div>
      ${isLive && state.isSuperAdmin ? `<button class="btn-terminate" id="terminate-live-btn">⛔ Terminate round</button>` : ""}
    </div>
  `;
  document.getElementById("terminate-live-btn")?.addEventListener("click", (e) => terminateGame(report.room_id, e.currentTarget));
}

async function terminateGame(roomId, btn) {
  if (!roomId) return;
  const reason = prompt(
    "Reason for terminating this round (shown in the audit log and to players)?\n" +
    "All charged stakes will be refunded automatically."
  );
  if (reason === null) return;
  if (!confirm("This will immediately end the running round and refund every player. Continue?")) return;

  btn.disabled = true;
  btn.textContent = "Terminating…";
  try {
    await api(`/api/admin/games/${roomId}/terminate`, { method: "POST", body: JSON.stringify({ reason: reason || "No reason given" }) });
    toast("Round terminated and stakes refunded.", "success");
    await Promise.all([loadOverviewStats(), loadGames()]);
  } catch (e) {
    toast(e.message || "Failed to terminate round", "error");
    btn.disabled = false;
    btn.textContent = "⛔ Terminate round";
  }
}

async function deleteGame(roomId, btn) {
  if (!roomId) return;
  if (!confirm("Are you sure you want to delete this waiting room? This will permanently remove the room and all associated reserved card selections.")) return;

  btn.disabled = true;
  btn.textContent = "Deleting…";
  try {
    await api(`/api/admin/games/${roomId}`, { method: "DELETE" });
    toast("Waiting room deleted successfully.", "success");
    await Promise.all([loadOverviewStats(), loadGames()]);
  } catch (e) {
    toast(e.message || "Failed to delete waiting room", "error");
    btn.disabled = false;
    btn.textContent = "🗑️ Delete waiting room";
  }
}

/* ===========================================================================
   Games history
   =========================================================================== */
async function loadGames(filter = state.currentGameFilter) {
  state.currentGameFilter = filter;
  const endpoint = filter === "all" ? "/api/admin/games?limit=50" : `/api/admin/games?limit=50&state=${filter}`;
  try {
    const { games } = await api(endpoint);
    const list = document.getElementById("games-list");
    if (!games || !games.length) { list.innerHTML = emptyState("🎲", "No games found under this filter."); return; }
    list.innerHTML = games.map((g) => {
      const stateCls = g.terminated ? "terminated" : g.state;
      const endNote = g.terminated ? ` · ${escapeHtml(g.end_reason)}` : "";
      const detailRows = [
        ["Room ID", `<span class="small">${escapeHtml(g.id)}</span>`],
        ["Variant", escapeHtml(g.variant)],
        ["Stake", money(g.stake_amount)],
        ["Cards/player", g.cards_per_player],
        ["Min players", g.min_players_to_start],
        ["Countdown", `${g.countdown_seconds}s`],
        ["Draw interval", `${g.draw_interval}s`],
        ["Draw pool left", g.draw_pool_remaining],
        ["Cartela range", `${g.cartela_min}–${g.cartela_max}`],
        ["Taken cartelas", escapeHtml((g.taken_cartelas || []).join(", ") || "None")],
        ["Updated", new Date(g.updated_at).toLocaleString()],
      ];
      const winners = (g.winners || []).map((w) =>
        `<div class="winner-line">🏆 <strong>${escapeHtml(w.player_name)}</strong> — Cartela #${w.cartela_number} — ${money(w.payout)}</div>`
      ).join("");
      let actionsHtml = "";
      if (g.state === "running" && !g.terminated && state.isSuperAdmin) {
        actionsHtml = `<div class="rc-actions"><button class="btn-terminate" data-action="terminate-game" data-id="${g.id}">⛔ Terminate round</button></div>`;
      } else if (g.state === "waiting" && state.isSuperAdmin) {
        actionsHtml = `<div class="rc-actions"><button class="btn-delete" data-action="delete-game" data-id="${g.id}">🗑️ Delete waiting room</button></div>`;
      }
      return recordCard({
        id: g.id,
        statusHtml: `<span class="pill ${stateCls}">${g.terminated ? "terminated" : g.state}</span>`,
        title: `${g.players_count} cartelas · ${money(g.prize_pool)} pool`,
        meta: [`${g.called_numbers_count} numbers drawn`, new Date(g.created_at).toLocaleString() + endNote],
        extraHtml: winners,
        detailRows,
        actionsHtml,
      });
    }).join("");
  } catch (e) {
    toast("Failed to load games", "error");
  }
}

/* ---------------------------------------------------------------------
   Fruit Slots spin history - same record-card look as Bingo's Games
   list above, kept as a fully separate list/endpoint so the two never
   get merged together.
   --------------------------------------------------------------------- */
async function loadSlotSpins(winsOnly = false) {
  try {
    const { spins } = await api(`/api/admin/slots/spins?limit=50&wins_only=${winsOnly}`);
    const list = document.getElementById("slot-spins-list");
    if (!spins || !spins.length) { list.innerHTML = emptyState("🎰", "No spins yet."); return; }
    list.innerHTML = spins.map((s) => {
      const gridSymbols = Array.isArray(s.grid) ? s.grid : [];
      const gridImgs = gridSymbols.map((sym) => `<img src="${slotsSymbolImg(sym)}" alt="${escapeHtml(sym)}" class="slots-spin-grid-mini-img" title="${escapeHtml(sym)}">`).join("");
      const inlinePreview = gridSymbols.slice(0, 3).map((sym) => `<img src="${slotsSymbolImg(sym)}" alt="">`).join("");
      const detailRows = [
        ["Player", escapeHtml(s.player_name)],
        ["Bet", `${s.coin_bet} × ${s.active_lines} lines = ${money(s.bet_amount)}`],
        ["Funded by", escapeHtml(s.funded_by)],
        ["Reels (3×3)", `<div class="slots-spin-grid-mini">${gridImgs}</div>`],
        ["Winning lines", s.win_lines.length ? s.win_lines.map((wl) => escapeHtml(`${wl.line} (${wl.symbol} x${wl.count}, ${wl.multiplier}×)`)).join(", ") : "None"],
        ["Real balance after", money(s.real_balance_after)],
        ["Bonus balance after", money(s.bonus_balance_after)],
      ];
      return recordCard({
        id: s.id,
        statusHtml: `<span class="pill ${s.is_win ? "approved" : "waiting"}">${s.is_win ? "🏆 Win" : "Spin"}</span>`,
        title: `${escapeHtml(s.player_name)} · bet ${money(s.bet_amount)}`,
        amountHtml: s.is_win ? `<span class="rc-amount pos">+${money(s.payout_amount)}</span>` : "",
        meta: [`<span class="slots-spin-preview-inline" title="First row preview">${inlinePreview}</span>`, new Date(s.created_at).toLocaleString()],
        detailRows,
      });
    }).join("");
  } catch (e) {
    toast("Failed to load Fruit Reels spins", "error");
  }
}

async function loadKenoTickets(winsOnly = false) {
  try {
    const { tickets } = await api(`/api/admin/keno/tickets?limit=50&wins_only=${winsOnly}`);
    const list = document.getElementById("keno-tickets-list");
    if (!tickets || !tickets.length) { list.innerHTML = emptyState("🎱", "No tickets yet."); return; }
    list.innerHTML = tickets.map((t) => {
      const picksHtml = t.picks.join(", ");
      const status = !t.settled ? "Awaiting draw" : (t.is_win ? `🏆 Win (${t.hits} hits)` : `No win (${t.hits ?? 0} hits)`);
      const detailRows = [
        ["Player", escapeHtml(t.player_name)],
        ["Round", `#${t.round_id}`],
        ["Picks", escapeHtml(picksHtml)],
        ["Bet", money(t.bet_amount)],
        ["Funded by", escapeHtml(t.funded_by)],
        ["Result", status],
        ["Real balance after", t.real_balance_after != null ? money(t.real_balance_after) : "—"],
        ["Bonus balance after", t.bonus_balance_after != null ? money(t.bonus_balance_after) : "—"],
      ];
      return recordCard({
        id: t.id,
        statusHtml: `<span class="pill ${t.is_win ? "approved" : "waiting"}">${t.is_win ? "🏆 Win" : (t.settled ? "Ticket" : "⏳ Pending")}</span>`,
        title: `${escapeHtml(t.player_name)} · bet ${money(t.bet_amount)} · picks: ${escapeHtml(picksHtml)}`,
        amountHtml: t.is_win ? `<span class="rc-amount pos">+${money(t.payout_amount)}</span>` : "",
        meta: [`Round #${t.round_id}`, new Date(t.created_at).toLocaleString()],
        detailRows,
      });
    }).join("");
  } catch (e) {
    toast("Failed to load Keno Master tickets", "error");
  }
}

async function loadAviatorBets(winsOnly = false) {
  try {
    const data = await api(`/api/admin/aviator/bets?limit=50&wins_only=${winsOnly}`);
    const bets = data.bets || [];
    const list = document.getElementById("aviator-bets-list");
    if (!list) return;
    if (!bets.length) {
      list.innerHTML = emptyState("✈️", winsOnly ? "No winning Aviator bets recorded yet." : "No Aviator bets recorded yet.");
      return;
    }
    list.innerHTML = bets.map((b) => {
      const isWin = b.status === "won";
      const isLoss = b.status === "lost";
      const statusText = isWin ? "🏆 Won" : isLoss ? "Crashed" : "⏳ Pending";
      const statusPill = isWin ? "approved" : isLoss ? "rejected" : "waiting";
      const pidClean = b.player_id.replace("tg_", "");
      const detailRows = [
        ["Bet ID", b.id],
        ["Round ID", b.round_id],
        ["Player ID", escapeHtml(pidClean)],
        ["Stake", money(b.stake)],
        ["Funded by", escapeHtml(b.funded_by)],
        ["Auto-cashout target", b.auto_cashout_at ? `${Number(b.auto_cashout_at).toFixed(2)}x` : "None"],
        ["Cashed out at", b.cashed_out_at ? `${Number(b.cashed_out_at).toFixed(2)}x` : "—"],
        ["Payout", money(b.payout)],
        ["Created at", new Date(b.created_at).toLocaleString()],
      ];
      return recordCard({
        id: b.id,
        statusHtml: `<span class="pill ${statusPill}">${statusText}</span>`,
        title: `Player: ${tgCopyChip(pidClean)} · bet ${money(b.stake)}`,
        amountHtml: isWin ? `<span class="rc-amount pos">+${money(b.payout)}</span>` : "",
        meta: [`Round #${b.round_id.substring(0, 8)}…`, new Date(b.created_at).toLocaleString()],
        detailRows,
      });
    }).join("");
  } catch (e) {
    toast("Failed to load Aviator bets", "error");
  }
}

/* ===========================================================================
   Users directory
   =========================================================================== */

let _allUsers = [];       // last unfiltered page - only used to restore the view when search is cleared
let _lastRenderedUsers = []; // whatever is ACTUALLY on screen right now (filtered or not)
let _selectedUserForManage = null;

async function loadUsers(searchQuery = "") {
  try {
    const url = searchQuery.trim()
      ? `/api/admin/users?search=${encodeURIComponent(searchQuery.trim())}`
      : "/api/admin/users?limit=200";
    const { users } = await api(url);
    if (!searchQuery.trim()) _allUsers = users;
    renderUsers(users);

    const search = document.getElementById("users-search");
    if (search && !search._wired) {
      search._wired = true;
      let debounceTimer;
      search.addEventListener("input", () => {
        clearTimeout(debounceTimer);
        const q = search.value.trim();
        if (!q) { renderUsers(_allUsers); return; }
        debounceTimer = setTimeout(() => loadUsers(q), 350);
      });
    }
  } catch (e) {
    toast("Failed to load users", "error");
  }
}

function renderUsers(users) {
  // Always keep this in sync with what's actually rendered - search
  // results included - so Manage buttons for those rows can be found.
  _lastRenderedUsers = users || [];
  const list = document.getElementById("users-list");
  if (!users || !users.length) { list.innerHTML = emptyState("👥", "No registered users yet."); return; }
  list.innerHTML = users.map((u) => {
    const banPill = u.is_banned ? `<span class="pill terminated">Suspended</span>` : `<span class="pill approved">Active</span>`;
    const meta = [
      u.phone_number || "No phone",
      `Joined ${new Date(u.created_at).toLocaleDateString()}`,
    ];
    const balances = `<div class="rc-meta">
      <span class="rc-amount pos">Real ${money(u.balance)}</span> ·
      <span class="rc-amount" style="color:var(--gold)">Won ${money(u.won_balance)}</span> ·
      <span class="rc-amount" style="color:var(--accent)">Bonus ${money(u.bonus_balance)}</span>
    </div>`;
    return recordCard({
      id: u.id,
      statusHtml: banPill,
      title: `${escapeHtml(u.display_name)} ${tgCopyChip(u.telegram_id)}`,
      meta,
      extraHtml: balances,
      actionsHtml: `<div class="rc-actions"><button class="btn btn-ghost" data-action="manage-user" data-id="${u.id}">⚙️ Manage</button></div>`,
    });
  }).join("");
}

function findUserById(id) {
  return _lastRenderedUsers.find((u) => u.id === id) || _allUsers.find((u) => u.id === id);
}

function openUserManageModal(user) {
  _selectedUserForManage = user;
  const modal = document.getElementById("user-manage-modal");
  if (!modal) return;
  document.getElementById("user-modal-title").textContent = `👤 ${user.display_name}`;
  document.getElementById("um-reset-player-id").value = user.id;
  switchUserModalTab("overview");
  renderUserManageOverview(user);
  populateUserResetForm(user);
  modal.classList.remove("hidden");
}
function closeUserManageModal() { document.getElementById("user-manage-modal")?.classList.add("hidden"); }

function kv(key, valueHtml) {
  return `<div class="kv"><span class="kv-key">${escapeHtml(key)}</span><span class="kv-val">${valueHtml}</span></div>`;
}

function renderUserManageOverview(u) {
  const container = document.getElementById("um-player-details");
  if (!container) return;
  const accountSummary = Object.entries(u.withdrawal_accounts || {}).map(([m, addr]) => `${m}: ${addr}`).join(", ");
  const banPill = u.is_banned
    ? `<span class="pill terminated">Suspended${u.ban_reason ? ` — ${escapeHtml(u.ban_reason)}` : ""}</span>`
    : `<span class="pill approved">Active</span>`;

  container.innerHTML = [
    kv("Telegram ID", tgCopyChip(u.telegram_id)),
    kv("Player ID", `<span class="small">${escapeHtml(u.id)}</span>`),
    kv("Phone", escapeHtml(u.phone_number || "Not set")),
    kv("Status", banPill),
    kv("Registration", escapeHtml(u.registration_state)),
    kv("Real balance", `<span style="color:var(--pos)">${money(u.balance)}</span>`),
    kv("Won balance", `<span style="color:var(--gold)">${money(u.won_balance)}</span>`),
    kv("Bonus balance", `<span style="color:var(--accent)">${money(u.bonus_balance)}</span>`),
    kv("Lifetime deposited", money(u.lifetime_deposited)),
    kv("Auto bingo", u.auto_bingo_enabled ? "Enabled" : "Off"),
    kv("Referrals made", `${u.referral_count} invites`),
    kv("Referred by", escapeHtml(u.referred_by || "None")),
    kv("Withdrawal accounts", escapeHtml(accountSummary || "None set")),
    kv("Joined", new Date(u.created_at).toLocaleString()),
  ].join("");

  const actions = document.getElementById("um-action-buttons");
  if (!actions) return;
  actions.innerHTML = "";

  if (state.isSuperAdmin) {
    const banBtn = document.createElement("button");
    banBtn.className = u.is_banned ? "btn btn-approve" : "btn btn-reject";
    banBtn.textContent = u.is_banned ? "✅ Lift suspension" : "🚫 Suspend account";
    banBtn.addEventListener("click", async () => {
      if (u.is_banned) {
        await setUserBan(u.id, false, null, banBtn);
        u.is_banned = false;
      } else {
        const reason = prompt('Reason for suspending this user? (e.g. "fake deposit screenshot")');
        if (reason === null) return;
        await setUserBan(u.id, true, reason || "Suspended by admin", banBtn);
        u.is_banned = true;
        u.ban_reason = reason || "Suspended by admin";
      }
      renderUserManageOverview(u);
    });
    actions.appendChild(banBtn);
  }

  const resetTabBtn = document.createElement("button");
  resetTabBtn.className = "primary-btn";
  resetTabBtn.textContent = "💰 Adjust balances";
  resetTabBtn.addEventListener("click", () => switchUserModalTab("reset-balance"));
  actions.appendChild(resetTabBtn);

  const depHistBtn = document.createElement("button");
  depHistBtn.className = "btn btn-ghost";
  depHistBtn.textContent = "💳 Deposit history";
  depHistBtn.addEventListener("click", () => switchUserModalTab("deposits"));
  actions.appendChild(depHistBtn);

  const wdHistBtn = document.createElement("button");
  wdHistBtn.className = "btn btn-ghost";
  wdHistBtn.textContent = "🏧 Withdrawal history";
  wdHistBtn.addEventListener("click", () => switchUserModalTab("withdrawals"));
  actions.appendChild(wdHistBtn);
}

function populateUserResetForm(u) {
  document.getElementById("um-balance").value = u.balance;
  document.getElementById("um-won-balance").value = u.won_balance;
  document.getElementById("um-bonus-balance").value = u.bonus_balance;
  document.getElementById("um-reset-note").value = "";
}

function switchUserModalTab(tabName) {
  document.querySelectorAll(".user-modal-tab").forEach((t) => t.classList.toggle("active", t.dataset.userTab === tabName));
  document.querySelectorAll(".um-tab-panel").forEach((p) => p.classList.toggle("active", p.id === `um-tab-${tabName}`));
  if (tabName === "deposits" && _selectedUserForManage) loadUserDepositHistory(_selectedUserForManage.id);
  else if (tabName === "withdrawals" && _selectedUserForManage) loadUserWithdrawalHistory(_selectedUserForManage.id);
}

async function loadUserDepositHistory(playerId) {
  const container = document.getElementById("um-deposits-list");
  if (!container) return;
  container.innerHTML = `<p class="muted">Loading…</p>`;
  try {
    const data = await api(`/api/admin/economy/user/${encodeURIComponent(playerId)}`);
    const topups = (data.transactions || []).filter((t) => t.type.startsWith("top_up"));
    if (!topups.length) { container.innerHTML = emptyState("💳", "No deposit records for this player."); return; }
    container.innerHTML = topups.map((d) => {
      const isApp = d.type === "top_up_approved";
      const isRej = d.type === "top_up_rejected";
      const pill = isApp ? `<span class="pill approved">✅ Approved</span>` : (isRej ? `<span class="pill terminated">❌ Rejected</span>` : `<span class="pill waiting">⏳ Pending</span>`);
      const date = d.created_at ? new Date(d.created_at).toLocaleString() : "—";
      return recordCard({
        statusHtml: pill,
        title: `<span class="rc-amount pos">+${money(d.amount)}</span> via ${escapeHtml(d.payment_method || "Payment")}`,
        meta: [date, d.admin_id ? `Admin: ${escapeHtml(d.admin_id)}` : "", d.note ? escapeHtml(d.note) : ""],
      });
    }).join("");
  } catch (e) {
    container.innerHTML = `<p class="muted">Failed to load deposit history: ${escapeHtml(e.message)}</p>`;
  }
}

async function loadUserWithdrawalHistory(playerId) {
  const container = document.getElementById("um-withdrawals-list");
  if (!container) return;
  container.innerHTML = `<p class="muted">Loading…</p>`;
  try {
    const data = await api(`/api/admin/economy/user/${encodeURIComponent(playerId)}`);
    const withdrawals = (data.transactions || []).filter((t) => t.type.startsWith("withdrawal"));
    if (!withdrawals.length) { container.innerHTML = emptyState("🏧", "No withdrawal records for this player."); return; }
    container.innerHTML = withdrawals.map((w) => {
      const isApp = w.type === "withdrawal_approved";
      const isRej = w.type === "withdrawal_rejected";
      const pill = isApp ? `<span class="pill approved">✅ Paid</span>` : (isRej ? `<span class="pill terminated">❌ Rejected</span>` : `<span class="pill waiting">⏳ Pending</span>`);
      const date = w.created_at ? new Date(w.created_at).toLocaleString() : "—";
      return recordCard({
        statusHtml: pill,
        title: `<span class="rc-amount neg">−${money(Math.abs(w.amount))}</span> via ${escapeHtml(w.payment_method || "Payment")}`,
        meta: [date, w.admin_id ? `Admin: ${escapeHtml(w.admin_id)}` : "", w.note ? escapeHtml(w.note) : ""],
      });
    }).join("");
  } catch (e) {
    container.innerHTML = `<p class="muted">Failed to load withdrawal history: ${escapeHtml(e.message)}</p>`;
  }
}

async function setUserBan(playerId, banned, reason, btn) {
  btn.disabled = true;
  try {
    if (banned) {
      await api(`/api/admin/users/${playerId}/ban`, { method: "POST", body: JSON.stringify({ reason }) });
      toast("User suspended.", "success");
    } else {
      await api(`/api/admin/users/${playerId}/unban`, { method: "POST" });
      toast("User unbanned.", "success");
    }
    await loadUsers();
  } catch (e) {
    toast(e.message || "Failed to update user", "error");
    btn.disabled = false;
  }
}

function wireUserManageModal() {
  document.getElementById("user-modal-close")?.addEventListener("click", closeUserManageModal);
  const modal = document.getElementById("user-manage-modal");
  modal?.addEventListener("click", (e) => { if (e.target === modal) closeUserManageModal(); });
  document.querySelectorAll(".user-modal-tab").forEach((tab) => {
    tab.addEventListener("click", () => switchUserModalTab(tab.dataset.userTab));
  });

  document.getElementById("um-reset-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const playerId = document.getElementById("um-reset-player-id").value;
    const balance = Number(document.getElementById("um-balance").value);
    const wonBalance = Number(document.getElementById("um-won-balance").value);
    const bonusBalance = Number(document.getElementById("um-bonus-balance").value);
    const note = document.getElementById("um-reset-note").value.trim();
    const submitBtn = e.target.querySelector('button[type="submit"]');
    if (submitBtn) submitBtn.disabled = true;
    try {
      const res = await api(`/api/admin/users/${encodeURIComponent(playerId)}/reset-balance`, {
        method: "POST",
        body: JSON.stringify({ balance, won_balance: wonBalance, bonus_balance: bonusBalance, note }),
      });
      toast("Balances updated successfully!", "success");
      if (_selectedUserForManage && _selectedUserForManage.id === playerId) {
        _selectedUserForManage.balance = res.balance;
        _selectedUserForManage.won_balance = res.won_balance;
        _selectedUserForManage.bonus_balance = res.bonus_balance;
        renderUserManageOverview(_selectedUserForManage);
      }
      await loadUsers();
      switchUserModalTab("overview");
    } catch (err) {
      toast(err.message || "Failed to update balances", "error");
    } finally {
      if (submitBtn) submitBtn.disabled = false;
    }
  });
}

/* ===========================================================================
   Payment methods
   =========================================================================== */
let _paymentMethods = [];

async function loadPaymentMethods() {
  const { methods } = await api("/api/admin/payment-methods");
  _paymentMethods = methods;
  const list = document.getElementById("payment-methods-list");
  if (!methods.length) { list.innerHTML = emptyState("⚙️", "No payment methods configured yet."); return; }
  list.innerHTML = methods.map((m) => recordCard({
    id: m.id,
    statusHtml: `<span class="pill ${m.active ? "approved" : "neutral"}">${m.active ? "Active" : "Inactive"}</span>`,
    title: `${escapeHtml(m.name)} <span class="muted small">(${escapeHtml(m.key)})</span>`,
    meta: [
      `${escapeHtml(m.account_info)} · ${escapeHtml(m.account_holder || "No holder set")}`,
      `Deposit ${m.supports_deposit ? "✓" : "✗"}`,
      `Withdrawal ${m.supports_withdrawal ? "✓" : "✗"}`,
    ],
    actionsHtml: `<div class="rc-actions">
      <button class="btn btn-approve" data-action="edit-method" data-id="${m.id}">Edit</button>
      <button class="btn btn-delete" data-action="delete-method" data-id="${m.id}">Delete</button>
    </div>`,
  })).join("");
}

document.getElementById("payment-method-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    await api("/api/admin/payment-methods", {
      method: "POST",
      body: JSON.stringify({
        id: document.getElementById("pm-id").value || undefined,
        key: document.getElementById("pm-key").value,
        name: document.getElementById("pm-name").value,
        account_info: document.getElementById("pm-account").value,
        account_holder: document.getElementById("pm-holder").value || null,
        instructions: document.getElementById("pm-instructions").value || null,
        active: document.getElementById("pm-active").checked,
        supports_deposit: document.getElementById("pm-deposit").checked,
        supports_withdrawal: document.getElementById("pm-withdrawal").checked,
      }),
    });
    toast("Payment method saved", "success");
    e.target.reset();
    document.getElementById("pm-id").value = "";
    await loadPaymentMethods();
  } catch (err) {
    toast(err.message, "error");
  }
});

/* ===========================================================================
   Admins
   =========================================================================== */
async function loadAdmins() {
  const { admins } = await api("/api/admin/admins");
  const list = document.getElementById("admins-list");
  if (!admins.length) { list.innerHTML = emptyState("🛡️", "No admins yet."); return; }
  list.innerHTML = admins.map((a) => recordCard({
    id: a.telegram_id,
    title: `${escapeHtml(a.telegram_id)} ${a.is_super_admin ? "👑" : ""}`,
    meta: [a.is_super_admin ? "Super Admin" : "Admin", a.added_by ? `Added by ${escapeHtml(a.added_by)}` : ""],
    actionsHtml: a.is_super_admin ? "" : `<div class="rc-actions"><button class="btn btn-delete" data-action="remove-admin" data-id="${a.telegram_id}">Remove</button></div>`,
  })).join("");
}

document.getElementById("add-admin-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const id = document.getElementById("new-admin-id").value.trim();
  try {
    await api("/api/admin/admins", { method: "POST", body: JSON.stringify({ telegram_id: id }) });
    toast("Admin added", "success");
    e.target.reset();
    await loadAdmins();
  } catch (err) {
    toast(err.message, "error");
  }
});

/* ===========================================================================
   Settings
   =========================================================================== */
const getVal = (id, def = 0) => { const el = document.getElementById(id); return el ? Number(el.value) : def; };
const getChk = (id, def = false) => { const el = document.getElementById(id); return el ? el.checked : def; };
const getStr = (id, def = "") => { const el = document.getElementById(id); return el ? el.value.trim() : def; };

async function loadSettings() {
  try {
    const s = await api("/api/admin/settings");
    if (!s) return;
    const setChk = (id, val) => { const el = document.getElementById(id); if (el) el.checked = !!val; };
    const setVal = (id, val) => { const el = document.getElementById(id); if (el && val !== undefined && val !== null) el.value = val; };

    setVal("s-stake", s.stake_amount);
    setVal("s-bonus", s.free_credit_amount);
    setVal("s-referral-bonus", s.referral_bonus);
    setVal("s-referral-cap", s.max_referrals_per_user);
    setVal("s-countdown", s.lobby_countdown_seconds);
    setVal("s-draw-interval", s.draw_interval);
    setVal("s-min-dep", s.min_deposit);
    setVal("s-max-dep", s.max_deposit);
    setVal("s-min-wd", s.min_withdrawal);
    setVal("s-max-wd", s.max_withdrawal);
    setVal("s-payout", s.payout_ratio);
    setVal("s-cards-per-player", s.cards_per_player);
    setVal("s-min-players", s.min_players_to_start);
    setVal("s-cartela-min", s.cartela_min);
    setVal("s-cartela-max", s.cartela_max);
    setVal("s-timeout", s.game_inactivity_timeout_minutes);
    setVal("s-support-contact", s.support_contact || "@safric_support_1");
    setChk("s-deposits-enabled", s.deposits_enabled !== false);
    setChk("s-bot-enabled-real-10", !!s.bot_enabled_real_10);
    setChk("s-bot-enabled-real-50", !!s.bot_enabled_real_50);
    setChk("s-bot-enabled-bonus", !!s.bot_enabled_bonus);
    setVal("s-max-bots-real-10", s.max_bots_real_10 || 10);
    setVal("s-max-bots-real-50", s.max_bots_real_50 || 10);
    setVal("s-max-bots-bonus", s.max_bots_bonus || 10);
    setVal("s-stake-real-50", s.stake_amount_real_50 || 50);
    setVal("s-stake-bonus", s.stake_amount_bonus || 10);
  } catch (err) {
    console.error("loadSettings error:", err);
  }
}

document.getElementById("settings-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    await api("/api/admin/settings", {
      method: "PUT",
      body: JSON.stringify({
        stake_amount: getVal("s-stake"),
        stake_amount_real_10: getVal("s-stake"),
        stake_amount_real_50: getVal("s-stake-real-50", 50),
        stake_amount_bonus: getVal("s-stake-bonus", 10),
        free_credit_amount: getVal("s-bonus"),
        referral_bonus: getVal("s-referral-bonus"),
        max_referrals_per_user: getVal("s-referral-cap"),
        lobby_countdown_seconds: getVal("s-countdown"),
        draw_interval: getVal("s-draw-interval"),
        min_deposit: getVal("s-min-dep"),
        max_deposit: getVal("s-max-dep"),
        min_withdrawal: getVal("s-min-wd"),
        max_withdrawal: getVal("s-max-wd"),
        payout_ratio: getVal("s-payout"),
        cards_per_player: getVal("s-cards-per-player"),
        min_players_to_start: getVal("s-min-players"),
        cartela_min: getVal("s-cartela-min"),
        cartela_max: getVal("s-cartela-max"),
        game_inactivity_timeout_minutes: getVal("s-timeout"),
        support_contact: getStr("s-support-contact", "@safric_support_1"),
        deposits_enabled: getChk("s-deposits-enabled", true),
        bot_enabled_real_10: getChk("s-bot-enabled-real-10"),
        bot_enabled_real_50: getChk("s-bot-enabled-real-50"),
        bot_enabled_bonus: getChk("s-bot-enabled-bonus"),
        max_bots_real_10: getVal("s-max-bots-real-10", 10),
        max_bots_real_50: getVal("s-max-bots-real-50", 10),
        max_bots_bonus: getVal("s-max-bots-bonus", 10),
      }),
    });
    toast("Settings saved", "success");
    await loadSettings();
  } catch (err) {
    toast(err.message, "error");
  }
});

/* ---------------------------------------------------------------------
   Fruit Slots settings - a completely separate form/endpoint from Bingo's
   above. The paytable editor renders one row per symbol (weight + payout
   inputs, with an extra "1x/2x" pair for the partial-match symbol) and
   recomputes the estimated RTP live as the admin types, using the exact
   same simulation-based estimate the backend uses in
   SlotsService.estimate_rtp (a scaled-down client-side approximation of
   it - the authoritative number always comes back from the save
   response).
   --------------------------------------------------------------------- */
const SLOTS_SYMBOLS = ["wheel", "chest", "anchor", "binocular", "lifebuoy", "seastar", "rope", "shell"];
const SLOTS_WILD_SYMBOL = "wheel";
const SLOTS_PARTIAL_MATCH_SYMBOLS = ["shell"];
const SLOTS_SYMBOL_LABEL = {
  wheel: "Wheel (Wild)", chest: "Treasure Chest", anchor: "Anchor", binocular: "Binocular",
  lifebuoy: "Life Buoy", seastar: "Sea Star", rope: "Rope", shell: "Shell",
};
function slotsSymbolImg(sym) { return `/static/img/slots/${sym === "wheel" ? "steeringwheel" : sym}.png`; }

function renderSlotsPaytableEditor(weights = {}, payouts = {}) {
  const container = document.getElementById("slots-paytable-editor-rows");
  if (!container) return;
  container.innerHTML = SLOTS_SYMBOLS.map((sym) => {
    const isPartial = SLOTS_PARTIAL_MATCH_SYMBOLS.includes(sym);
    const counts = (payouts && payouts[sym]) || {};
    const payoutInputs = isPartial
      ? `
        <div class="spe-partial-payouts">
          <input type="number" min="0" class="spe-payout-1" value="${counts["1"] ?? 0}" title="Payout for 1 in a row" />
          <input type="number" min="0" class="spe-payout-2" value="${counts["2"] ?? 0}" title="Payout for 2 in a row" />
          <input type="number" min="0" class="spe-payout-3" value="${counts["3"] ?? 0}" title="Payout for 3 in a row" />
        </div>`
      : `<input type="number" min="0" class="spe-payout-3" value="${counts["3"] ?? 0}" title="Payout for 3 in a row" />`;
    return `
    <div class="slots-paytable-editor-row" data-symbol="${sym}">
      <div class="spe-symbol">
        <img src="${slotsSymbolImg(sym)}" alt="" class="spe-symbol-img">
        ${SLOTS_SYMBOL_LABEL[sym]}
        ${sym === SLOTS_WILD_SYMBOL ? '<span class="slots-beta-tag">WILD</span>' : ""}
        ${isPartial ? '<span class="slots-beta-tag">1-2-3</span>' : ""}
      </div>
      <input type="number" min="0" class="spe-weight" value="${(weights && weights[sym]) ?? 0}" />
      ${payoutInputs}
    </div>
  `;
  }).join("");
  container.querySelectorAll("input").forEach((input) => {
    input.addEventListener("input", updateEstimatedRtp);
  });
  updateEstimatedRtp();
}

function readSlotsPaytableEditor() {
  const weights = {}, payouts = {};
  document.querySelectorAll("#slots-paytable-editor-rows .slots-paytable-editor-row").forEach((row) => {
    const sym = row.dataset.symbol;
    if (!sym) return;
    weights[sym] = Math.max(0, Number(row.querySelector(".spe-weight")?.value) || 0);
    const counts = { "3": Math.max(0, Number(row.querySelector(".spe-payout-3")?.value) || 0) };
    if (SLOTS_PARTIAL_MATCH_SYMBOLS.includes(sym)) {
      counts["1"] = Math.max(0, Number(row.querySelector(".spe-payout-1")?.value) || 0);
      counts["2"] = Math.max(0, Number(row.querySelector(".spe-payout-2")?.value) || 0);
    }
    payouts[sym] = counts;
  });
  return { weights, payouts };
}

// Approximates the same simulation SlotsService.estimate_rtp() runs
// server-side, using a smaller sample for instant feedback while typing.
// The authoritative number is always whatever comes back in the save
// response - this is a live preview, not the source of truth.
function updateEstimatedRtp() {
  const { weights, payouts } = readSlotsPaytableEditor();
  const totalWeight = SLOTS_SYMBOLS.reduce((sum, s) => sum + (weights[s] || 0), 0);
  const rtpEl = document.getElementById("ss-estimated-rtp");
  if (!rtpEl) return;
  if (totalWeight <= 0) { rtpEl.textContent = "—"; return; }
  const symbols = SLOTS_SYMBOLS.filter((s) => (weights[s] || 0) > 0);
  const w = symbols.map((s) => weights[s]);
  const paylines = [[0, 1, 2], [3, 4, 5], [6, 7, 8], [0, 4, 8], [6, 4, 2]];
  const trials = 4000;
  let totalWagered = 0, totalPaid = 0;
  const coinBet = 10;
  for (let t = 0; t < trials; t++) {
    const grid = [];
    for (let i = 0; i < 9; i++) {
      let r = Math.random() * totalWeight;
      for (let i2 = 0; i2 < symbols.length; i2++) {
        r -= w[i2];
        if (r <= 0) { grid.push(symbols[i2]); break; }
      }
      if (grid.length <= i) grid.push(symbols[symbols.length - 1]);
    }
    paylines.forEach((idxs) => {
      totalWagered += coinBet;
      const line = idxs.map((i) => grid[i]);
      const wildCount = line.filter((s) => s === SLOTS_WILD_SYMBOL).length;
      let result = null;
      if (wildCount === line.length) {
        const mult = (payouts[SLOTS_WILD_SYMBOL] || {})["3"];
        if (mult) result = mult;
      } else {
        const base = line.find((s) => s !== SLOTS_WILD_SYMBOL);
        if (base) {
          let count = 0;
          for (const s of line) { if (s === base || s === SLOTS_WILD_SYMBOL) count++; else break; }
          const isPartial = SLOTS_PARTIAL_MATCH_SYMBOLS.includes(base);
          if (isPartial) {
            const mult = (payouts[base] || {})[String(count)];
            if (mult) result = mult;
          } else if (count >= 3) {
            const mult = (payouts[base] || {})["3"];
            if (mult) result = mult;
          }
        }
      }
      if (result) totalPaid += result * coinBet;
    });
  }
  const rtp = totalWagered ? (totalPaid / totalWagered) * 100 : 0;
  rtpEl.textContent = `~${rtp.toFixed(1)}%`;
  rtpEl.style.color = rtp > 100 ? "var(--neg)" : rtp < 75 ? "var(--warn)" : "var(--pos)";
}

async function loadSlotsSettings() {
  try {
    const s = await api("/api/admin/slots/settings");
    if (!s) return;
    const setChk = (id, val) => { const el = document.getElementById(id); if (el) el.checked = !!val; };
    const setVal = (id, val) => { const el = document.getElementById(id); if (el && val !== undefined && val !== null) el.value = val; };
    const setTxt = (id, val) => { const el = document.getElementById(id); if (el && val !== undefined && val !== null) el.textContent = val; };

    setChk("ss-enabled", s.enabled !== false);
    setChk("ss-admin-only", s.admin_only_mode !== false);
    setChk("ss-stop-loss-enabled", s.stop_loss_enabled !== false);
    setVal("ss-daily-loss-limit", s.daily_loss_limit ?? 5000);
    setVal("ss-coin-bet-options", (s.coin_bet_options || []).join(", "));
    setVal("ss-default-coin-bet", s.default_coin_bet);
    setVal("ss-default-lines", s.default_active_lines);
    setChk("ss-deposit-bonus-enabled", s.deposit_bonus_enabled !== false);
    setVal("ss-deposit-bonus-percent", s.deposit_bonus_percent);
    setTxt("slots-settings-beta-tag", s.admin_only_mode ? "ADMIN-ONLY" : "PUBLIC");
    
    if (s.symbol_weights && s.payouts && document.getElementById("slots-paytable-editor-rows")) {
      renderSlotsPaytableEditor(s.symbol_weights, s.payouts);
    }
    if (typeof s.estimated_rtp === "number") {
      setTxt("ss-estimated-rtp", `${s.estimated_rtp}%`);
    }
  } catch (err) {
    console.error("loadSlotsSettings error:", err);
  }
}

async function applySlotsPreset(preset) {
  try {
    const saved = await api("/api/admin/slots/preset", { method: "POST", body: JSON.stringify({ preset }) });
    toast(`Fruit Slots preset "${preset}" applied ✓`, "success");
    await loadSlotsSettings();
  } catch (err) {
    toast(err.message, "error");
  }
}

document.getElementById("ss-preset-standard")?.addEventListener("click", () => applySlotsPreset("standard"));
document.getElementById("ss-preset-conservative")?.addEventListener("click", () => applySlotsPreset("conservative"));
document.getElementById("ss-preset-high-margin")?.addEventListener("click", () => applySlotsPreset("high_margin"));

document.getElementById("slots-settings-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const { weights, payouts } = readSlotsPaytableEditor();
  const coinBetOptions = getStr("ss-coin-bet-options")
    .split(",").map((v) => Number(v.trim())).filter((v) => Number.isFinite(v) && v > 0);
  if (!coinBetOptions.length) {
    toast("Enter at least one valid coin bet option", "error");
    return;
  }
  try {
    const saved = await api("/api/admin/slots/settings", {
      method: "PUT",
      body: JSON.stringify({
        enabled: getChk("ss-enabled", true),
        admin_only_mode: getChk("ss-admin-only", false),
        stop_loss_enabled: getChk("ss-stop-loss-enabled", true),
        daily_loss_limit: getVal("ss-daily-loss-limit", 5000),
        coin_bet_options: coinBetOptions,
        default_coin_bet: getVal("ss-default-coin-bet", 10),
        default_active_lines: getVal("ss-default-lines", 5),
        deposit_bonus_enabled: getChk("ss-deposit-bonus-enabled", false),
        deposit_bonus_percent: getVal("ss-deposit-bonus-percent", 0),
        symbol_weights: weights,
        payouts: payouts,
      }),
    });
    toast("Fruit Slots settings saved", "success");
    await loadSlotsSettings();
  } catch (err) {
    toast(err.message, "error");
  }
});

/* ---------------------------------------------------------------------
   Keno Master settings — paytable editor + round timing.
   --------------------------------------------------------------------- */
const KENO_MAX_PICKS = 10;
const KENO_TOTAL_NUMBERS = 80;
const KENO_DRAW_COUNT = 20;
let _kenoEditorPayouts = {};
let _kenoActivePicks = 5;

function kenoLogComb(n, r) {
  if (r < 0 || r > n) return -Infinity;
  function logFact(x) { let s = 0; for (let i = 2; i <= x; i++) s += Math.log(i); return s; }
  return logFact(n) - logFact(r) - logFact(n - r);
}
function kenoHyperPmf(total, drawn, picks, hits) {
  if (hits < 0 || hits > picks || hits > drawn || (picks - hits) > (total - drawn)) return 0;
  const logP = kenoLogComb(picks, hits) + kenoLogComb(total - picks, drawn - hits) - kenoLogComb(total, drawn);
  return Math.exp(logP);
}
function kenoExactRtp(payouts, picksCount) {
  const counts = (payouts && payouts[String(picksCount)]) || {};
  let total = 0;
  Object.entries(counts).forEach(([hitsStr, mult]) => {
    const hits = Number(hitsStr);
    total += kenoHyperPmf(KENO_TOTAL_NUMBERS, KENO_DRAW_COUNT, picksCount, hits) * Number(mult || 0);
  });
  return (total * 100).toFixed(2);
}

function renderKenoPaytableTabs() {
  const tabs = document.getElementById("keno-settings-paytable-tabs");
  if (!tabs) return;
  tabs.innerHTML = "";
  for (let n = 1; n <= KENO_MAX_PICKS; n++) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `keno-paytable-tab ${n === _kenoActivePicks ? "active" : ""}`;
    btn.textContent = `${n} Pick${n > 1 ? "s" : ""}`;
    btn.addEventListener("click", () => {
      _kenoActivePicks = n;
      tabs.querySelectorAll(".keno-paytable-tab").forEach((t) => t.classList.remove("active"));
      btn.classList.add("active");
      renderKenoPaytableRows();
    });
    tabs.appendChild(btn);
  }
}

function renderKenoPaytableRows() {
  const container = document.getElementById("keno-paytable-editor-rows");
  if (!container) return;
  const picks = _kenoActivePicks;
  const counts = (_kenoEditorPayouts && _kenoEditorPayouts[String(picks)]) || {};
  const rows = [];
  for (let hits = picks; hits >= 1; hits--) {
    rows.push(`
      <div class="slots-paytable-editor-row" data-hits="${hits}">
        <div class="spe-symbol">${hits} of ${picks} hit${hits > 1 ? "s" : ""}</div>
        <input type="number" min="0" class="kpe-multiplier" data-hits="${hits}" value="${counts[String(hits)] ?? 0}" />
        <span></span>
      </div>
    `);
  }
  container.innerHTML = rows.join("");
  container.querySelectorAll(".kpe-multiplier").forEach((input) => {
    input.addEventListener("input", () => {
      if (!_kenoEditorPayouts[String(picks)]) _kenoEditorPayouts[String(picks)] = {};
      _kenoEditorPayouts[String(picks)][input.dataset.hits] = Math.max(0, Number(input.value) || 0);
      updateKenoEstimatedRtp();
    });
  });
  updateKenoEstimatedRtp();
}

function updateKenoEstimatedRtp() {
  const rtp = kenoExactRtp(_kenoEditorPayouts, _kenoActivePicks);
  const label = document.querySelector(`.keno-paytable-tab.active`);
  if (label) label.title = `Estimated RTP: ${rtp}%`;
  const help = document.getElementById("keno-estimated-rtp-help");
  if (help) {
    help.textContent = `Estimated RTP for ${_kenoActivePicks} picks: ${rtp}%`;
    help.style.color = rtp > 100 ? "var(--neg)" : rtp < 75 ? "var(--warn)" : "var(--pos)";
  }
}

async function loadKenoSettings() {
  try {
    const s = await api("/api/admin/keno/settings");
    if (!s) return;
    const setChk = (id, val) => { const el = document.getElementById(id); if (el) el.checked = !!val; };
    const setVal = (id, val) => { const el = document.getElementById(id); if (el && val !== undefined && val !== null) el.value = val; };
    const setTxt = (id, val) => { const el = document.getElementById(id); if (el && val !== undefined && val !== null) el.textContent = val; };

    setChk("ks-enabled", s.enabled !== false);
    setChk("ks-admin-only", s.admin_only_mode !== false);
    setChk("ks-stop-loss-enabled", s.stop_loss_enabled !== false);
    setVal("ks-daily-loss-limit", s.daily_loss_limit ?? 5000);
    setVal("ks-bet-options", (s.bet_options || []).join(", "));
    setVal("ks-default-bet", s.default_bet);
    setVal("ks-max-payout", s.max_payout_per_ticket ?? 10000);
    setVal("ks-max-tickets", s.max_tickets_per_player ?? 5);
    setVal("ks-bet-window", s.bet_window_seconds);
    setVal("ks-draw-interval", s.draw_interval_seconds);
    setVal("ks-result-pause", s.result_pause_seconds);
    setChk("ks-deposit-bonus-enabled", s.deposit_bonus_enabled !== false);
    setVal("ks-deposit-bonus-percent", s.deposit_bonus_percent);
    setTxt("keno-settings-beta-tag", s.admin_only_mode ? "ADMIN-ONLY" : "PUBLIC");
    
    _kenoEditorPayouts = JSON.parse(JSON.stringify(s.payouts || {}));
    if (document.getElementById("keno-settings-paytable-tabs")) {
      renderKenoPaytableTabs();
      renderKenoPaytableRows();
    }
  } catch (err) {
    console.error("loadKenoSettings error:", err);
  }
}

async function applyKenoPreset(preset) {
  try {
    const saved = await api("/api/admin/keno/preset", { method: "POST", body: JSON.stringify({ preset }) });
    toast(`Keno Master preset "${preset}" applied ✓`, "success");
    await loadKenoSettings();
  } catch (err) {
    toast(err.message, "error");
  }
}

document.getElementById("ks-preset-standard")?.addEventListener("click", () => applyKenoPreset("standard"));
document.getElementById("ks-preset-conservative")?.addEventListener("click", () => applyKenoPreset("conservative"));
document.getElementById("ks-preset-high-margin")?.addEventListener("click", () => applyKenoPreset("high_margin"));

document.getElementById("keno-settings-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const betOptions = getStr("ks-bet-options")
    .split(",").map((v) => Number(v.trim())).filter((v) => Number.isFinite(v) && v > 0);
  if (!betOptions.length) {
    toast("Enter at least one valid bet option", "error");
    return;
  }
  try {
    const saved = await api("/api/admin/keno/settings", {
      method: "PUT",
      body: JSON.stringify({
        enabled: getChk("ks-enabled", true),
        admin_only_mode: getChk("ks-admin-only", false),
        stop_loss_enabled: getChk("ks-stop-loss-enabled", true),
        daily_loss_limit: getVal("ks-daily-loss-limit", 5000),
        bet_options: betOptions,
        default_bet: getVal("ks-default-bet", 10),
        max_payout_per_ticket: getVal("ks-max-payout", 10000),
        max_tickets_per_player: getVal("ks-max-tickets", 5),
        bet_window_seconds: getVal("ks-bet-window", 15),
        draw_interval_seconds: getVal("ks-draw-interval", 1),
        result_pause_seconds: getVal("ks-result-pause", 5),
        deposit_bonus_enabled: getChk("ks-deposit-bonus-enabled", false),
        deposit_bonus_percent: getVal("ks-deposit-bonus-percent", 0),
        payouts: _kenoEditorPayouts,
      }),
    });
    toast("Keno Master settings saved", "success");
    await loadKenoSettings();
  } catch (err) {
    toast(err.message, "error");
  }
});

async function loadAviatorSettings() {
  try {
    const s = await api("/api/admin/aviator/settings");
    if (!s) return;
    const setChk = (id, val) => { const el = document.getElementById(id); if (el) el.checked = !!val; };
    const setVal = (id, val) => { const el = document.getElementById(id); if (el && val !== undefined && val !== null) el.value = val; };
    const setTxt = (id, val) => { const el = document.getElementById(id); if (el && val !== undefined && val !== null) el.textContent = val; };

    setChk("as-enabled", s.enabled !== false);
    setChk("as-admin-only", s.admin_only_mode !== false);
    setChk("as-stop-loss-enabled", s.stop_loss_enabled !== false);
    setVal("as-daily-loss-limit", s.daily_loss_limit ?? 5000);
    setVal("as-min-bet", s.min_bet);
    setVal("as-max-bet", s.max_bet);
    setVal("as-house-edge", s.house_edge_percent);
    setVal("as-growth-rate", s.growth_rate);
    setVal("as-betting-window", s.betting_window_seconds);
    setVal("as-crashed-pause", s.crashed_pause_seconds);
    setVal("as-max-cap", s.max_multiplier_cap);
    setTxt("aviator-settings-beta-tag", s.admin_only_mode ? "ADMIN-ONLY" : "PUBLIC");
  } catch (e) {
    console.error("loadAviatorSettings error:", e);
  }
}

async function applyAviatorPreset(preset) {
  try {
    const saved = await api("/api/admin/aviator/preset", { method: "POST", body: JSON.stringify({ preset }) });
    toast(`Aviator preset "${preset}" applied ✓`, "success");
    await loadAviatorSettings();
  } catch (err) {
    toast(err.message, "error");
  }
}

document.getElementById("as-preset-standard")?.addEventListener("click", () => applyAviatorPreset("standard"));
document.getElementById("as-preset-conservative")?.addEventListener("click", () => applyAviatorPreset("conservative"));
document.getElementById("as-preset-high-margin")?.addEventListener("click", () => applyAviatorPreset("high_margin"));

document.getElementById("aviator-settings-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    const saved = await api("/api/admin/aviator/settings", {
      method: "PUT",
      body: JSON.stringify({
        enabled: getChk("as-enabled", true),
        admin_only_mode: getChk("as-admin-only", false),
        stop_loss_enabled: getChk("as-stop-loss-enabled", true),
        daily_loss_limit: getVal("as-daily-loss-limit", 5000),
        min_bet: getVal("as-min-bet", 10),
        max_bet: getVal("as-max-bet", 5000),
        house_edge_percent: getVal("as-house-edge", 4),
        growth_rate: getVal("as-growth-rate", 0.06),
        betting_window_seconds: getVal("as-betting-window", 8),
        crashed_pause_seconds: getVal("as-crashed-pause", 3),
        max_multiplier_cap: getVal("as-max-cap", 1000),
      }),
    });
    toast("Aviator settings saved", "success");
    await loadAviatorSettings();
  } catch (err) {
    toast(err.message, "error");
  }
});


const BOT_TRACKS = [
  { track: "real_10", toggleId: "s-bot-enabled-real-10", maxBotsId: "s-max-bots-real-10", saveBtnId: "save-max-bots-real-10-btn", label: "Real Money Room (10 birr)" },
  { track: "real_50", toggleId: "s-bot-enabled-real-50", maxBotsId: "s-max-bots-real-50", saveBtnId: "save-max-bots-real-50-btn", label: "High Stakes Room (50 birr)" },
  { track: "bonus", toggleId: "s-bot-enabled-bonus", maxBotsId: "s-max-bots-bonus", saveBtnId: "save-max-bots-bonus-btn", label: "Bonus Room" },
];

BOT_TRACKS.forEach(({ track, toggleId, maxBotsId, saveBtnId, label }) => {
  document.getElementById(toggleId)?.addEventListener("change", async (e) => {
    const enabled = e.target.checked;
    try {
      await api("/api/admin/bot-system/toggle", { method: "POST", body: JSON.stringify({ enabled, track }) });
      toast(enabled ? `${label} bots ENABLED` : `${label} bots DISABLED`, enabled ? "success" : "info");
    } catch (err) {
      e.target.checked = !enabled;
      toast(err.message, "error");
    }
  });

  document.getElementById(saveBtnId)?.addEventListener("click", async () => {
    const val = getVal(maxBotsId, 0);
    if (!val || val < 1 || val > 50) { toast("Enter a valid number of bots between 1 and 50", "error"); return; }
    const fieldMap = { real_10: "max_bots_real_10", real_50: "max_bots_real_50", bonus: "max_bots_bonus" };
    try {
      await api("/api/admin/settings", { method: "PUT", body: JSON.stringify({ [fieldMap[track]]: val }) });
      toast(`${label}: max bots per round updated to ${val}`, "success");
    } catch (err) {
      toast(err.message, "error");
    }
  });
});

document.getElementById("s-deposits-enabled")?.addEventListener("change", async (e) => {
  const enabled = e.target.checked;
  try {
    await api("/api/admin/deposits/toggle", { method: "POST", body: JSON.stringify({ enabled }) });
    toast(enabled ? "Player deposits OPENED" : "Player deposits CLOSED", enabled ? "success" : "info");
  } catch (err) {
    e.target.checked = !enabled;
    toast(err.message, "error");
  }
});

/* ===========================================================================
   Broadcast
   =========================================================================== */
const MAX_BROADCAST_IMAGE_BYTES = 5_000_000;
let broadcastPhotoDataUrl = "";

function clearBroadcastPhoto() {
  const input = document.getElementById("broadcast-photo");
  const preview = document.getElementById("broadcast-image-preview");
  const image = document.getElementById("broadcast-photo-preview");
  const name = document.getElementById("broadcast-photo-name");
  broadcastPhotoDataUrl = "";
  if (input) input.value = "";
  if (image) image.removeAttribute("src");
  preview?.classList.add("hidden");
  if (name) name.textContent = "JPEG, PNG, or WebP · up to 5 MB";
}

document.getElementById("broadcast-photo")?.addEventListener("change", (event) => {
  const file = event.target.files?.[0];
  if (!file) return clearBroadcastPhoto();
  if (!new Set(["image/jpeg", "image/png", "image/webp"]).has(file.type)) {
    clearBroadcastPhoto();
    return toast("Choose a JPEG, PNG, or WebP image", "error");
  }
  if (file.size > MAX_BROADCAST_IMAGE_BYTES) {
    clearBroadcastPhoto();
    return toast("Choose an image smaller than 5 MB", "error");
  }
  const reader = new FileReader();
  reader.addEventListener("load", () => {
    if (document.getElementById("broadcast-photo")?.files?.[0] !== file) return;
    broadcastPhotoDataUrl = String(reader.result || "");
    document.getElementById("broadcast-photo-preview").src = broadcastPhotoDataUrl;
    document.getElementById("broadcast-image-preview").classList.remove("hidden");
    document.getElementById("broadcast-photo-name").textContent = `${file.name} · ${(file.size / 1024 / 1024).toFixed(1)} MB`;
  });
  reader.addEventListener("error", () => {
    if (document.getElementById("broadcast-photo")?.files?.[0] !== file) return;
    clearBroadcastPhoto();
    toast("The image could not be read. Please choose another one.", "error");
  });
  reader.readAsDataURL(file);
});

let broadcastPollInterval = null;

async function loadBroadcastStatus() {
  const monitor = document.getElementById("broadcast-live-monitor");
  const badge = document.getElementById("broadcast-status-badge");
  const stats = document.getElementById("broadcast-monitor-stats");
  const progress = document.getElementById("broadcast-progress-bar");
  const subtitle = document.getElementById("broadcast-monitor-subtitle");
  const cancelBtn = document.getElementById("broadcast-cancel-btn");
  const dismissBtn = document.getElementById("broadcast-dismiss-btn");
  const submitBtn = document.getElementById("broadcast-submit");

  try {
    const data = await api("/api/admin/broadcasts/status");
    if (!monitor) return;

    if (data.status === "running" || data.status === "cancelling") {
      monitor.classList.remove("hidden");
      if (submitBtn) submitBtn.disabled = true;
      if (dismissBtn) dismissBtn.classList.add("hidden");
      if (cancelBtn) {
        cancelBtn.classList.remove("hidden");
        cancelBtn.disabled = false; // Always keep active so admin can force-reset if needed
      }

      const pct = data.total_users > 0 ? Math.min(100, Math.round((data.sent_users / data.total_users) * 100)) : 0;
      if (progress) progress.style.width = `${pct}%`;

      if (data.status === "cancelling") {
        if (badge) {
          badge.textContent = "Cancelling…";
          badge.className = "pill terminated";
        }
        if (subtitle) subtitle.textContent = "Broadcast cancellation requested. Halting delivery…";
      } else {
        if (badge) {
          badge.textContent = "Running";
          badge.className = "pill running";
        }
        if (subtitle) subtitle.textContent = "Transmission in progress…";
      }

      if (stats) {
        stats.textContent = `⏳ ${data.sent_users} / ${data.total_users} processed (${pct}%) — Delivered: ${data.delivered_users}, Failed: ${data.failed_users}`;
      }

      if (!broadcastPollInterval) {
        broadcastPollInterval = setInterval(loadBroadcastStatus, 1500);
      }
    } else {
      if (broadcastPollInterval) {
        clearInterval(broadcastPollInterval);
        broadcastPollInterval = null;
      }

      if (data.status === "completed" || data.status === "cancelled" || data.status === "failed") {
        monitor.classList.remove("hidden");
        if (submitBtn) submitBtn.disabled = false;
        if (cancelBtn) cancelBtn.classList.add("hidden");
        if (dismissBtn) dismissBtn.classList.remove("hidden");

        const pct = data.total_users > 0 ? Math.min(100, Math.round((data.sent_users / data.total_users) * 100)) : 0;
        if (progress) progress.style.width = `${pct}%`;

        if (data.status === "completed") {
          if (badge) { badge.textContent = "Completed"; badge.className = "pill approved"; }
          if (subtitle) subtitle.textContent = "Broadcast finished successfully.";
          if (stats) stats.textContent = `✅ Delivered: ${data.delivered_users} / ${data.total_users}. Unavailable: ${data.failed_users}.`;
        } else if (data.status === "cancelled") {
          if (badge) { badge.textContent = "Cancelled"; badge.className = "pill cancelled"; }
          if (subtitle) subtitle.textContent = "Broadcast was cancelled by admin.";
          if (stats) stats.textContent = `⛔ Delivered ${data.delivered_users} / ${data.sent_users} before cancellation.`;
        } else {
          if (badge) { badge.textContent = "Failed"; badge.className = "pill rejected"; }
          if (subtitle) subtitle.textContent = "Broadcast failed during execution.";
          if (stats) stats.textContent = `❌ Processed ${data.sent_users} / ${data.total_users} before failure.`;
        }
      } else {
        // Idle
        monitor.classList.add("hidden");
        if (submitBtn) submitBtn.disabled = false;
      }
    }
  } catch (err) {
    console.error("Failed to load broadcast status:", err);
  }
}

document.getElementById("broadcast-cancel-btn")?.addEventListener("click", async () => {
  const cancelBtn = document.getElementById("broadcast-cancel-btn");
  if (cancelBtn) cancelBtn.disabled = true;
  try {
    await api("/api/admin/broadcasts/cancel", { method: "POST" });
    toast("Broadcast cancelled and state reset", "info");
    await loadBroadcastStatus();
  } catch (err) {
    toast(err.message || "Failed to cancel broadcast", "error");
    if (cancelBtn) cancelBtn.disabled = false;
  }
});

document.getElementById("broadcast-dismiss-btn")?.addEventListener("click", () => {
  const monitor = document.getElementById("broadcast-live-monitor");
  if (monitor) monitor.classList.add("hidden");
  const submitBtn = document.getElementById("broadcast-submit");
  if (submitBtn) submitBtn.disabled = false;
});

document.getElementById("broadcast-photo-remove")?.addEventListener("click", clearBroadcastPhoto);

/* ===========================================================================
   Telegram Broadcast Live Preview Controller
   =========================================================================== */
function syncBroadcastPreview() {
  const textInput = document.getElementById("broadcast-text");
  const previewText = document.getElementById("tg-preview-text");
  const previewPhotoWrap = document.getElementById("tg-preview-photo-wrap");
  const previewPhoto = document.getElementById("tg-preview-photo");
  const buttonsWrap = document.getElementById("tg-preview-buttons");

  if (!previewText) return;

  const raw = (textInput?.value || "").trim();
  if (!raw && !broadcastPhotoDataUrl) {
    previewText.innerHTML = `<span class="muted" style="font-style:italic;">Your message preview will appear here in real-time as you type…</span>`;
  } else {
    // Simple Telegram Markdown formatting (Bold, Italic, Code, Links)
    let formatted = escapeHtml(raw)
      .replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>')
      .replace(/\*(.*?)\*/g, '<em>$1</em>')
      .replace(/`(.*?)`/g, '<code>$1</code>')
      .replace(/\[(.*?)\]\((https?:\/\/.*?)\)/g, '<a href="$2" target="_blank" style="color:#2563eb;">$1</a>')
      .replace(/\n/g, '<br/>');
    previewText.innerHTML = formatted;
  }

  // Photo
  if (broadcastPhotoDataUrl && previewPhoto) {
    previewPhoto.src = broadcastPhotoDataUrl;
    previewPhotoWrap?.classList.remove("hidden");
  } else {
    previewPhotoWrap?.classList.add("hidden");
  }

  // Inline Buttons Preview
  if (buttonsWrap) {
    const buttons = [1, 2, 3].map((n) => ({
      text: document.getElementById(`broadcast-button-${n}-text`)?.value.trim(),
      url: document.getElementById(`broadcast-button-${n}-url`)?.value.trim(),
    })).filter((b) => b.text);

    if (buttons.length) {
      buttonsWrap.innerHTML = buttons.map((b) => `
        <a class="tg-inline-btn" href="${escapeHtml(b.url || '#')}" target="_blank" onclick="return false;">${escapeHtml(b.text)} ↗</a>
      `).join("");
      buttonsWrap.classList.remove("hidden");
    } else {
      buttonsWrap.innerHTML = "";
      buttonsWrap.classList.add("hidden");
    }
  }
}

// Attach live input listeners for instant preview
["broadcast-text", "broadcast-button-1-text", "broadcast-button-1-url", "broadcast-button-2-text", "broadcast-button-2-url", "broadcast-button-3-text", "broadcast-button-3-url"].forEach((id) => {
  document.getElementById(id)?.addEventListener("input", syncBroadcastPreview);
});

document.getElementById("broadcast-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const submit = document.getElementById("broadcast-submit");
  const result = document.getElementById("broadcast-result");
  const buttons = [1, 2, 3].map((n) => ({
    text: document.getElementById(`broadcast-button-${n}-text`).value.trim(),
    url: document.getElementById(`broadcast-button-${n}-url`).value.trim(),
  })).filter((b) => b.text || b.url);
  submit.disabled = true;
  result.textContent = "Starting broadcast…";
  try {
    await api("/api/admin/broadcasts", {
      method: "POST",
      body: JSON.stringify({ text: document.getElementById("broadcast-text").value.trim(), photo_base64: broadcastPhotoDataUrl, buttons }),
    });

    e.target.reset();
    clearBroadcastPhoto();
    syncBroadcastPreview();
    result.textContent = "";
    toast("Broadcast started in background", "success");
    await loadBroadcastStatus();
  } catch (err) {
    result.textContent = "";
    toast(err.message, "error");
    submit.disabled = false;
  }
});

/* ===========================================================================
   Economy (Bankio Modern Visuals)
   =========================================================================== */
async function loadEconomy() {
  try {
    const rawData = await api("/api/admin/economy");
    const data = rawData || {};
    const s = data.summary || {};

    // Live wallet liabilities cards
    const walletsEl = document.getElementById("economy-wallets");
    if (walletsEl) {
      walletsEl.innerHTML = [
        { label: "Real Cash Pool", value: money(s.total_real_balance || 0), sub: "Player cash liability", accent: "#0f3e36" },
        { label: "Bonus Balance", value: money(s.total_bonus_balance || 0), sub: "Free promotional credits", accent: "#3b82f6" },
        { label: "Won Cash Reserves", value: money(s.total_won_balance || 0), sub: "Withdrawable player profit", accent: "#d97706" },
      ].map((k) => `
        <div class="kpi-card">
          <div class="kpi-top">
            <span class="kpi-label">${k.label}</span>
            <span class="trend-badge positive">Live</span>
          </div>
          <div class="kpi-value-row">
            <span class="kpi-number" style="color:${k.accent};">${k.value}</span>
          </div>
          <div class="kpi-footer-note">${k.sub}</div>
        </div>
      `).join("");
    }

    // 30-Day SVG Money Flow Chart
    renderEconomyMoneyFlowChart(data.time_series || []);

    // Lifetime totals, grouped logically
    const summaryEl = document.getElementById("economy-summary");
    if (summaryEl) {
      summaryEl.innerHTML = [
        { label: "Total Deposited", value: money(s.total_deposited || 0), accent: "#15803d" },
        { label: "Total Withdrawn", value: money(s.total_withdrawn || 0), accent: "#dc2626" },
        { label: "Gross Stakes", value: money(s.total_stakes_collected || 0), accent: "#3b82f6" },
        { label: "Total Payouts", value: money(s.total_payouts || 0), accent: "#d97706" },
        { label: "Net House Margin", value: money(s.net_house_margin || 0), accent: (s.net_house_margin || 0) >= 0 ? "#15803d" : "#dc2626" },
        { label: "Total Refunds", value: money(s.total_refunds || 0), accent: "#64748b" },
        { label: "Free Credit Issued", value: money(s.total_free_credit_issued || 0), accent: "#8b5cf6" },
        { label: "Referral Bonuses", value: money(s.total_referral_bonuses || 0), accent: "#10b981" },
        { label: "Active Wallets", value: (s.active_wallets || 0).toLocaleString(), accent: "#0f172a" },
        { label: "Deposit Transactions", value: `${s.deposit_count || 0} txns`, accent: "#15803d" },
        { label: "Withdrawal Transactions", value: `${s.withdrawal_count || 0} txns`, accent: "#dc2626" },
        { label: "Stake Transactions", value: `${s.stake_count || 0} txns`, accent: "#3b82f6" },
      ].map((k) => `
        <div class="kpi-card" style="min-height:90px;padding:0.9rem 1.1rem;">
          <span class="kpi-label">${k.label}</span>
          <span class="kpi-number" style="font-size:1.15rem;color:${k.accent};">${k.value}</span>
        </div>
      `).join("");
    }

    renderLeaderList("depositors", data.top_depositors || []);
    renderLeaderList("winners", data.top_winners || []);
    wireLeaderToggle();
    wireEconomySearch();

    await Promise.allSettled([
      loadSlotsEconomy(),
      loadKenoEconomy(),
      loadAviatorEconomy(),
    ]);
  } catch (e) {
    toast(`Failed to load economy data: ${e.message}`, "error");
  }
}

function renderEconomyMoneyFlowChart(timeSeries) {
  const chartEl = document.getElementById("economy-chart");
  if (!chartEl) return;

  if (!timeSeries || !timeSeries.length) {
    chartEl.innerHTML = `<p class="muted" style="padding:1rem 0;">No transaction data recorded for the last 30 days yet.</p>`;
    return;
  }

  const maxVal = Math.max(...timeSeries.map((d) => Math.max(d.deposited || 0, d.stakes || 0, d.payouts || 0)), 100);
  const chartHeight = 180;
  const chartWidth = Math.max(timeSeries.length * 32, 600);
  const colWidth = 24;
  const subBarWidth = 6;
  const gap = (chartWidth - (timeSeries.length * colWidth)) / (timeSeries.length + 1);

  let columnsSvg = "";
  timeSeries.forEach((d, idx) => {
    const x = gap + idx * (colWidth + gap);
    const depH = Math.max(Math.round(((d.deposited || 0) / maxVal) * (chartHeight - 40)), 3);
    const stakeH = Math.max(Math.round(((d.stakes || 0) / maxVal) * (chartHeight - 40)), 3);
    const payH = Math.max(Math.round(((d.payouts || 0) / maxVal) * (chartHeight - 40)), 3);
    const dayLabel = (d && d.day) ? String(d.day).slice(5) : `D${idx + 1}`;

    const yDep = chartHeight - 25 - depH;
    const yStake = chartHeight - 25 - stakeH;
    const yPay = chartHeight - 25 - payH;

    columnsSvg += `
      <g class="econ-bar-col">
        <!-- Deposit Bar (Forest Emerald) -->
        <rect x="${x}" y="${yDep}" width="${subBarWidth}" height="${depH}" rx="3" ry="3" fill="#0f3e36">
          <title>${d.day} Deposited: ${money(d.deposited)}</title>
        </rect>
        <!-- Stakes Bar (Blue) -->
        <rect x="${x + subBarWidth + 2}" y="${yStake}" width="${subBarWidth}" height="${stakeH}" rx="3" ry="3" fill="#3b82f6">
          <title>${d.day} Stakes: ${money(d.stakes)}</title>
        </rect>
        <!-- Payouts Bar (Amber) -->
        <rect x="${x + (subBarWidth * 2) + 4}" y="${yPay}" width="${subBarWidth}" height="${payH}" rx="3" ry="3" fill="#f59e0b">
          <title>${d.day} Payouts: ${money(d.payouts)}</title>
        </rect>
        <!-- X Axis Label -->
        <text x="${x + colWidth / 2}" y="${chartHeight - 8}" text-anchor="middle" font-size="9" font-weight="600" fill="#64748b">${dayLabel}</text>
      </g>
    `;
  });

  chartEl.innerHTML = `
    <div style="overflow-x:auto;padding-bottom:0.5rem;">
      <svg viewBox="0 0 ${chartWidth} ${chartHeight}" style="min-width:${chartWidth}px;height:${chartHeight}px;">
        <!-- Grid horizontal lines -->
        <line x1="0" y1="${chartHeight - 25}" x2="${chartWidth}" y2="${chartHeight - 25}" stroke="#e2e8f0" stroke-width="1"/>
        <line x1="0" y1="${(chartHeight - 25) / 2}" x2="${chartWidth}" y2="${(chartHeight - 25) / 2}" stroke="#f1f5f9" stroke-dasharray="4 4" stroke-width="1"/>
        ${columnsSvg}
      </svg>
    </div>
    <div class="chart-legend-row" style="margin-top:0.75rem;padding-top:0.6rem;border-top:1px solid var(--line);">
      <span class="legend-chip in"><span class="dot"></span>Deposits</span>
      <span class="legend-chip stake"><span class="dot"></span>Stakes</span>
      <span class="legend-chip out"><span class="dot"></span>Payouts</span>
    </div>
  `;
}

async function loadAviatorEconomy() {
  const el = document.getElementById("economy-aviator-stats");
  if (!el) return;
  try {
    const stats = await api("/api/admin/aviator/stats");
    const life = (stats && stats.lifetime) || {};
    const today = (stats && stats.today) || {};
    const netMargin = Number(life.total_wagered || 0) - Number(life.total_paid_out || 0);
    const betCount = Number(life.bet_count || 0);
    const winCount = Number(life.win_count || 0);
    const winRate = betCount > 0 ? `${((winCount / betCount) * 100).toFixed(1)}%` : "—";

    el.innerHTML = [
      { label: "Total wagered", value: money(life.total_wagered || 0), accent: "var(--info)" },
      { label: "Total paid out", value: money(life.total_paid_out || 0), accent: "var(--gold)" },
      { label: "Net house margin", value: money(netMargin), accent: netMargin >= 0 ? "var(--pos)" : "var(--neg)" },
      { label: "Lifetime bets", value: `${betCount}`, accent: "var(--text)" },
      { label: "Win rate", value: winRate, accent: "var(--pos)" },
      { label: "Unique players", value: `${life.unique_players || 0}`, accent: "var(--text)" },
      { label: "House Edge", value: `${stats?.house_edge_percent ?? 4}%`, accent: "var(--gold)" },
      { label: "Bets today", value: `${today.bet_count || 0}`, accent: "var(--info)" },
      { label: "Wagered today", value: money(today.total_wagered || 0), accent: "var(--info)" },
      { label: "Access", value: stats?.admin_only_mode ? "Admin-only" : "Public", accent: stats?.admin_only_mode ? "var(--warn)" : "var(--pos)" },
      { label: "Status", value: stats?.enabled !== false ? "Enabled" : "Disabled", accent: stats?.enabled !== false ? "var(--pos)" : "var(--neg)" },
    ].map((k) => `
      <div class="stat-card" style="border-left-color:${k.accent};">
        <div class="stat-label">${k.label}</div>
        <div class="stat-value" style="color:${k.accent};font-size:1rem;">${k.value}</div>
      </div>
    `).join("");
  } catch (e) {
    if (el) el.innerHTML = emptyState("✈️", "Couldn't load Aviator stats.");
  }
}

async function loadSlotsEconomy() {
  const el = document.getElementById("economy-slots-stats");
  if (!el) return;
  try {
    const stats = await api("/api/admin/slots/stats");
    const life = (stats && stats.lifetime) || {};
    const today = (stats && stats.today) || {};
    const netMargin = Number(life.total_wagered || 0) - Number(life.total_paid_out || 0);
    const spinCount = Number(life.spin_count || 0);
    const winCount = Number(life.win_count || 0);
    const winRate = spinCount > 0 ? `${((winCount / spinCount) * 100).toFixed(1)}%` : "—";

    el.innerHTML = [
      { label: "Total wagered", value: money(life.total_wagered || 0), accent: "var(--info)" },
      { label: "Total paid out", value: money(life.total_paid_out || 0), accent: "var(--gold)" },
      { label: "Net house margin", value: money(netMargin), accent: netMargin >= 0 ? "var(--pos)" : "var(--neg)" },
      { label: "Outstanding bonus liability", value: money(stats?.total_bonus_liability || 0), accent: "var(--accent)" },
      { label: "Lifetime spins", value: `${spinCount}`, accent: "var(--text)" },
      { label: "Win rate", value: winRate, accent: "var(--pos)" },
      { label: "Unique players", value: `${life.unique_players || 0}`, accent: "var(--text)" },
      { label: "Estimated RTP", value: `${stats?.estimated_rtp ?? "—"}%`, accent: "var(--gold)" },
      { label: "Spins today", value: `${today.spin_count || 0}`, accent: "var(--info)" },
      { label: "Wagered today", value: money(today.total_wagered || 0), accent: "var(--info)" },
      { label: "Access", value: stats?.admin_only_mode ? "Admin-only" : "Public", accent: stats?.admin_only_mode ? "var(--warn)" : "var(--pos)" },
      { label: "Status", value: stats?.enabled !== false ? "Enabled" : "Disabled", accent: stats?.enabled !== false ? "var(--pos)" : "var(--neg)" },
    ].map((k) => `
      <div class="stat-card" style="border-left-color:${k.accent};">
        <div class="stat-label">${k.label}</div>
        <div class="stat-value" style="color:${k.accent};font-size:1rem;">${k.value}</div>
      </div>
    `).join("");
  } catch (e) {
    if (el) el.innerHTML = emptyState("🎰", "Couldn't load Fruit Slots stats.");
  }
}

async function loadKenoEconomy() {
  const el = document.getElementById("economy-keno-stats");
  if (!el) return;
  try {
    const stats = await api("/api/admin/keno/stats");
    const life = (stats && stats.lifetime) || {};
    const today = (stats && stats.today) || {};
    const netMargin = Number(life.total_wagered || 0) - Number(life.total_paid_out || 0);
    const ticketCount = Number(life.ticket_count || 0);
    const winCount = Number(life.win_count || 0);
    const winRate = ticketCount > 0 ? `${((winCount / ticketCount) * 100).toFixed(1)}%` : "—";
    const avgRtp = kenoAverageRtp(stats?.estimated_rtp);

    el.innerHTML = [
      { label: "Total wagered", value: money(life.total_wagered || 0), accent: "var(--info)" },
      { label: "Total paid out", value: money(life.total_paid_out || 0), accent: "var(--gold)" },
      { label: "Net house margin", value: money(netMargin), accent: netMargin >= 0 ? "var(--pos)" : "var(--neg)" },
      { label: "Outstanding bonus liability", value: money(stats?.total_bonus_liability || 0), accent: "var(--accent)" },
      { label: "Lifetime tickets", value: `${ticketCount}`, accent: "var(--text)" },
      { label: "Win rate", value: winRate, accent: "var(--pos)" },
      { label: "Unique players", value: `${life.unique_players || 0}`, accent: "var(--text)" },
      { label: "Avg. estimated RTP", value: `${avgRtp}%`, accent: "var(--gold)" },
      { label: "Tickets today", value: `${today.ticket_count || 0}`, accent: "var(--info)" },
      { label: "Wagered today", value: money(today.total_wagered || 0), accent: "var(--info)" },
      { label: "Access", value: stats?.admin_only_mode ? "Admin-only" : "Public", accent: stats?.admin_only_mode ? "var(--warn)" : "var(--pos)" },
      { label: "Status", value: stats?.enabled !== false ? "Enabled" : "Disabled", accent: stats?.enabled !== false ? "var(--pos)" : "var(--neg)" },
    ].map((k) => `
      <div class="stat-card" style="border-left-color:${k.accent};">
        <div class="stat-label">${k.label}</div>
        <div class="stat-value" style="color:${k.accent};font-size:1rem;">${k.value}</div>
      </div>
    `).join("");
  } catch (e) {
    if (el) el.innerHTML = emptyState("🎱", "Couldn't load Keno Master stats.");
  }
}

function renderLeaderList(kind, rows) {
  const el = document.getElementById(`economy-top-${kind}`);
  if (!el) return;
  if (!rows || !rows.length) { el.innerHTML = emptyState(kind === "depositors" ? "💳" : "🏆", `No ${kind === "depositors" ? "deposit" : "win"} data yet.`); return; }
  el.innerHTML = rows.map((p, i) => {
    const isDep = kind === "depositors";
    const amount = isDep ? p.total_deposited : p.total_won;
    const count = isDep ? p.deposit_count : p.win_count;
    return recordCard({
      clickable: true,
      extraAttrs: `data-action="load-user-economy" data-id="${escapeHtml(p.player_id)}"`,
      statusHtml: `<span class="leader-rank">${i + 1}</span>`,
      title: `${escapeHtml(p.display_name)} ${tgCopyChip(p.telegram_id)}`,
      meta: [`${money(amount)}`, `${count} ${isDep ? "deposits" : "wins"}`],
    });
  }).join("");
}

function wireLeaderToggle() {
  document.querySelectorAll("[data-leader-tab]").forEach((btn) => {
    if (btn._wired) return;
    btn._wired = true;
    btn.addEventListener("click", () => {
      state.currentLeaderTab = btn.dataset.leaderTab;
      document.querySelectorAll("[data-leader-tab]").forEach((b) => b.classList.toggle("active", b === btn));
      document.getElementById("economy-top-depositors").classList.toggle("hidden", state.currentLeaderTab !== "depositors");
      document.getElementById("economy-top-winners").classList.toggle("hidden", state.currentLeaderTab !== "winners");
    });
  });
}

function wireEconomySearch() {
  const searchBtn = document.getElementById("economy-user-load-btn");
  const searchInput = document.getElementById("economy-user-search");
  if (searchBtn && searchInput && !searchBtn._wired) {
    searchBtn._wired = true;
    searchBtn.addEventListener("click", () => { const q = searchInput.value.trim(); if (q) loadUserEconomy(q); });
    searchInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter") { const q = searchInput.value.trim(); if (q) loadUserEconomy(q); }
    });
  }
}

const TRANSACTION_TYPE_LABELS = {
  top_up_pending:      { label: "Deposit (pending)", icon: "⏳", color: "var(--warn)" },
  top_up_approved:     { label: "Deposit",            icon: "💳", color: "var(--pos)" },
  top_up_rejected:     { label: "Deposit rejected",   icon: "🚫", color: "var(--neg)" },
  withdrawal_pending:  { label: "Withdrawal (pending)", icon: "⏳", color: "var(--warn)" },
  withdrawal_approved: { label: "Withdrawal",         icon: "🏧", color: "var(--neg)" },
  withdrawal_rejected: { label: "Withdrawal rejected", icon: "🚫", color: "var(--neg)" },
  game_stake:          { label: "Game stake",         icon: "🎯", color: "var(--info)" },
  stake_refund:        { label: "Stake refund",       icon: "↩️", color: "var(--info)" },
  win_payout:          { label: "Win payout",         icon: "🏆", color: "var(--gold)" },
  free_credit:         { label: "Free credit",        icon: "🎁", color: "var(--accent)" },
  referral_bonus:      { label: "Referral bonus",     icon: "🤝", color: "var(--pos)" },
  admin_adjustment:    { label: "Admin adjustment",   icon: "🛠️", color: "var(--text-dim)" },
  account_link_merge:  { label: "Account merge",      icon: "🔗", color: "var(--text-dim)" },
};

async function loadUserEconomy(playerIdOrName) {
  const histEl = document.getElementById("economy-user-history");
  if (!histEl) return;
  histEl.innerHTML = `<p class="muted">Loading…</p>`;
  const searchInput = document.getElementById("economy-user-search");
  if (searchInput && searchInput.value !== playerIdOrName) searchInput.value = playerIdOrName;

  try {
    const data = await api(`/api/admin/economy/user/${encodeURIComponent(playerIdOrName)}`);
    const txns = data.transactions || [];
    if (!txns.length) {
      histEl.innerHTML = `<div class="section-card">${emptyState("🔍", `No transactions found for ${escapeHtml(data.display_name)}.`)}</div>`;
      return;
    }
    const positiveTypes = new Set(["top_up_approved", "win_payout", "free_credit", "referral_bonus", "stake_refund"]);
    histEl.innerHTML = `
      <div class="section-card">
        <div class="section-title">${escapeHtml(data.display_name)} ${tgCopyChip(data.telegram_id)}</div>
        <div>${txns.map((t) => {
          const meta = TRANSACTION_TYPE_LABELS[t.type] || { label: t.type, icon: "•", color: "var(--text-dim)" };
          const isPos = positiveTypes.has(t.type);
          const amt = `${isPos ? "+" : "−"}${Math.abs(t.amount).toLocaleString()} ETB`;
          const when = t.created_at ? new Date(t.created_at).toLocaleString() : "—";
          return `
            <div class="ledger-row">
              <div class="ledger-icon" style="background:color-mix(in srgb, ${meta.color} 18%, transparent); color:${meta.color};">${meta.icon}</div>
              <div class="ledger-body">
                <div class="ledger-type">${escapeHtml(meta.label)}${t.note ? ` <span class="muted small">— ${escapeHtml(t.note)}</span>` : ""}</div>
                <div class="ledger-time">${when}${t.payment_method ? ` · ${escapeHtml(t.payment_method)}` : ""}</div>
              </div>
              <div class="ledger-amount" style="color:${isPos ? "var(--pos)" : "var(--neg)"};">${amt}</div>
            </div>
          `;
        }).join("")}</div>
      </div>
    `;
  } catch (e) {
    histEl.innerHTML = `<p class="muted">Could not load history: ${escapeHtml(e.message)}</p>`;
  }
}

function wireReferralToolbar() {
  const btn = document.getElementById("referrals-toggle-all-btn");
  if (!btn || btn.dataset.wired) return;
  btn.dataset.wired = "true";
  btn.addEventListener("click", () => {
    const isCollapsed = btn.dataset.state !== "expanded";
    document.querySelectorAll(".referral-tree-container").forEach((el) => {
      el.classList.toggle("hidden", !isCollapsed);
    });
    document.querySelectorAll(".btn-expand-ref").forEach((b) => {
      b.classList.toggle("expanded", isCollapsed);
      b.setAttribute("aria-expanded", isCollapsed ? "true" : "false");
    });
    btn.dataset.state = isCollapsed ? "expanded" : "collapsed";
    const txt = document.getElementById("referrals-toggle-all-txt");
    if (txt) txt.textContent = isCollapsed ? "Collapse All" : "Expand All";
  });
}

/* ===========================================================================
   Referrals
   =========================================================================== */
async function loadReferrals() {
  try {
    const data = await api("/api/admin/referrals");
    const summaryEl = document.getElementById("referrals-summary");
    if (summaryEl) {
      summaryEl.innerHTML = [
        { label: "Total referrers", value: data.total_referrers ?? 0 },
        { label: "Total referred", value: data.total_referred_users ?? 0 },
        { label: "Bonus per invite", value: money(data.bonus_per_referral || 0) },
        { label: "Max per user", value: data.max_referrals_per_user ?? 10 },
      ].map((s) => `<div class="stat-card"><div class="stat-label">${s.label}</div><div class="stat-value">${s.value}</div></div>`).join("");
    }

    const badge = document.getElementById("referrals-count-badge");
    if (badge) {
      badge.textContent = `${(data.referrals || []).length} Referrers · ${data.total_referred_users || 0} Referees`;
    }

    wireReferralToolbar();

    const list = document.getElementById("referrals-list");
    if (!data.referrals || !data.referrals.length) {
      list.innerHTML = emptyState("🤝", "No referrals registered yet.");
      return;
    }

    list.innerHTML = data.referrals.map((r) => {
      const users = Array.isArray(r.referred_users) ? r.referred_users : [];
      const awardedCount = users.filter((u) => u.awarded).length;
      const overCapCount = users.length - awardedCount;
      const totalBonus = users.filter((u) => u.awarded).reduce((acc, u) => acc + (u.bonus_amount || 0), 0);
      const refKey = escapeHtml(String(r.referrer_id || r.referrer_telegram_id || Math.random()));
      const initial = escapeHtml((r.referrer_name || "U")[0].toUpperCase());

      const treeMesh = users.length ? `
        <div id="ref-tree-${refKey}" class="referral-tree-container hidden">
          <div class="referral-tree-header">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"></path><circle cx="9" cy="7" r="4"></circle><path d="M23 21v-2a4 4 0 0 0-3-3.87"></path><path d="M16 3.13a4 4 0 0 1 0 7.75"></path></svg>
            <span>Referral Network Hierarchy · ${users.length} direct referee${users.length === 1 ? "" : "s"}</span>
          </div>
          <div class="referral-tree-root">
            <span>👑 Root Inviter: ${escapeHtml(r.referrer_name)}</span>
            <span class="muted small">(TG ${escapeHtml(String(r.referrer_telegram_id || "—"))})</span>
          </div>
          <div class="referral-tree-stem"></div>
          <div class="referral-tree-mesh">
            ${users.map((u) => {
              const uInitial = escapeHtml((u.display_name || "P")[0].toUpperCase());
              const dateStr = u.joined_at ? new Date(u.joined_at).toLocaleDateString() : "—";
              return `
                <div class="ref-child-card">
                  <div class="ref-child-left">
                    <div class="ref-child-avatar">${uInitial}</div>
                    <div class="ref-child-details">
                      <strong title="${escapeHtml(u.display_name)}">${escapeHtml(u.display_name)}</strong>
                      <span>Joined ${dateStr}</span>
                    </div>
                  </div>
                  <div class="ref-child-status">
                    <span class="pill ${u.awarded ? "approved" : "waiting"}" style="font-size:0.65rem;">
                      ${u.awarded ? `+${money(u.bonus_amount || 0)}` : "Over Cap"}
                    </span>
                  </div>
                </div>
              `;
            }).join("")}
          </div>
        </div>
      ` : `
        <div id="ref-tree-${refKey}" class="referral-tree-container hidden">
          <p class="muted small" style="margin:0.25rem 0;">No joined referees registered under this link yet.</p>
        </div>
      `;

      return `
        <div class="record-card" data-ref-card="${refKey}">
          <div class="referral-card-summary">
            <div class="referral-user-meta">
              <div class="referral-avatar-root">${initial}</div>
              <div class="referral-user-info">
                <strong>${escapeHtml(r.referrer_name)}</strong>
                <span>${tgCopyChip(r.referrer_telegram_id)} · ${r.total_referrals}/${data.max_referrals_per_user || 10} invites</span>
              </div>
            </div>
            <div class="referral-card-actions">
              <span class="pill approved">${awardedCount} Awarded</span>
              ${overCapCount > 0 ? `<span class="pill warning">${overCapCount} Over Cap</span>` : ""}
              <span class="rc-amount pos">+${money(totalBonus)}</span>
              <button type="button" class="btn-expand-ref" data-ref-toggle="${refKey}" aria-expanded="false">
                <span>View (${users.length})</span>
                <span class="chevron">▼</span>
              </button>
            </div>
          </div>
          ${treeMesh}
        </div>
      `;
    }).join("");
  } catch (err) {
    document.getElementById("referrals-list").innerHTML = `<p class="muted">Could not load referrals: ${escapeHtml(err.message)}</p>`;
  }
}

document.addEventListener("click", (e) => {
  const toggleBtn = e.target.closest("[data-ref-toggle]");
  if (toggleBtn) {
    e.stopPropagation();
    const key = toggleBtn.dataset.refToggle;
    const tree = document.getElementById(`ref-tree-${key}`);
    if (tree) {
      const isHidden = tree.classList.contains("hidden");
      tree.classList.toggle("hidden", !isHidden);
      toggleBtn.classList.toggle("expanded", isHidden);
      toggleBtn.setAttribute("aria-expanded", isHidden ? "true" : "false");
    }
    return;
  }
  const refCardSummary = e.target.closest(".referral-card-summary");
  if (refCardSummary && !e.target.closest("button") && !e.target.closest(".tg-copy")) {
    const toggleBtnInCard = refCardSummary.querySelector("[data-ref-toggle]");
    if (toggleBtnInCard) toggleBtnInCard.click();
  }
});

/* ===========================================================================
   Row action delegation — one listener for every card button in the app
   =========================================================================== */
document.addEventListener("click", async (e) => {
  const btn = e.target.closest("[data-action]");
  if (!btn) return;
  const { action, id, tg: tgId } = btn.dataset;

  if (action === "copy-tg") {
    e.stopPropagation();
    if (tgId) {
      navigator.clipboard.writeText(String(tgId))
        .then(() => toast(`Copied Telegram ID: ${tgId}`, "success"))
        .catch(() => toast(`Telegram ID: ${tgId}`, "info"));
    }
    return;
  }
  if (action === "load-user-economy") { loadUserEconomy(id); return; }
  if (action === "manage-user") { const u = findUserById(id); if (u) openUserManageModal(u); return; }
  if (action === "terminate-game") { terminateGame(id, btn); return; }
  if (action === "delete-game") { deleteGame(id, btn); return; }
  if (action === "edit-method") {
    const m = _paymentMethods.find((x) => x.id === id);
    if (m) {
      document.getElementById("pm-id").value = m.id;
      document.getElementById("pm-key").value = m.key;
      document.getElementById("pm-name").value = m.name;
      document.getElementById("pm-account").value = m.account_info;
      document.getElementById("pm-holder").value = m.account_holder || "";
      document.getElementById("pm-instructions").value = m.instructions || "";
      document.getElementById("pm-active").checked = m.active;
      document.getElementById("pm-deposit").checked = m.supports_deposit;
      document.getElementById("pm-withdrawal").checked = m.supports_withdrawal;
      document.getElementById("tab-payments").scrollIntoView({ behavior: "smooth" });
    }
    return;
  }

  // Approve/reject actions disable the card's buttons immediately to
  // prevent a double-submit, then replace them with a decided-state note.
  const card = btn.closest(".record-card");
  const actionsDiv = card?.querySelector(".rc-actions");
  if (actionsDiv) actionsDiv.querySelectorAll("button").forEach((b) => { b.disabled = true; });

  try {
    if (action === "approve-deposit") {
      await api(`/api/admin/deposits/${id}/approve`, { method: "POST" });
      toast("Deposit approved ✅", "success");
      await loadDeposits();
    }
    if (action === "reject-deposit") {
      await api(`/api/admin/deposits/${id}/reject`, { method: "POST", body: "{}" });
      toast("Deposit rejected", "success");
      await loadDeposits();
    }
    if (action === "approve-withdrawal") {
      await api(`/api/admin/withdrawals/${id}/approve`, { method: "POST" });
      toast("Withdrawal marked paid ✅", "success");
      await loadWithdrawals();
    }
    if (action === "reject-withdrawal") {
      await api(`/api/admin/withdrawals/${id}/reject`, { method: "POST", body: "{}" });
      toast("Withdrawal rejected & refunded", "success");
      await loadWithdrawals();
    }
    if (action === "delete-method") { await api(`/api/admin/payment-methods/${id}`, { method: "DELETE" }); await loadPaymentMethods(); toast("Payment method deleted", "success"); }
    if (action === "remove-admin")  { await api(`/api/admin/admins/${id}`, { method: "DELETE" }); await loadAdmins(); toast("Admin removed", "success"); }
  } catch (err) {
    if (actionsDiv) actionsDiv.querySelectorAll("button").forEach((b) => { b.disabled = false; });
    toast(err.message, "error");
  }
});

/* ===========================================================================
   Bootstrap
   =========================================================================== */
/* ===========================================================================
   Bootstrap & Modern MFA Login Screen
   =========================================================================== */
function renderModernMfaLogin() {
  const loginScreen = document.getElementById("login-screen");
  if (!loginScreen) return;
  loginScreen.innerHTML = "";

  if (!state.inTelegram) {
    loginScreen.innerHTML = `
      <div class="panel-card telegram-required-card">
        <div class="mfa-badge">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
            <rect x="3" y="11" width="18" height="11" rx="2" ry="2"></rect>
            <path d="M7 11V7a5 5 0 0 1 10 0v4"></path>
          </svg>
        </div>
        <h2>Telegram Required</h2>
        <p class="muted">For security, the Safric Admin operations panel is accessible only via the official Telegram Mini App.</p>
      </div>
    `;
    return;
  }

  const card = document.createElement("div");
  card.className = "panel-card";

  card.innerHTML = `
    <div class="mfa-badge">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
        <rect x="3" y="11" width="18" height="11" rx="2" ry="2"></rect>
        <path d="M7 11V7a5 5 0 0 1 10 0v4"></path>
      </svg>
    </div>
    <h2>Admin Verification</h2>
    <p class="muted">Enter the 6-digit code from your two-factor authenticator app.</p>
    
    <div class="mfa-quick-actions">
      <button type="button" id="mfa-paste-btn" class="paste-code-btn" title="Paste 6-digit code from clipboard">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
          <path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"></path>
          <rect x="8" y="2" width="8" height="4" rx="1" ry="1"></rect>
        </svg>
        <span>Paste Code</span>
      </button>
      <span id="mfa-auto-pasted-pill" class="auto-pasted-pill hidden">✨ Auto-pasted</span>
    </div>

    <form id="mfa-form" class="login-form" novalidate>
      <div class="otp-container">
        <div id="otp-inputs-group" class="otp-inputs">
          <input class="otp-box" type="text" inputmode="numeric" pattern="[0-9]*" maxlength="1" data-index="0" autocomplete="one-time-code" aria-label="Digit 1" autofocus>
          <input class="otp-box" type="text" inputmode="numeric" pattern="[0-9]*" maxlength="1" data-index="1" autocomplete="off" aria-label="Digit 2">
          <input class="otp-box" type="text" inputmode="numeric" pattern="[0-9]*" maxlength="1" data-index="2" autocomplete="off" aria-label="Digit 3">
          <input class="otp-box" type="text" inputmode="numeric" pattern="[0-9]*" maxlength="1" data-index="3" autocomplete="off" aria-label="Digit 4">
          <input class="otp-box" type="text" inputmode="numeric" pattern="[0-9]*" maxlength="1" data-index="4" autocomplete="off" aria-label="Digit 5">
          <input class="otp-box" type="text" inputmode="numeric" pattern="[0-9]*" maxlength="1" data-index="5" autocomplete="off" aria-label="Digit 6">
        </div>
      </div>

      <button type="submit" id="otp-submit-button" class="otp-submit-btn counting" disabled>
        6 digits left
      </button>

      <p id="totp-error" class="error-text" role="alert"></p>
    </form>
  `;

  loginScreen.appendChild(card);

  const boxes = card.querySelectorAll(".otp-box");
  const inputsGroup = card.querySelector("#otp-inputs-group");
  const form = card.querySelector("#mfa-form");
  const submitBtn = card.querySelector("#otp-submit-button");
  const errorEl = card.querySelector("#totp-error");
  const pasteBtn = card.querySelector("#mfa-paste-btn");
  const autoPill = card.querySelector("#mfa-auto-pasted-pill");

  let isSubmitting = false;
  let lastAttemptedCode = "";

  function getCode() {
    return Array.from(boxes).map(b => b.value).join("");
  }

  function clearError() {
    errorEl.textContent = "";
    inputsGroup.classList.remove("has-error", "shake");
  }

  function updateUI() {
    const code = getCode();
    boxes.forEach(b => {
      b.classList.toggle("filled", b.value.length > 0);
    });

    if (isSubmitting) {
      submitBtn.className = "otp-submit-btn loading";
      submitBtn.disabled = true;
      submitBtn.innerHTML = `<span class="spinner"></span> Verifying...`;
      return;
    }

    if (code.length === 6) {
      submitBtn.className = "otp-submit-btn ready";
      submitBtn.disabled = false;
      submitBtn.textContent = "Verify and continue →";
    } else {
      const remaining = 6 - code.length;
      submitBtn.className = "otp-submit-btn counting";
      submitBtn.disabled = true;
      submitBtn.textContent = `${remaining} digit${remaining === 1 ? "" : "s"} left`;
    }
  }

  async function triggerSubmit(codeToVerify) {
    const code = codeToVerify || getCode();
    if (code.length !== 6 || isSubmitting) return;

    clearError();
    isSubmitting = true;
    lastAttemptedCode = code;
    updateUI();

    try {
      await login(code);
    } catch (err) {
      isSubmitting = false;
      errorEl.textContent = err.message || "Invalid authenticator code. Please try again.";
      inputsGroup.classList.add("has-error", "shake");
      setTimeout(() => inputsGroup.classList.remove("shake"), 450);
      updateUI();
      if (boxes[0]) {
        boxes[0].focus();
        boxes[0].select();
      }
    }
  }

  function fillDigits(digits, autoSubmit = true) {
    clearError();
    const cleanDigits = String(digits).replace(/\D/g, "").slice(0, 6);
    if (!cleanDigits) return;

    for (let i = 0; i < 6; i++) {
      boxes[i].value = cleanDigits[i] || "";
    }
    updateUI();

    const targetFocus = Math.min(cleanDigits.length, 5);
    boxes[targetFocus]?.focus();

    if (cleanDigits.length === 6 && autoSubmit) {
      setTimeout(() => triggerSubmit(cleanDigits), 50);
    }
  }

  boxes.forEach((box, index) => {
    box.addEventListener("input", (e) => {
      clearError();
      const val = box.value;
      const digits = val.replace(/\D/g, "");

      if (digits.length > 1) {
        fillDigits(digits, true);
        return;
      }

      box.value = digits;
      updateUI();

      if (digits.length === 1 && index < 5) {
        boxes[index + 1].focus();
      }

      if (getCode().length === 6) {
        triggerSubmit();
      }
    });

    box.addEventListener("keydown", (e) => {
      if (e.key === "Backspace") {
        clearError();
        if (box.value === "" && index > 0) {
          boxes[index - 1].focus();
          boxes[index - 1].value = "";
          updateUI();
        } else {
          box.value = "";
          updateUI();
        }
      } else if (e.key === "ArrowLeft" && index > 0) {
        boxes[index - 1].focus();
      } else if (e.key === "ArrowRight" && index < 5) {
        boxes[index + 1].focus();
      } else if (e.key === "Enter") {
        e.preventDefault();
        triggerSubmit();
      }
    });

    box.addEventListener("paste", (e) => {
      e.preventDefault();
      const pasted = (e.clipboardData || window.clipboardData)?.getData("text") || "";
      const clean = pasted.replace(/\D/g, "").slice(0, 6);
      if (clean) {
        fillDigits(clean, true);
      }
    });

    box.addEventListener("focus", () => {
      box.select();
    });
  });

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    triggerSubmit();
  });

  pasteBtn?.addEventListener("click", async () => {
    try {
      if (!navigator.clipboard?.readText) {
        toast("Clipboard access not supported. Please paste manually.", "error");
        return;
      }
      const text = await navigator.clipboard.readText();
      const digits = text.replace(/\D/g, "").slice(0, 6);
      if (digits.length === 6) {
        fillDigits(digits, true);
        if (autoPill) {
          autoPill.classList.remove("hidden");
          setTimeout(() => autoPill.classList.add("hidden"), 2500);
        }
      } else if (digits.length > 0) {
        fillDigits(digits, false);
      } else {
        errorEl.textContent = "No valid 6-digit code found in clipboard.";
      }
    } catch {
      toast("Please allow clipboard permission or paste with Ctrl+V / Cmd+V", "info");
      boxes[0]?.focus();
    }
  });

  let focusCheckTimeout = null;
  async function checkClipboardOnReturn() {
    if (isSubmitting || document.hidden || document.getElementById("login-screen").classList.contains("hidden")) {
      return;
    }
    if (!navigator.clipboard?.readText) return;

    try {
      const text = await navigator.clipboard.readText();
      const digits = text.trim().replace(/\D/g, "");
      if (digits.length === 6 && digits !== lastAttemptedCode && digits !== getCode()) {
        fillDigits(digits, true);
        if (autoPill) {
          autoPill.classList.remove("hidden");
          setTimeout(() => autoPill.classList.add("hidden"), 3000);
        }
      }
    } catch {
      // Ignore background permission restrictions silently
    }
  }

  window.addEventListener("focus", () => {
    clearTimeout(focusCheckTimeout);
    focusCheckTimeout = setTimeout(checkClipboardOnReturn, 180);
  });

  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) {
      clearTimeout(focusCheckTimeout);
      focusCheckTimeout = setTimeout(checkClipboardOnReturn, 180);
    }
  });

  updateUI();
  setTimeout(() => boxes[0]?.focus(), 120);
}

async function main() {
  wireNav();
  wireTopbarRefresh();
  wireAuditFilterButtons();
  wireUserManageModal();
  wireCommandCenter();
  document.getElementById("logout-btn")?.addEventListener("click", logout);
  document.getElementById("sidebar-logout-btn")?.addEventListener("click", logout);

  try {
    const me = await api("/api/admin/me");
    if (me && me.is_admin) {
      await establishAdminSession(me);
      return;
    }
  } catch (err) {
    // Active session does not exist or expired; proceed to show MFA login form
  }

  renderModernMfaLogin();
}

main();

