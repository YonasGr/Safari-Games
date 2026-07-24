const tg = window.Telegram?.WebApp;
tg?.ready();
tg?.expand();

const state = { isSuperAdmin: false, inTelegram: !!tg?.initData };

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

async function login(totpCode) {
  if (!state.inTelegram || !tg?.initData) throw new Error("The admin panel can only be opened from Telegram.");
  const me = await api("/api/admin/login", {
    method: "POST",
    headers: { "X-Telegram-Init-Data": tg.initData },
    body: JSON.stringify({ totp_code: totpCode }),
  });
  state.isSuperAdmin = me.is_super_admin;
  document.getElementById("login-screen").classList.add("hidden");
  document.getElementById("admin-shell").classList.remove("hidden");

  const badgeText = state.isSuperAdmin ? "Super Admin" : "Admin";
  document.getElementById("role-badge").textContent = badgeText;
  const mobileBadge = document.getElementById("role-badge-mobile");
  if (mobileBadge) mobileBadge.textContent = badgeText;

  document.querySelectorAll(".super-only").forEach((el) => el.classList.toggle("hidden", !state.isSuperAdmin));
  // Load the visible overview first.  Eagerly fetching every admin tab used
  // to trigger large directory/history/referral requests on every login and
  // compete directly with live games for the single API process.
  await loadOverviewStats();
  startLiveTabPolling();
}

async function logout() {
  await fetch("/api/admin/logout", { method: "POST", credentials: "same-origin" });
  location.reload();
}

// Tabs like "games" and "dashboard" reflect state that changes constantly
// while players are actually playing (a round ending, a new one starting).
// The old load-once-per-session behavior below meant an admin who opened
// the Games tab early in the day would keep looking at that same stale
// snapshot indefinitely - "recent games" silently stopped being recent.
// These two always refetch on tab switch, and poll quietly while they're
// the active tab.
const LIVE_TABS = new Set(["dashboard", "games", "economy"]);
const LIVE_TAB_POLL_MS = 8000;
let liveTabPollTimer = null;

function startLiveTabPolling() {
  clearInterval(liveTabPollTimer);
  liveTabPollTimer = setInterval(() => {
    if (document.hidden) return;
    const activeTab = document.querySelector(".nav-item.active")?.dataset.tab;
    if (!LIVE_TABS.has(activeTab)) return;
    const loader = activeTab === "dashboard" ? loadOverviewStats
                 : activeTab === "economy"   ? loadEconomy
                 : loadGames;
    loader().catch(() => {}); // background refresh - a failed tick just tries again next interval
  }, LIVE_TAB_POLL_MS);
}

// --- Navigation ---
function wireNav() {
  const sidebar = document.getElementById("admin-sidebar");
  const overlay = document.getElementById("sidebar-overlay");

  const closeSidebar = () => {
    sidebar.classList.remove("open");
    overlay.classList.remove("open");
  };

  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".nav-item").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      document.getElementById(`tab-${btn.dataset.tab}`).classList.add("active");
      if (LIVE_TABS.has(btn.dataset.tab)) {
        const loader = btn.dataset.tab === "dashboard" ? loadOverviewStats
                     : btn.dataset.tab === "economy"   ? loadEconomy
                     : loadGames;
        loader().catch((err) => toast(err.message || "Failed to load data", "error"));
      } else {
        loadTab(btn.dataset.tab);
      }
      if (window.innerWidth <= 992) closeSidebar();
    });
  });

  document.getElementById("menu-toggle")?.addEventListener("click", () => {
    sidebar.classList.add("open");
    overlay.classList.add("open");
  });

  overlay?.addEventListener("click", closeSidebar);
}

const loadedTabs = new Set(["dashboard"]);
function loadTab(tab) {
  if (loadedTabs.has(tab)) return;
  loadedTabs.add(tab);
  const loaders = {
    dashboard: loadOverviewStats,
    deposits: loadDeposits,
    withdrawals: loadWithdrawals,
    payments: loadPaymentMethods,
    users: loadUsers,
    games: loadGames,
    economy: loadEconomy,
    referrals: loadReferrals,
    broadcast: () => Promise.resolve(),
    admins: () => Promise.all([loadAdmins(), loadSuperAdminPanel()]),
    settings: loadSettings,
  };
  loaders[tab]?.().catch((err) => toast(err.message || "Failed to load data", "error"));
}

// ── Per-tab refresh controls ───────────────────────────────────────
function wireRefreshButtons() {
  const loaders = {
    dashboard: loadOverviewStats,
    deposits: loadDeposits,
    withdrawals: loadWithdrawals,
    payments: loadPaymentMethods,
    games: loadGames,
    users: loadUsers,
    economy: loadEconomy,
    referrals: loadReferrals,
    broadcast: () => Promise.resolve(),
    admins: () => Promise.all([loadAdmins(), loadSuperAdminPanel()]),
    settings: loadSettings,
  };
  const buttons = [
    ...document.querySelectorAll("[data-refresh-tab]"),
    document.getElementById("refresh-deposits-btn"),
    document.getElementById("refresh-withdrawals-btn"),
  ].filter(Boolean);
  buttons.forEach((btn) => btn.addEventListener("click", async () => {
    const tab = btn.dataset.refreshTab || (btn.id === "refresh-deposits-btn" ? "deposits" : "withdrawals");
    const load = loaders[tab];
    if (!load || btn.disabled) return;
    const label = btn.textContent;
    btn.disabled = true;
    btn.classList.add("spinning");
    btn.textContent = "↻";
    try {
      await load();
      toast(`${tab === "dashboard" ? "Dashboard" : tab[0].toUpperCase() + tab.slice(1)} refreshed`, "success");
    } catch (err) {
      toast(err.message || "Failed to refresh data", "error");
    } finally {
      btn.disabled = false;
      btn.classList.remove("spinning");
      btn.textContent = label;
    }
  }));
}

// ── Super Admin Management ─────────────────────────────────────────
async function loadSuperAdminPanel() {
  if (!state.isSuperAdmin) return;
  const container = document.getElementById("super-admin-panel");
  if (!container) return;
  
  try {
    const data = await api("/api/admin/admins");
    const admins = data.admins || [];
    const superAdmins = admins.filter(a => a.is_super_admin);
    const regularAdmins = admins.filter(a => !a.is_super_admin);
    
    // Current super admin info
    let html = `<div class="super-admin-card">
      <div class="super-admin-header">
        <div class="super-admin-avatar">👑</div>
        <div>
          <strong>${superAdmins.length} Super Admin(s)</strong>
          <span class="badge" style="display:inline-block;margin-left:0.5rem;">Super Admin</span>
          <div class="muted small">${superAdmins.map(a => `ID: ${a.telegram_id}`).join(", ")}</div>
        </div>
      </div>`;
    
    if (regularAdmins.length > 0) {
      html += `<div class="super-admin-transfer">
        <label for="promote-select">Promote admin to Super Admin:</label>
        <div class="transfer-row">
          <select id="promote-select" class="admin-select">
            <option value="">— Select admin —</option>
            ${regularAdmins.map(a => `<option value="${a.telegram_id}">${a.telegram_id}</option>`).join("")}
          </select>
          <button id="promote-btn" class="transfer-btn">👑 Promote</button>
        </div>
      </div>`;
    } else {
      html += `<p class="muted small" style="padding:0.75rem 0;">Add another admin first, then promote them here.</p>`;
    }
    
    html += `</div>`;
    container.innerHTML = html;
    
    const promoteBtn = document.getElementById("promote-btn");
    if (promoteBtn) {
      promoteBtn.addEventListener("click", async () => {
        const select = document.getElementById("promote-select");
        const targetId = select.value;
        if (!targetId) { toast("Select an admin first", "error"); return; }
        promoteBtn.disabled = true;
        promoteBtn.textContent = "Promoting...";
        try {
          await api("/api/admin/admins/promote", {
            method: "POST",
            body: JSON.stringify({ telegram_id: targetId }),
          });
          toast("Promoted to Super Admin!", "success");
          await loadAdmins();
          await loadSuperAdminPanel();
        } catch (err) {
          toast(err.message, "error");
        }
        promoteBtn.disabled = false;
        promoteBtn.textContent = "👑 Promote";
      });
    }
  } catch (err) {
    container.innerHTML = `<p class="error-text">Failed to load: ${err.message}</p>`;
  }
}

// --- Deposits ---
state.currentDepositFilter = "pending";
state.currentWithdrawalFilter = "pending";

