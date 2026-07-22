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
const LIVE_TABS = new Set(["dashboard", "games"]);
const LIVE_TAB_POLL_MS = 10000;
let liveTabPollTimer = null;

function startLiveTabPolling() {
  clearInterval(liveTabPollTimer);
  liveTabPollTimer = setInterval(() => {
    if (document.hidden) return;
    const activeTab = document.querySelector(".nav-item.active")?.dataset.tab;
    if (!LIVE_TABS.has(activeTab)) return;
    const loader = activeTab === "dashboard" ? loadOverviewStats : loadGames;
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
        const loader = btn.dataset.tab === "dashboard" ? loadOverviewStats : loadGames;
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
async function loadDeposits() {
  const { deposits } = await api("/api/admin/deposits/pending");
  const list = document.getElementById("deposits-list");
  list.innerHTML = "";
  if (!deposits.length) {
    const p = document.createElement("p");
    p.className = "muted";
    p.textContent = "No pending deposits. ✅";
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
    primary.textContent = d.player_name;
    const secondary = document.createElement("div");
    secondary.className = "secondary";
    secondary.textContent = `${d.amount} ETB via ${d.payment_method} · ${new Date(d.created_at).toLocaleString()}`;
    info.append(primary, secondary);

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
async function loadWithdrawals() {
  const { withdrawals } = await api("/api/admin/withdrawals/pending");
  const list = document.getElementById("withdrawals-list");
  list.innerHTML = "";
  if (!withdrawals.length) {
    const p = document.createElement("p");
    p.className = "muted";
    p.textContent = "No pending withdrawals. ✅";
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
    primary.textContent = `${w.legal_name} (${w.player_name})`;
    const secondary = document.createElement("div");
    secondary.className = "secondary";
    secondary.textContent = `${w.amount} ETB via ${w.payment_method} to ${w.withdrawal_address} · ${new Date(w.created_at).toLocaleString()}`;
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
      ["Recent Games", s.games_played_recent],
      ["Recent Payouts", `${s.total_paid_out_recent} ETB`],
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
  } catch (e) {
    toast("Failed to load overview stats", "error");
  }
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

// --- Users ---
let _allUsers = [];
async function loadUsers() {
  try {
    const { users } = await api("/api/admin/users?limit=200");
    _allUsers = users;
    renderUsers(users);
    const search = document.getElementById("users-search");
    search.oninput = () => {
      const q = search.value.trim().toLowerCase();
      const filtered = q
        ? _allUsers.filter((u) => (u.display_name || "").toLowerCase().includes(q) || u.telegram_id.includes(q))
        : _allUsers;
      renderUsers(filtered);
    };
  } catch (e) {
    toast("Failed to load users", "error");
  }
}

function renderUsers(users) {
  const list = document.getElementById("users-list");
  list.innerHTML = "";
  if (!users.length) {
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
    const banPill = u.is_banned ? `<span class="state-pill terminated">Suspended</span> ` : "";
    primary.innerHTML = `${banPill}${escapeHtml(u.display_name)} (${escapeHtml(u.telegram_id)})`;
    const secondary = document.createElement("div");
    secondary.className = "secondary";
    secondary.textContent = `${u.phone_number || "No phone"} · ${u.registration_state}`;
    const stats = document.createElement("div");
    stats.className = "secondary";
    stats.style.marginTop = "4px";
    stats.textContent = `Balance: ${u.balance} ETB · Won: ${u.won_balance} ETB · Lifetime: ${u.lifetime_deposited} ETB`;
    info.append(primary, secondary, stats);
    const details = document.createElement("dl");
    details.className = "record-details";
    const accountSummary = Object.entries(u.withdrawal_accounts || {}).map(([method, address]) => `${method}: ${address}`).join(" · ");
    [
      ["Player ID", u.id], ["Payment name", u.payment_name], ["Bonus balance", `${u.bonus_balance} ETB`],
      ["Auto bingo", u.auto_bingo_enabled ? "Enabled" : "Off"], ["Referred by", u.referred_by],
      ["Referral count", u.referral_count], ["Withdrawal details", accountSummary],
      ["Created", new Date(u.created_at).toLocaleString()], ["Updated", new Date(u.updated_at).toLocaleString()],
    ].forEach(([label, value]) => {
      const dt = document.createElement("dt"); dt.textContent = label;
      const dd = document.createElement("dd"); dd.textContent = value || "—";
      details.append(dt, dd);
    });
    info.appendChild(details);
    if (u.is_banned && u.ban_reason) {
      const reasonRow = document.createElement("div");
      reasonRow.className = "secondary";
      reasonRow.style.marginTop = "4px";
      reasonRow.style.color = "var(--danger-red)";
      reasonRow.textContent = `Reason: ${u.ban_reason}`;
      info.appendChild(reasonRow);
    }
    card.appendChild(info);

    if (state.isSuperAdmin) {
      const actions = document.createElement("div");
      actions.className = "data-actions";
      const btn = document.createElement("button");
      if (u.is_banned) {
        btn.className = "btn-approve";
        btn.textContent = "Unban";
        btn.addEventListener("click", () => setUserBan(u.id, false, null, btn));
      } else {
        btn.className = "btn-reject";
        btn.textContent = "🚫 Ban";
        btn.addEventListener("click", () => {
          const reason = prompt("Reason for suspending this user? (e.g. \"fake deposit screenshot\")");
          if (reason === null) return;
          setUserBan(u.id, true, reason || "Suspended by admin", btn);
        });
      }
      actions.appendChild(btn);
      card.appendChild(actions);
    }

    frag.appendChild(card);
  });
  list.appendChild(frag);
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
      }),
    });
    toast("Settings saved", "success");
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