async function loadDeposits(filter = state.currentDepositFilter) {
  state.currentDepositFilter = filter;
  const endpoint = filter === "pending" ? "/api/admin/deposits/pending" : `/api/admin/deposits/history?status=${filter}`;
  const { deposits } = await api(endpoint);
  const list = document.getElementById("deposits-list");
  list.innerHTML = "";
  if (!deposits || !deposits.length) {
    const p = document.createElement("p");
    p.className = "muted";
    p.textContent = filter === "pending" ? "No pending deposits. ✅" : "No deposit history records found.";
    list.appendChild(p);
    return;
  }
  const frag = document.createDocumentFragment();
  deposits.forEach((d) => {
    const card = document.createElement("div");
    card.className = "data-card";
    card.dataset.id = d.id;

    const info = document.createElement("div");
    info.className = "data-info";
    const primary = document.createElement("div");
    primary.className = "primary";

    let statusPill = "";
    if (d.status === "approved") statusPill = `<span class="state-pill approved">✅ Approved</span> `;
    else if (d.status === "rejected") statusPill = `<span class="state-pill terminated">❌ Rejected</span> `;
    else statusPill = `<span class="state-pill waiting">⏳ Pending</span> `;

    primary.innerHTML = `${statusPill}${escapeHtml(d.player_name)}`;
    const secondary = document.createElement("div");
    secondary.className = "secondary";
    const dateStr = new Date(d.created_at).toLocaleString();
    const adminStr = d.reviewed_by ? ` · Admin: ${escapeHtml(d.reviewed_by)}` : "";
    const noteStr = d.note ? ` · Note: ${escapeHtml(d.note)}` : "";
    secondary.textContent = `${d.amount} ETB via ${d.payment_method} · ${dateStr}${adminStr}${noteStr}`;
    info.append(primary, secondary);

    if (d.payment_verification_url) {
      const urlDiv = document.createElement("div");
      urlDiv.className = "secondary";
      urlDiv.style.marginTop = "4px";
      urlDiv.innerHTML = `🔗 Verification Link: <a href="${escapeHtml(d.payment_verification_url)}" target="_blank" style="color:#60a5fa;text-decoration:underline;">${escapeHtml(d.payment_verification_url)}</a>`;
      info.appendChild(urlDiv);
    }

    if (d.sms_text) {
      const smsDiv = document.createElement("div");
      smsDiv.className = "sms-block";
      smsDiv.style.marginTop = "6px";
      smsDiv.style.padding = "6px 8px";
      smsDiv.style.background = "rgba(255,255,255,0.05)";
      smsDiv.style.borderRadius = "4px";
      smsDiv.style.fontSize = "0.82rem";
      smsDiv.style.fontFamily = "monospace";
      smsDiv.style.whiteSpace = "pre-wrap";
      smsDiv.style.wordBreak = "break-word";
      smsDiv.textContent = d.sms_text;
      info.appendChild(smsDiv);
    }

    if (d.screenshot_url) {
      const a = document.createElement("a");
      a.href = d.screenshot_url;
      a.target = "_blank";
      const img = document.createElement("img");
      img.src = d.screenshot_url;
      img.className = "deposit-thumb";
      img.alt = "Payment screenshot";
      a.appendChild(img);
      info.appendChild(a);
    }
    card.appendChild(info);

    // Check if already processed (status not pending)
    if (d.status && d.status !== "pending") {
      const statusDiv = document.createElement("div");
      statusDiv.className = `action-status ${d.status === "approved" ? "approved" : "rejected"}`;
      const adminLabel = d.reviewed_by ? ` by ${d.reviewed_by}` : "";
      statusDiv.textContent = d.status === "approved" ? `✅ Approved${adminLabel}` : `❌ Rejected${adminLabel}`;
      card.appendChild(statusDiv);
    } else {
      const actions = document.createElement("div");
      actions.className = "data-actions";
      const btnApprove = document.createElement("button");
      btnApprove.className = "btn-approve";
      btnApprove.dataset.action = "approve-deposit";
      btnApprove.dataset.id = d.id;
      btnApprove.textContent = "✅ Approve";
      const btnReject = document.createElement("button");
      btnReject.className = "btn-reject";
      btnReject.dataset.action = "reject-deposit";
      btnReject.dataset.id = d.id;
      btnReject.textContent = "❌ Reject";
      actions.append(btnApprove, btnReject);
      card.appendChild(actions);
    }

    frag.appendChild(card);
  });
  list.appendChild(frag);
}

// --- Withdrawals ---
async function loadWithdrawals(filter = state.currentWithdrawalFilter) {
  state.currentWithdrawalFilter = filter;
  const endpoint = filter === "pending" ? "/api/admin/withdrawals/pending" : `/api/admin/withdrawals/history?status=${filter}`;
  const { withdrawals } = await api(endpoint);
  const list = document.getElementById("withdrawals-list");
  list.innerHTML = "";
  if (!withdrawals || !withdrawals.length) {
    const p = document.createElement("p");
    p.className = "muted";
    p.textContent = filter === "pending" ? "No pending withdrawals. ✅" : "No withdrawal history records found.";
    list.appendChild(p);
    return;
  }
  const frag = document.createDocumentFragment();
  withdrawals.forEach((w) => {
    const card = document.createElement("div");
    card.className = "data-card";
    card.dataset.id = w.id;

    const info = document.createElement("div");
    info.className = "data-info";
    const primary = document.createElement("div");
    primary.className = "primary";

    let statusPill = "";
    if (w.status === "approved") statusPill = `<span class="state-pill approved">✅ Paid</span> `;
    else if (w.status === "rejected") statusPill = `<span class="state-pill terminated">❌ Rejected</span> `;
    else statusPill = `<span class="state-pill waiting">⏳ Pending</span> `;

    primary.innerHTML = `${statusPill}${escapeHtml(w.legal_name || w.player_name)} (${escapeHtml(w.player_name)})`;
    const secondary = document.createElement("div");
    secondary.className = "secondary";
    const dateStr = new Date(w.created_at).toLocaleString();
    const adminStr = w.reviewed_by ? ` · Admin: ${escapeHtml(w.reviewed_by)}` : "";
    const noteStr = w.note ? ` · Note: ${escapeHtml(w.note)}` : "";
    secondary.textContent = `${w.amount} ETB via ${w.payment_method} to ${w.withdrawal_address} · ${dateStr}${adminStr}${noteStr}`;
    info.append(primary, secondary);
    card.appendChild(info);

    // Check if already processed
    if (w.status && w.status !== "pending") {
      const statusDiv = document.createElement("div");
      statusDiv.className = `action-status ${w.status === "approved" ? "approved" : "rejected"}`;
      const adminLabel = w.reviewed_by ? ` by ${w.reviewed_by}` : "";
      statusDiv.textContent = w.status === "approved" ? `✅ Paid${adminLabel}` : `❌ Rejected${adminLabel}`;
      card.appendChild(statusDiv);
    } else {
      const actions = document.createElement("div");
      actions.className = "data-actions";
      const btnApprove = document.createElement("button");
      btnApprove.className = "btn-approve";
      btnApprove.dataset.action = "approve-withdrawal";
      btnApprove.dataset.id = w.id;
      btnApprove.textContent = "✅ Mark Paid";
      const btnReject = document.createElement("button");
      btnReject.className = "btn-reject";
      btnReject.dataset.action = "reject-withdrawal";
      btnReject.dataset.id = w.id;
      btnReject.textContent = "❌ Reject";
      actions.append(btnApprove, btnReject);
      card.appendChild(actions);
    }

    frag.appendChild(card);
  });
  list.appendChild(frag);
}

function wireAuditFilterButtons() {
  document.querySelectorAll("[data-deposit-filter]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-deposit-filter]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      loadDeposits(btn.dataset.depositFilter);
    });
  });

  document.querySelectorAll("[data-withdrawal-filter]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-withdrawal-filter]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      loadWithdrawals(btn.dataset.withdrawalFilter);
    });
  });
}

// --- Overview ---
async function loadOverviewStats() {
  try {
    const s = await api("/api/admin/report");
    renderLiveGameBanner(s);

    const box = document.getElementById("overview-stats");
    const stats = [
      ["Room State", s.room_state.toUpperCase()],
      ["Players Active", s.players_in_round],
      ["Current Pool", `${s.prize_pool} ETB`],
      ["Pending Deposits", s.pending_deposits],
      ["Pending Withdrawals", s.pending_withdrawals],
      ["Registered Users", s.registered_users],
      ["Games (last 200)", s.games_played_recent],
      ["Total Payouts", `${s.total_paid_out_recent} ETB`],
    ];
    box.innerHTML = "";
    const frag = document.createDocumentFragment();
    stats.forEach(([label, value]) => {
      const card = document.createElement("div");
      card.className = "stat-card";
      const lab = document.createElement("div");
      lab.className = "label";
      lab.textContent = label;
      const val = document.createElement("div");
      val.className = "value";
      val.textContent = value;
      card.append(lab, val);
      frag.appendChild(card);
    });
    box.appendChild(frag);

    // Render recent games mini-list on dashboard
    renderDashboardRecentGames(s.recent_games_list || []);
  } catch (e) {
    toast("Failed to load overview stats", "error");
  }
}

function renderDashboardRecentGames(games) {
  const el = document.getElementById("recent-games-dashboard");
  if (!el) return;
  if (!games.length) {
    el.innerHTML = "";
    return;
  }
  const STATE_ICONS = { running: "🟢", waiting: "🟡", ended: "⚪" };
  el.innerHTML = `
    <h3 style="font-size:0.95rem;font-weight:600;margin-bottom:0.75rem;color:var(--text-secondary,#aaa);">RECENT ROUNDS</h3>
    <div class="recent-games-list">
      ${games.map(g => {
        const icon = STATE_ICONS[g.state] || "⚫";
        const timeAgo = g.created_at ? _timeAgo(g.created_at) : "";
        const winBadge = g.winners_count > 0 ? `<span style="color:#f0c040;font-size:0.78rem;">🏆 ${g.winners_count} winner${g.winners_count > 1 ? "s" : ""}</span>` : "";
        return `<div class="recent-game-row">
          <span class="state-pill ${g.state}" style="font-size:0.7rem;padding:2px 8px;">${icon} ${g.state}</span>
          <span style="flex:1;min-width:0;">${g.players_count} player${g.players_count !== 1 ? "s" : ""} · ${g.prize_pool} ETB pool</span>
          ${winBadge}
          <span class="muted small" style="white-space:nowrap;">${timeAgo}</span>
        </div>`;
      }).join("")}
    </div>
  `;
}

function _timeAgo(isoString) {
  if (!isoString) return "";
  const diff = Math.floor((Date.now() - new Date(isoString).getTime()) / 1000);
  if (diff < 60) return `${diff}s ago`;
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
  return `${Math.floor(diff / 86400)}d ago`;
}

// Dashboard banner showing the single live global room. Every admin sees
// its state at a glance; only a super admin gets the Terminate control -
// this is the transparent replacement for deleting the room row by hand.
function renderLiveGameBanner(report) {
  const el = document.getElementById("live-game-banner");
  if (!el) return;

  const isLive = report.room_state === "running";
  const pill = `<span class="state-pill ${report.room_state}">${report.room_state}</span>`;

  el.innerHTML = "";
  const banner = document.createElement("div");
  banner.className = `live-game-banner${isLive ? "" : " idle"}`;

  const info = document.createElement("div");
  info.className = "lg-info";
  info.innerHTML = `
    <div class="lg-title">${pill} Live Session</div>
    <div class="lg-meta">${report.players_in_round} cartela(s) in play · ${report.called_numbers} number(s) drawn · Pool: ${report.prize_pool} ETB</div>
  `;
  banner.appendChild(info);

  if (isLive && state.isSuperAdmin) {
    const btn = document.createElement("button");
    btn.className = "btn-terminate";
    btn.textContent = "⛔ Terminate Round";
    btn.addEventListener("click", () => terminateGame(report.room_id, btn));
    banner.appendChild(btn);
  }

  el.appendChild(banner);
}

async function terminateGame(roomId, btn) {
  if (!roomId) return;
  const reason = prompt(
    "Reason for terminating this round (shown in the audit log and to players)?\n" +
    "All charged stakes will be refunded automatically."
  );
  if (reason === null) return; // cancelled
  if (!confirm("This will immediately end the running round and refund every player. Continue?")) return;

  btn.disabled = true;
  btn.textContent = "Terminating…";
  try {
    await api(`/api/admin/games/${roomId}/terminate`, {
      method: "POST",
      body: JSON.stringify({ reason: reason || "No reason given" }),
    });
    toast("Round terminated and stakes refunded.", "success");
    await Promise.all([loadOverviewStats(), loadGames()]);
  } catch (e) {
    toast(e.message || "Failed to terminate round", "error");
    btn.disabled = false;
    btn.textContent = "⛔ Terminate Round";
  }
}

// --- Games ---
async function loadGames() {
  try {
    const { games } = await api("/api/admin/games?limit=50");
    const list = document.getElementById("games-list");
    list.innerHTML = "";
    if (!games.length) {
      const p = document.createElement("p");
      p.className = "muted";
      p.textContent = "No games yet.";
      list.appendChild(p);
      return;
    }
    const frag = document.createDocumentFragment();
    games.forEach((g) => {
      const card = document.createElement("div");
      card.className = "data-card";
      card.style.flexDirection = "column";
      card.style.alignItems = "stretch";

      const info = document.createElement("div");
      info.className = "data-info";
      const primary = document.createElement("div");
      primary.className = "primary";
      primary.innerHTML = `<span class="state-pill ${g.terminated ? "terminated" : g.state}">${g.terminated ? "terminated" : g.state}</span> ${g.players_count} cartelas · Pool: ${g.prize_pool} ETB`;
      const secondary = document.createElement("div");
      secondary.className = "secondary";
      const endNote = g.terminated ? ` · ${g.end_reason}` : "";
      secondary.textContent = `${g.called_numbers_count} numbers drawn · ${new Date(g.created_at).toLocaleString()}${endNote}`;
      info.append(primary, secondary);

      const details = document.createElement("dl");
      details.className = "record-details";
      const rows = [
        ["Room ID", g.id], ["Variant", g.variant], ["Stake", `${g.stake_amount} ETB`],
        ["Cards/player", g.cards_per_player], ["Minimum players", g.min_players_to_start],
        ["Countdown", `${g.countdown_seconds}s`], ["Draw interval", `${g.draw_interval}s`],
        ["Draw pool left", g.draw_pool_remaining], ["Cartela range", `${g.cartela_min}–${g.cartela_max}`],
        ["Taken cartelas", (g.taken_cartelas || []).join(", ") || "None"],
        ["Pattern", JSON.stringify(g.pattern || {})], ["Updated", new Date(g.updated_at).toLocaleString()],
      ];
      rows.forEach(([label, value]) => {
        const dt = document.createElement("dt"); dt.textContent = label;
        const dd = document.createElement("dd"); dd.textContent = value ?? "—";
        details.append(dt, dd);
      });
      info.appendChild(details);

      if (g.winners.length) {
        g.winners.forEach((w) => {
          const winRow = document.createElement("div");
          winRow.className = "winner-row";
          winRow.textContent = "🏆 ";
          const wName = document.createElement("strong");
          wName.textContent = w.player_name;
          winRow.appendChild(wName);
          winRow.appendChild(document.createTextNode(` - Cartela #${w.cartela_number} - ${w.payout} ETB`));
          info.appendChild(winRow);
        });
      }
      card.appendChild(info);

      if (g.state === "running" && !g.terminated && state.isSuperAdmin) {
        const actions = document.createElement("div");
        actions.className = "data-actions";
        actions.style.marginTop = "0.5rem";
        const btn = document.createElement("button");
        btn.className = "btn-terminate";
        btn.textContent = "⛔ Terminate Round";
        btn.addEventListener("click", () => terminateGame(g.id, btn));
        actions.appendChild(btn);
        card.appendChild(actions);
      }

      frag.appendChild(card);
    });
    list.appendChild(frag);
  } catch (e) {
    toast("Failed to load games", "error");
  }
}

function copyTgId(tgId, e) {
  if (e) e.stopPropagation();
  if (!tgId) return;
  navigator.clipboard.writeText(String(tgId)).then(() => {
    toast(`Copied Telegram ID: ${tgId}`, "success");
  }).catch(() => {
    toast(`Telegram ID: ${tgId}`, "info");
  });
}

// --- Users Directory ---
let _allUsers = [];
let _selectedUserForManage = null;

async function loadUsers(searchQuery = "") {
  try {
    const url = searchQuery.trim()
      ? `/api/admin/users?search=${encodeURIComponent(searchQuery.trim())}`
      : "/api/admin/users?limit=200";
    const { users } = await api(url);
    if (!searchQuery.trim()) _allUsers = users;
    renderUsers(users);

    // Wire up search input with server-side debounce (only once)
    const search = document.getElementById("users-search");
    if (search && !search._wired) {
      search._wired = true;
      let _debounce;
      search.addEventListener("input", () => {
        clearTimeout(_debounce);
        const q = search.value.trim();
        if (!q) {
          // No query: show the cached full list without hitting the server
          renderUsers(_allUsers);
          return;
        }
        // Debounce: wait 350ms after typing stops, then do server-side search
        _debounce = setTimeout(() => loadUsers(q), 350);
      });
    }
  } catch (e) {
    toast("Failed to load users", "error");
  }
}

function renderUsers(users) {
  const list = document.getElementById("users-list");
  list.innerHTML = "";
  if (!users || !users.length) {
    const p = document.createElement("p");
    p.className = "muted";
    p.textContent = "No registered users yet.";
    list.appendChild(p);
    return;
  }
  const frag = document.createDocumentFragment();
  users.forEach((u) => {
    const card = document.createElement("div");
    card.className = "data-card";
    card.dataset.id = u.id;

    const info = document.createElement("div");
    info.className = "data-info";
    const primary = document.createElement("div");
    primary.className = "primary";
    primary.style.display = "flex";
    primary.style.alignItems = "center";
    primary.style.gap = "0.5rem";
    primary.style.flexWrap = "wrap";

    const banPill = u.is_banned ? `<span class="state-pill terminated">Suspended</span>` : `<span class="state-pill approved">Active</span>`;
    primary.innerHTML = `${banPill} <strong>${escapeHtml(u.display_name)}</strong> <span class="tg-id-copy" onclick="copyTgId('${escapeHtml(u.telegram_id)}', event)">TG: ${escapeHtml(u.telegram_id)} 📋</span>`;

    const secondary = document.createElement("div");
    secondary.className = "secondary";
    secondary.textContent = `${u.phone_number || "No phone"} · State: ${u.registration_state} · Joined: ${new Date(u.created_at).toLocaleDateString()}`;

    const stats = document.createElement("div");
    stats.className = "secondary";
    stats.style.marginTop = "4px";
    stats.innerHTML = `<strong style="color:#10b981;">Real: ${u.balance} ETB</strong> · <strong style="color:#f59e0b;">Won: ${u.won_balance} ETB</strong> · <strong style="color:#a78bfa;">Bonus: ${u.bonus_balance} ETB</strong> · Lifetime: ${u.lifetime_deposited} ETB`;

    info.append(primary, secondary, stats);
    card.appendChild(info);

    const actions = document.createElement("div");
    actions.className = "data-actions";
    const manageBtn = document.createElement("button");
    manageBtn.className = "primary-btn";
    manageBtn.style.minHeight = "36px";
    manageBtn.style.padding = "0.4rem 0.85rem";
    manageBtn.style.fontSize = "0.825rem";
    manageBtn.textContent = "⚙️ Manage";
    manageBtn.addEventListener("click", () => openUserManageModal(u));
    actions.appendChild(manageBtn);
    card.appendChild(actions);

    frag.appendChild(card);
  });
  list.appendChild(frag);
}

function openUserManageModal(user) {
  _selectedUserForManage = user;
  const modal = document.getElementById("user-manage-modal");
  if (!modal) return;

  document.getElementById("user-modal-title").textContent = `👤 Manage Player: ${user.display_name}`;
  document.getElementById("um-reset-player-id").value = user.id;

  // Set active tab to overview
  document.querySelectorAll(".user-modal-tab").forEach(t => t.classList.remove("active"));
  document.querySelectorAll(".um-tab-panel").forEach(p => p.classList.remove("active"));
  document.querySelector('[data-user-tab="overview"]')?.classList.add("active");
  document.getElementById("um-tab-overview")?.classList.add("active");

  renderUserManageOverview(user);
  populateUserResetForm(user);

  modal.classList.remove("hidden");
}

function closeUserManageModal() {
  const modal = document.getElementById("user-manage-modal");
  if (modal) modal.classList.add("hidden");
}

function renderUserManageOverview(u) {
  const container = document.getElementById("um-player-details");
  if (!container) return;

  const accountSummary = Object.entries(u.withdrawal_accounts || {}).map(([method, address]) => `${method}: ${address}`).join(" · ");
  const banPill = u.is_banned ? `<span class="state-pill terminated">Suspended (${escapeHtml(u.ban_reason || "Admin ban")})</span>` : `<span class="state-pill approved">Active</span>`;

  container.innerHTML = `
    <div><strong>Display Name:</strong> ${escapeHtml(u.display_name)}</div>
    <div><strong>Telegram ID:</strong> <span class="tg-id-copy" onclick="copyTgId('${escapeHtml(u.telegram_id)}')">${escapeHtml(u.telegram_id)} 📋</span></div>
    <div><strong>Player ID:</strong> ${escapeHtml(u.id)}</div>
    <div><strong>Phone Number:</strong> ${escapeHtml(u.phone_number || "Not set")}</div>
    <div><strong>Account Status:</strong> ${banPill}</div>
    <div><strong>Registration State:</strong> ${escapeHtml(u.registration_state)}</div>
    <div><strong>Real Balance:</strong> <strong style="color:#10b981;">${u.balance} ETB</strong></div>
    <div><strong>Won Balance:</strong> <strong style="color:#f59e0b;">${u.won_balance} ETB</strong></div>
    <div><strong>Bonus Balance:</strong> <strong style="color:#a78bfa;">${u.bonus_balance} ETB</strong></div>
    <div><strong>Lifetime Deposited:</strong> ${u.lifetime_deposited} ETB</div>
    <div><strong>Auto Bingo:</strong> ${u.auto_bingo_enabled ? "Enabled" : "Off"}</div>
    <div><strong>Referral Count:</strong> ${u.referral_count} invites</div>
    <div><strong>Referred By:</strong> ${escapeHtml(u.referred_by || "None")}</div>
    <div><strong>Withdrawal Accounts:</strong> ${accountSummary || "None set"}</div>
    <div><strong>Created At:</strong> ${new Date(u.created_at).toLocaleString()}</div>
    <div><strong>Updated At:</strong> ${new Date(u.updated_at).toLocaleString()}</div>
  `;

  const actions = document.getElementById("um-action-buttons");
  if (actions) {
    actions.innerHTML = "";

    if (state.isSuperAdmin) {
      const banBtn = document.createElement("button");
      banBtn.className = u.is_banned ? "btn-approve" : "btn-reject";
      banBtn.textContent = u.is_banned ? "✅ Lift Suspension (Unban)" : "🚫 Suspend Account (Ban)";
      banBtn.addEventListener("click", async () => {
        if (u.is_banned) {
          await setUserBan(u.id, false, null, banBtn);
          u.is_banned = false;
        } else {
          const reason = prompt("Reason for suspending this user? (e.g. \"fake deposit screenshot\")");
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
    resetTabBtn.style.maxWidth = "200px";
    resetTabBtn.textContent = "💰 Adjust Balances";
    resetTabBtn.addEventListener("click", () => switchUserModalTab("reset-balance"));
    actions.appendChild(resetTabBtn);

    const depHistBtn = document.createElement("button");
    depHistBtn.className = "refresh-btn";
    depHistBtn.textContent = "💳 Deposit History";
    depHistBtn.addEventListener("click", () => switchUserModalTab("deposits"));
    actions.appendChild(depHistBtn);

    const wdHistBtn = document.createElement("button");
    wdHistBtn.className = "refresh-btn";
    wdHistBtn.textContent = "🏧 Withdrawal History";
    wdHistBtn.addEventListener("click", () => switchUserModalTab("withdrawals"));
    actions.appendChild(wdHistBtn);
  }
}

function populateUserResetForm(u) {
  document.getElementById("um-balance").value = u.balance;
  document.getElementById("um-won-balance").value = u.won_balance;
  document.getElementById("um-bonus-balance").value = u.bonus_balance;
  document.getElementById("um-reset-note").value = "";
}

function switchUserModalTab(tabName) {
  document.querySelectorAll(".user-modal-tab").forEach(t => t.classList.toggle("active", t.dataset.userTab === tabName));
  document.querySelectorAll(".um-tab-panel").forEach(p => p.classList.toggle("active", p.id === `um-tab-${tabName}`));

  if (tabName === "deposits" && _selectedUserForManage) {
    loadUserDepositHistory(_selectedUserForManage.id);
  } else if (tabName === "withdrawals" && _selectedUserForManage) {
    loadUserWithdrawalHistory(_selectedUserForManage.id);
  }
}

async function loadUserDepositHistory(playerId) {
  const container = document.getElementById("um-deposits-list");
  if (!container) return;
  container.innerHTML = `<p class="muted">Loading user deposit history…</p>`;
  try {
    const data = await api(`/api/admin/economy/user/${encodeURIComponent(playerId)}`);
    const topups = (data.transactions || []).filter(t => t.type.startsWith("top_up"));
    if (!topups.length) {
      container.innerHTML = `<p class="muted">No deposit records for this player.</p>`;
      return;
    }
    container.innerHTML = topups.map(d => {
      const isApp = d.type === "top_up_approved";
      const isRej = d.type === "top_up_rejected";
      const pill = isApp ? `<span class="state-pill approved">✅ Approved</span>` : (isRej ? `<span class="state-pill terminated">❌ Rejected</span>` : `<span class="state-pill waiting">⏳ Pending</span>`);
      const date = d.created_at ? new Date(d.created_at).toLocaleString() : "—";
      const admin = d.admin_id ? ` · Admin: ${escapeHtml(d.admin_id)}` : "";
      const note = d.note ? ` · ${escapeHtml(d.note)}` : "";
      const screenshot = d.screenshot_url ? `<a href="${d.screenshot_url}" target="_blank"><img src="${d.screenshot_url}" class="deposit-thumb" style="max-height:80px;margin-top:6px;" /></a>` : "";
      return `
        <div class="data-card" style="padding:0.6rem 0.8rem;flex-direction:column;align-items:stretch;">
          <div style="display:flex;align-items:center;gap:0.5rem;flex-wrap:wrap;">
            ${pill}
            <strong style="color:#10b981;">+${d.amount} ETB</strong> via ${escapeHtml(d.payment_method || "Payment")}
            <span class="muted small" style="margin-left:auto;">${date}${admin}</span>
          </div>
          ${note ? `<div class="secondary" style="margin-top:4px;">${note}</div>` : ""}
          ${screenshot}
        </div>
      `;
    }).join("");
  } catch (e) {
    container.innerHTML = `<p class="muted">Failed to load deposit history: ${escapeHtml(e.message)}</p>`;
  }
}

async function loadUserWithdrawalHistory(playerId) {
  const container = document.getElementById("um-withdrawals-list");
  if (!container) return;
  container.innerHTML = `<p class="muted">Loading user withdrawal history…</p>`;
  try {
    const data = await api(`/api/admin/economy/user/${encodeURIComponent(playerId)}`);
    const withdrawals = (data.transactions || []).filter(t => t.type.startsWith("withdrawal"));
    if (!withdrawals.length) {
      container.innerHTML = `<p class="muted">No withdrawal records for this player.</p>`;
      return;
    }
    container.innerHTML = withdrawals.map(w => {
      const isApp = w.type === "withdrawal_approved";
      const isRej = w.type === "withdrawal_rejected";
      const pill = isApp ? `<span class="state-pill approved">✅ Paid</span>` : (isRej ? `<span class="state-pill terminated">❌ Rejected</span>` : `<span class="state-pill waiting">⏳ Pending</span>`);
      const date = w.created_at ? new Date(w.created_at).toLocaleString() : "—";
      const admin = w.admin_id ? ` · Admin: ${escapeHtml(w.admin_id)}` : "";
      const note = w.note ? ` · ${escapeHtml(w.note)}` : "";
      return `
        <div class="data-card" style="padding:0.6rem 0.8rem;flex-direction:column;align-items:stretch;">
          <div style="display:flex;align-items:center;gap:0.5rem;flex-wrap:wrap;">
            ${pill}
            <strong style="color:#f59e0b;">−${Math.abs(w.amount)} ETB</strong> via ${escapeHtml(w.payment_method || "Payment")}
            <span class="muted small" style="margin-left:auto;">${date}${admin}</span>
          </div>
          ${note ? `<div class="secondary" style="margin-top:4px;">${note}</div>` : ""}
        </div>
      `;
    }).join("");
  } catch (e) {
    container.innerHTML = `<p class="muted">Failed to load withdrawal history: ${escapeHtml(e.message)}</p>`;
  }
}

async function setUserBan(playerId, banned, reason, btn) {
  btn.disabled = true;
  try {
    if (banned) {
      await api(`/api/admin/users/${playerId}/ban`, {
        method: "POST",
        body: JSON.stringify({ reason }),
      });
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

function escapeHtml(str) {
  const div = document.createElement("div");
  div.textContent = str == null ? "" : String(str);
  return div.innerHTML;
}

// --- Payment methods ---
async function loadPaymentMethods() {
  const { methods } = await api("/api/admin/payment-methods");
  const list = document.getElementById("payment-methods-list");
  list.innerHTML = "";
  const frag = document.createDocumentFragment();
  methods.forEach((m) => {
    const card = document.createElement("div");
    card.className = "data-card";
    card.dataset.id = m.id;

    const info = document.createElement("div");
    info.className = "data-info";
    const primary = document.createElement("div");
    primary.className = "primary";
    primary.textContent = `${m.name} (${m.key})`;
    const secondary = document.createElement("div");
    secondary.className = "secondary";
    secondary.textContent = `${m.account_info} / ${m.account_holder || "No account holder set"}`;
    const status = document.createElement("div");
    status.className = "secondary";
    status.textContent = `${m.active ? "Active" : "Inactive"} · Dep: ${m.supports_deposit} · Wd: ${m.supports_withdrawal}`;
    info.append(primary, secondary, status);
    card.appendChild(info);

    const actions = document.createElement("div");
    actions.className = "data-actions";
    const btnEdit = document.createElement("button");
    btnEdit.className = "btn-approve";
    btnEdit.dataset.action = "edit-method";
    btnEdit.dataset.id = m.id;
    btnEdit.textContent = "Edit";
    const btnDelete = document.createElement("button");
    btnDelete.className = "btn-delete";
    btnDelete.dataset.action = "delete-method";
    btnDelete.dataset.id = m.id;
    btnDelete.textContent = "Delete";
    actions.append(btnEdit, btnDelete);
    card.appendChild(actions);

    frag.appendChild(card);
  });
  list.appendChild(frag);
  list._methods = methods;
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
    document.getElementById("payment-method-form").reset();
    document.getElementById("pm-id").value = "";
    await loadPaymentMethods();
  } catch (err) {
    toast(err.message, "error");
  }
});

// --- Admins ---
async function loadAdmins() {
  const { admins } = await api("/api/admin/admins");
  const list = document.getElementById("admins-list");
  list.innerHTML = "";
  const frag = document.createDocumentFragment();
  admins.forEach((a) => {
    const card = document.createElement("div");
    card.className = "data-card";
    card.dataset.id = a.telegram_id;

    const info = document.createElement("div");
    info.className = "data-info";
    const primary = document.createElement("div");
    primary.className = "primary";
    primary.textContent = `${a.telegram_id} ${a.is_super_admin ? "👑 Super Admin" : ""}`;
    info.appendChild(primary);
    card.appendChild(info);

    const actions = document.createElement("div");
    actions.className = "data-actions";
    if (!a.is_super_admin) {
      const btnRemove = document.createElement("button");
      btnRemove.className = "btn-delete";
      btnRemove.dataset.action = "remove-admin";
      btnRemove.dataset.id = a.telegram_id;
      btnRemove.textContent = "Remove";
      actions.appendChild(btnRemove);
    }
    card.appendChild(actions);
    frag.appendChild(card);
  });
  list.appendChild(frag);
}

document.getElementById("add-admin-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const id = document.getElementById("new-admin-id").value.trim();
  try {
    await api("/api/admin/admins", { method: "POST", body: JSON.stringify({ telegram_id: id }) });
    toast("Admin added", "success");
    document.getElementById("add-admin-form").reset();
    await loadAdmins();
  } catch (err) {
    toast(err.message, "error");
  }
});

// --- Settings ---
async function loadSettings() {
  const s = await api("/api/admin/settings");
  document.getElementById("s-stake").value = s.stake_amount;
  document.getElementById("s-bonus").value = s.free_credit_amount;
  document.getElementById("s-referral-bonus").value = s.referral_bonus;
  document.getElementById("s-referral-cap").value = s.max_referrals_per_user;
  document.getElementById("s-countdown").value = s.lobby_countdown_seconds;
  document.getElementById("s-draw-interval").value = s.draw_interval;
  document.getElementById("s-min-dep").value = s.min_deposit;
  document.getElementById("s-max-dep").value = s.max_deposit;
  document.getElementById("s-min-wd").value = s.min_withdrawal;
  document.getElementById("s-max-wd").value = s.max_withdrawal;
  document.getElementById("s-payout").value = s.payout_ratio;
  document.getElementById("s-cards-per-player").value = s.cards_per_player;
  document.getElementById("s-min-players").value = s.min_players_to_start;
  document.getElementById("s-cartela-min").value = s.cartela_min;
  document.getElementById("s-cartela-max").value = s.cartela_max;
  document.getElementById("s-timeout").value = s.game_inactivity_timeout_minutes;
  document.getElementById("s-support-contact").value = s.support_contact || "@safari_support_1";
  document.getElementById("s-bot-system-enabled").checked = !!s.bot_system_enabled;
  document.getElementById("s-deposits-enabled").checked = s.deposits_enabled !== false;
  document.getElementById("s-max-bots-to-join").value = s.max_bots_to_join || 10;
}

document.getElementById("settings-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    await api("/api/admin/settings", {
      method: "PUT",
      body: JSON.stringify({
        stake_amount: Number(document.getElementById("s-stake").value),
        free_credit_amount: Number(document.getElementById("s-bonus").value),
        referral_bonus: Number(document.getElementById("s-referral-bonus").value),
        max_referrals_per_user: Number(document.getElementById("s-referral-cap").value),
        lobby_countdown_seconds: Number(document.getElementById("s-countdown").value),
        draw_interval: Number(document.getElementById("s-draw-interval").value),
        min_deposit: Number(document.getElementById("s-min-dep").value),
        max_deposit: Number(document.getElementById("s-max-dep").value),
        min_withdrawal: Number(document.getElementById("s-min-wd").value),
        max_withdrawal: Number(document.getElementById("s-max-wd").value),
        payout_ratio: Number(document.getElementById("s-payout").value),
        cards_per_player: Number(document.getElementById("s-cards-per-player").value),
        min_players_to_start: Number(document.getElementById("s-min-players").value),
        cartela_min: Number(document.getElementById("s-cartela-min").value),
        cartela_max: Number(document.getElementById("s-cartela-max").value),
        game_inactivity_timeout_minutes: Number(document.getElementById("s-timeout").value),
        support_contact: document.getElementById("s-support-contact").value.trim(),
        bot_system_enabled: document.getElementById("s-bot-system-enabled").checked,
        deposits_enabled: document.getElementById("s-deposits-enabled").checked,
        max_bots_to_join: Number(document.getElementById("s-max-bots-to-join").value),
      }),
    });
    toast("Settings saved", "success");
  } catch (err) {
    toast(err.message, "error");
  }
});
document.getElementById("s-bot-system-enabled")?.addEventListener("change", async (e) => {
  const enabled = e.target.checked;
  try {
    await api("/api/admin/bot-system/toggle", {
      method: "POST",
      body: JSON.stringify({ enabled }),
    });
    toast(enabled ? "Automated Bot System ENABLED" : "Automated Bot System DISABLED", enabled ? "success" : "info");
  } catch (err) {
    e.target.checked = !enabled;
    toast(err.message, "error");
  }
});

document.getElementById("s-deposits-enabled")?.addEventListener("change", async (e) => {
  const enabled = e.target.checked;
  try {
    await api("/api/admin/deposits/toggle", {
      method: "POST",
      body: JSON.stringify({ enabled }),
    });
    toast(enabled ? "Player Deposits OPENED" : "Player Deposits CLOSED", enabled ? "success" : "info");
  } catch (err) {
    e.target.checked = !enabled;
    toast(err.message, "error");
  }
});

document.getElementById("save-max-bots-btn")?.addEventListener("click", async () => {
  const val = Number(document.getElementById("s-max-bots-to-join").value);
  if (!val || val < 1 || val > 50) {
    toast("Please enter a valid number of bots between 1 and 50", "error");
    return;
  }
  try {
    await api("/api/admin/settings", {
      method: "PUT",
      body: JSON.stringify({ max_bots_to_join: val }),
    });
    toast(`Max bots per round updated to ${val}`, "success");
  } catch (err) {
    toast(err.message, "error");
  }
});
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

document.getElementById("broadcast-photo-remove")?.addEventListener("click", clearBroadcastPhoto);

document.getElementById("broadcast-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const submit = document.getElementById("broadcast-submit");
  const result = document.getElementById("broadcast-result");
  const buttons = [1, 2, 3].map((n) => ({
    text: document.getElementById(`broadcast-button-${n}-text`).value.trim(),
    url: document.getElementById(`broadcast-button-${n}-url`).value.trim(),
  })).filter((button) => button.text || button.url);
  submit.disabled = true;
  result.textContent = "Sending to bot users…";
  try {
    const response = await api("/api/admin/broadcasts", {
      method: "POST",
      body: JSON.stringify({
        text: document.getElementById("broadcast-text").value.trim(),
        photo_base64: broadcastPhotoDataUrl,
        buttons,
      }),
    });
    result.textContent = `Sent to ${response.delivered} of ${response.attempted} users${response.failed ? `; ${response.failed} chats were unavailable.` : "."}`;
    e.currentTarget.reset();
    clearBroadcastPhoto();
    toast("Broadcast completed", "success");
  } catch (err) {
    result.textContent = "";
    toast(err.message, "error");
  } finally {
    submit.disabled = false;
  }
});

// --- Economy ---
const TRANSACTION_TYPE_LABELS = {
  top_up_pending: { label: "Deposit (Pending)", color: "#f59e0b" },
  top_up_approved: { label: "Deposit ✅", color: "#10b981" },
  top_up_rejected: { label: "Deposit ❌", color: "#ef4444" },
  withdrawal_pending: { label: "Withdrawal (Pending)", color: "#f59e0b" },
  withdrawal_approved: { label: "Withdrawal ✅", color: "#10b981" },
  withdrawal_rejected: { label: "Withdrawal ❌", color: "#ef4444" },
  game_stake: { label: "Game Stake", color: "#6366f1" },
  stake_refund: { label: "Stake Refund", color: "#06b6d4" },
  win_payout: { label: "🏆 Win Payout", color: "#f0c040" },
  free_credit: { label: "Free Credit", color: "#a78bfa" },
  referral_bonus: { label: "Referral Bonus", color: "#34d399" },
  admin_adjustment: { label: "Admin Adjustment", color: "#94a3b8" },
  account_link_merge: { label: "Account Merge", color: "#64748b" },
};

async function loadEconomy() {
  try {
    const data = await api("/api/admin/economy");
    const s = data.summary;

    // ── Summary KPI grid ──────────────────────────────────────────────
    const summaryEl = document.getElementById("economy-summary");
    if (summaryEl) {
      const kpis = [
        // ── Live wallet totals (top of the page, most important) ──
        { label: "💰 Total Real Balance (All Users)", value: `${(s.total_real_balance || 0).toLocaleString()} ETB`, accent: "#10b981", big: true },
        { label: "🎁 Total Bonus Balance (All Users)", value: `${(s.total_bonus_balance || 0).toLocaleString()} ETB`, accent: "#a78bfa", big: true },
        { label: "🏆 Total Won Balance (All Users)", value: `${(s.total_won_balance || 0).toLocaleString()} ETB`, accent: "#f0c040", big: true },
        // ── Historical transaction totals ──
        { label: "Total Deposited", value: `${s.total_deposited.toLocaleString()} ETB`, accent: "#10b981" },
        { label: "Total Withdrawn", value: `${s.total_withdrawn.toLocaleString()} ETB`, accent: "#f59e0b" },
        { label: "Gross Stake Revenue", value: `${s.total_stakes_collected.toLocaleString()} ETB`, accent: "#6366f1" },
        { label: "Total Payouts", value: `${s.total_payouts.toLocaleString()} ETB`, accent: "#f0c040" },
        { label: "Net House Margin", value: `${s.net_house_margin.toLocaleString()} ETB`, accent: s.net_house_margin >= 0 ? "#10b981" : "#ef4444" },
        { label: "Total Refunds", value: `${s.total_refunds.toLocaleString()} ETB`, accent: "#06b6d4" },
        { label: "Free Credit Issued", value: `${s.total_free_credit_issued.toLocaleString()} ETB`, accent: "#a78bfa" },
        { label: "Referral Bonuses", value: `${s.total_referral_bonuses.toLocaleString()} ETB`, accent: "#34d399" },
        { label: "Active Wallets", value: s.active_wallets.toLocaleString(), accent: "#e2e8f0" },
        { label: "Total Deposits", value: `${s.deposit_count} txns`, accent: "#10b981" },
        { label: "Total Withdrawals", value: `${s.withdrawal_count} txns`, accent: "#f59e0b" },
        { label: "Stakes Collected", value: `${s.stake_count} txns`, accent: "#6366f1" },
      ];
      summaryEl.innerHTML = kpis.map(k => `
        <div class="stat-card${k.big ? " stat-card--hero" : ""}" style="border-left:3px solid ${k.accent};">
          <div class="label">${k.label}</div>
          <div class="value" style="color:${k.accent};${k.big ? "font-size:1.35rem;" : ""}">${k.value}</div>
        </div>
      `).join("");
    }

    // ── Revenue sparkline chart (CSS bar chart) ───────────────────────
    const chartEl = document.getElementById("economy-chart");
    if (chartEl && data.time_series.length) {
      const ts = data.time_series;
      const maxVal = Math.max(...ts.map(d => d.deposited + d.stakes), 1);
      chartEl.innerHTML = `
        <div class="economy-chart-inner">
          ${ts.map(d => {
            const depH = Math.round((d.deposited / maxVal) * 100);
            const stakeH = Math.round((d.stakes / maxVal) * 100);
            const payH = Math.round((d.payouts / maxVal) * 100);
            const day = d.day.slice(5); // MM-DD
            return `<div class="chart-col" title="${d.day}\nDeposited: ${d.deposited}\nStakes: ${d.stakes}\nPayouts: ${d.payouts}\nNet: ${d.net}">
              <div class="chart-bars">
                <div class="chart-bar dep" style="height:${depH}%;"></div>
                <div class="chart-bar stake" style="height:${stakeH}%;"></div>
                <div class="chart-bar pay" style="height:${payH}%;"></div>
              </div>
              <div class="chart-label">${day}</div>
            </div>`;
          }).join("")}
        </div>
        <div class="chart-legend">
          <span><span class="legend-dot dep"></span>Deposited</span>
          <span><span class="legend-dot stake"></span>Stakes</span>
          <span><span class="legend-dot pay"></span>Payouts</span>
        </div>
      `;
    } else if (chartEl) {
      chartEl.innerHTML = `<p class="muted" style="padding:1rem 0;">No transaction data for the last 30 days yet.</p>`;
    }

    // ── Top Depositors ────────────────────────────────────────────────
    const depEl = document.getElementById("economy-top-depositors");
    if (depEl) {
      if (!data.top_depositors.length) {
        depEl.innerHTML = `<p class="muted">No deposit data yet.</p>`;
      } else {
        depEl.innerHTML = data.top_depositors.map((p, i) => `
          <div class="data-card" style="padding:0.6rem 0.8rem;cursor:pointer;" onclick="loadUserEconomy('${p.player_id}')">
            <div class="data-info">
              <div class="primary" style="display:flex;align-items:center;gap:0.4rem;flex-wrap:wrap;">
                <span>${i + 1}. ${escapeHtml(p.display_name)}</span>
                ${p.telegram_id ? `<span class="tg-id-copy" onclick="copyTgId('${escapeHtml(p.telegram_id)}', event)">TG: ${escapeHtml(p.telegram_id)} 📋</span>` : ""}
              </div>
              <div class="secondary">${p.total_deposited.toLocaleString()} ETB · ${p.deposit_count} deposits</div>
            </div>
          </div>
        `).join("");
      }
    }

    // ── Top Winners ───────────────────────────────────────────────────
    const winEl = document.getElementById("economy-top-winners");
    if (winEl) {
      if (!data.top_winners.length) {
        winEl.innerHTML = `<p class="muted">No win data yet.</p>`;
      } else {
        winEl.innerHTML = data.top_winners.map((p, i) => `
          <div class="data-card" style="padding:0.6rem 0.8rem;cursor:pointer;" onclick="loadUserEconomy('${p.player_id}')">
            <div class="data-info">
              <div class="primary" style="display:flex;align-items:center;gap:0.4rem;flex-wrap:wrap;">
                <span>${i + 1}. ${escapeHtml(p.display_name)}</span>
                ${p.telegram_id ? `<span class="tg-id-copy" onclick="copyTgId('${escapeHtml(p.telegram_id)}', event)">TG: ${escapeHtml(p.telegram_id)} 📋</span>` : ""}
              </div>
              <div class="secondary">🏆 ${p.total_won.toLocaleString()} ETB · ${p.win_count} wins</div>
            </div>
          </div>
        `).join("");
      }
    }

    // Wire search button
    const searchBtn = document.getElementById("economy-user-load-btn");
    const searchInput = document.getElementById("economy-user-search");
    if (searchBtn && searchInput && !searchBtn._wired) {
      searchBtn._wired = true;
      searchBtn.addEventListener("click", () => {
        const q = searchInput.value.trim();
        if (q) loadUserEconomy(q);
      });
      searchInput.addEventListener("keydown", (e) => {
        if (e.key === "Enter") { const q = searchInput.value.trim(); if (q) loadUserEconomy(q); }
      });
    }
  } catch (e) {
    toast(`Failed to load economy data: ${e.message}`, "error");
  }
}

function wireUserManageModal() {
  const closeBtn = document.getElementById("user-modal-close");
  if (closeBtn) closeBtn.addEventListener("click", closeUserManageModal);

  const modal = document.getElementById("user-manage-modal");
  if (modal) {
    modal.addEventListener("click", (e) => {
      if (e.target === modal) closeUserManageModal();
    });
  }

  document.querySelectorAll(".user-modal-tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      switchUserModalTab(tab.dataset.userTab);
    });
  });

  const resetForm = document.getElementById("um-reset-form");
  if (resetForm) {
    resetForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const playerId = document.getElementById("um-reset-player-id").value;
      const balance = Number(document.getElementById("um-balance").value);
      const wonBalance = Number(document.getElementById("um-won-balance").value);
      const bonusBalance = Number(document.getElementById("um-bonus-balance").value);
      const note = document.getElementById("um-reset-note").value.trim();

      const submitBtn = resetForm.querySelector('button[type="submit"]');
      if (submitBtn) submitBtn.disabled = true;

      try {
        const res = await api(`/api/admin/users/${encodeURIComponent(playerId)}/reset-balance`, {
          method: "POST",
          body: JSON.stringify({
            balance,
            won_balance: wonBalance,
            bonus_balance: bonusBalance,
            note,
          }),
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
}

async function loadUserEconomy(playerIdOrName) {
  const histEl = document.getElementById("economy-user-history");
  if (!histEl) return;
  histEl.innerHTML = `<p class="muted">Loading…</p>`;

  // Update search box to reflect what we're looking up
  const searchInput = document.getElementById("economy-user-search");
  if (searchInput && searchInput.value !== playerIdOrName) searchInput.value = playerIdOrName;

  try {
    const data = await api(`/api/admin/economy/user/${encodeURIComponent(playerIdOrName)}`);
    if (!data.transactions || !data.transactions.length) {
      histEl.innerHTML = `<p class="muted">No transactions found for <strong>${escapeHtml(data.display_name)}</strong>.</p>`;
      return;
    }
    const totalIn = data.transactions.filter(t => ["top_up_approved", "win_payout", "free_credit", "referral_bonus", "stake_refund", "admin_adjustment"].includes(t.type)).reduce((s, t) => s + (t.amount || 0), 0);
    const totalOut = data.transactions.filter(t => ["withdrawal_approved", "game_stake"].includes(t.type)).reduce((s, t) => s + (t.amount || 0), 0);

    histEl.innerHTML = `
      <div style="display:flex;align-items:center;gap:1rem;margin-bottom:1rem;flex-wrap:wrap;">
        <h4 style="margin:0;font-size:1rem;">${escapeHtml(data.display_name)}</h4>
        ${data.telegram_id ? `<span class="muted small">TG: ${data.telegram_id}</span>` : ""}
        <span style="color:#10b981;font-size:0.85rem;">+${totalIn.toLocaleString()} ETB in</span>
        <span style="color:#f59e0b;font-size:0.85rem;">−${totalOut.toLocaleString()} ETB out</span>
        <span class="muted small">${data.transactions.length} transactions</span>
      </div>
      <div class="admin-list-v2" style="max-height:450px;overflow-y:auto;">
        ${data.transactions.map(t => {
          const meta = TRANSACTION_TYPE_LABELS[t.type] || { label: t.type, color: "#94a3b8" };
          const sign = ["withdrawal_approved", "game_stake"].includes(t.type) ? "−" : "+";
          const date = t.created_at ? new Date(t.created_at).toLocaleString() : "—";
          const note = t.note ? `<span class="muted small" style="display:block;">${escapeHtml(t.note)}</span>` : "";
          const method = t.payment_method ? `<span class="muted small"> · ${t.payment_method}</span>` : "";
          const bal = t.balance_after != null ? `<span class="muted small"> · Bal: ${t.balance_after} ETB</span>` : "";
          return `<div class="data-card" style="padding:0.5rem 0.75rem;flex-direction:column;align-items:stretch;gap:0.2rem;">
            <div style="display:flex;align-items:center;gap:0.5rem;flex-wrap:wrap;">
              <span style="font-size:0.75rem;padding:2px 7px;border-radius:999px;background:${meta.color}22;color:${meta.color};font-weight:600;">${meta.label}</span>
              <span style="font-weight:700;color:${sign === "+" ? "#10b981" : "#f59e0b"};">${sign}${(t.amount || 0).toLocaleString()} ETB</span>
              ${method}${bal}
              <span class="muted small" style="margin-left:auto;">${date}</span>
            </div>
            ${note}
          </div>`;
        }).join("")}
      </div>
    `;
  } catch (e) {
    histEl.innerHTML = `<p class="muted">Could not load history: ${e.message}</p>`;
  }
}

// --- Referrals ---
async function loadReferrals() {
  try {
    const data = await api("/api/admin/referrals");
    // Summary stats
    const summaryEl = document.getElementById("referrals-summary");
    if (summaryEl) {
      summaryEl.innerHTML = [
        { label: "Total Referrers", value: data.total_referrers },
        { label: "Total Referred", value: data.total_referred_users },
        { label: "Bonus Per Invite", value: `${data.bonus_per_referral} ETB` },
        { label: "Max Per User", value: data.max_referrals_per_user },
      ].map(s => `
        <div class="stat-card">
          <div class="stat-value">${s.value}</div>
          <div class="stat-label">${s.label}</div>
        </div>
      `).join("");
    }

    const list = document.getElementById("referrals-list");
    if (!list) return;
    list.innerHTML = "";
    if (!data.referrals.length) {
      list.innerHTML = '<p class="muted">No referrals yet.</p>';
      return;
    }
    const frag = document.createDocumentFragment();
    data.referrals.forEach((r) => {
      const card = document.createElement("div");
      card.className = "data-card";

      const info = document.createElement("div");
      info.className = "data-info";

      const primary = document.createElement("div");
      primary.className = "primary";
      primary.textContent = `${r.referrer_name} (ID: ${r.referrer_telegram_id})`;

      const secondary = document.createElement("div");
      secondary.className = "secondary";
      secondary.textContent = `${r.total_referrals}/${data.max_referrals_per_user} referrals made`;

      info.append(primary, secondary);

      // Sub-list of referred users
      if (r.referred_users && r.referred_users.length) {
        const subList = document.createElement("ul");
        subList.className = "referral-sub-list";
        r.referred_users.forEach((u) => {
          const li = document.createElement("li");
          const status = u.awarded ? `✅ +${u.bonus_amount} ETB` : "⏳ over cap - not paid";
          li.textContent = `${u.display_name} — joined ${new Date(u.joined_at).toLocaleDateString()} (${status})`;
          subList.appendChild(li);
        });
        info.appendChild(subList);
      }

      card.appendChild(info);
      frag.appendChild(card);
    });
    list.appendChild(frag);
  } catch (err) {
    const list = document.getElementById("referrals-list");
    if (list) list.innerHTML = `<p class="muted">Could not load referrals: ${err.message}</p>`;
  }
}

// --- Row action delegation ---
document.addEventListener("click", async (e) => {
  const btn = e.target.closest("button[data-action]");
  if (!btn) return;
  const { action, id } = btn.dataset;

  // Immediately disable the action buttons on this card to prevent double-click
  const card = btn.closest(".data-card");
  const actionsDiv = card?.querySelector(".data-actions");
  if (actionsDiv) {
    actionsDiv.querySelectorAll("button").forEach((b) => { b.disabled = true; });
  }

  try {
    if (action === "approve-deposit") {
      await api(`/api/admin/deposits/${id}/approve`, { method: "POST" });
      if (actionsDiv) actionsDiv.replaceWith(makeStatusPill("approved", "You"));
      await loadDeposits();
      toast("Deposit approved ✅", "success");
    }
    if (action === "reject-deposit") {
      await api(`/api/admin/deposits/${id}/reject`, { method: "POST", body: "{}" });
      if (actionsDiv) actionsDiv.replaceWith(makeStatusPill("rejected", "You"));
      await loadDeposits();
      toast("Deposit rejected", "success");
    }
    if (action === "approve-withdrawal") {
      await api(`/api/admin/withdrawals/${id}/approve`, { method: "POST" });
      if (actionsDiv) actionsDiv.replaceWith(makeStatusPill("approved", "You"));
      await loadWithdrawals();
      toast("Withdrawal marked paid ✅", "success");
    }
    if (action === "reject-withdrawal") {
      await api(`/api/admin/withdrawals/${id}/reject`, { method: "POST", body: "{}" });
      if (actionsDiv) actionsDiv.replaceWith(makeStatusPill("rejected", "You"));
      await loadWithdrawals();
      toast("Withdrawal rejected & refunded", "success");
    }
    if (action === "delete-method")  { await api(`/api/admin/payment-methods/${id}`, { method: "DELETE" }); await loadPaymentMethods(); toast("Payment method deleted", "success"); }
    if (action === "remove-admin")   { await api(`/api/admin/admins/${id}`, { method: "DELETE" }); await loadAdmins(); toast("Admin removed", "success"); }
    if (action === "edit-method") {
      const methods = document.getElementById("payment-methods-list")._methods || [];
      const m = methods.find((x) => x.id === id);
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
    }
  } catch (err) {
    // Re-enable buttons on failure so the admin can retry
    if (actionsDiv) actionsDiv.querySelectorAll("button").forEach((b) => { b.disabled = false; });
    toast(err.message, "error");
  }
});

/** Creates an inline status badge to replace the action buttons after a decision. */
function makeStatusPill(status, adminName) {
  const pill = document.createElement("div");
  pill.className = `action-status ${status === "approved" ? "approved" : "rejected"}`;
  pill.textContent = status === "approved" ? `✅ Approved by ${adminName}` : `❌ Rejected by ${adminName}`;
  return pill;
}

async function main() {
  wireNav();
  wireRefreshButtons();
  wireAuditFilterButtons();
  wireUserManageModal();
  document.getElementById("logout-btn")?.addEventListener("click", logout);

  if (state.inTelegram) {
    const loginScreen = document.getElementById("login-screen");
    loginScreen.innerHTML = "";
    const card = document.createElement("div");
    card.className = "panel-card";
    const h2 = document.createElement("h2");
    h2.textContent = "🔐 Admin verification";
    const p = document.createElement("p");
    p.className = "muted";
    p.textContent = "Enter the current code from your authenticator app.";
    const form = document.createElement("form");
    form.className = "login-form";
    form.noValidate = true;
    const field = document.createElement("div");
    field.className = "field";
    const label = document.createElement("label");
    label.htmlFor = "totp-code";
    label.textContent = "Authenticator code";
    const input = document.createElement("input");
    input.id = "totp-code";
    input.type = "text"; input.inputMode = "numeric"; input.autocomplete = "one-time-code";
    input.maxLength = 6; input.placeholder = "123456"; input.pattern = "[0-9]{6}"; input.required = true;
    input.setAttribute("aria-describedby", "totp-error");
    const button = document.createElement("button");
    button.type = "submit"; button.className = "primary-btn"; button.textContent = "Verify and continue";
    const error = document.createElement("p"); error.id = "totp-error"; error.className = "error-text"; error.setAttribute("role", "alert");
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const code = input.value.trim();
      if (!/^\d{6}$/.test(code)) {
        error.textContent = "Enter the 6-digit code from your authenticator app.";
        input.focus();
        return;
      }
      error.textContent = "";
      button.disabled = true;
      try { await login(code); }
      catch (err) { error.textContent = err.message; button.disabled = false; }
    });
    field.append(label, input);
    form.append(field, button, error);
    card.append(h2, p, form);
    loginScreen.append(card);
    return;
  }

  document.getElementById("login-screen").innerHTML = "<div class=\"panel-card\"><h2>🔒 Telegram required</h2><p class=\"muted\">For security, the admin panel is available only from the official Telegram bot.</p></div>";
}

main();
