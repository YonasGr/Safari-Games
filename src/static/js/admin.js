const tg = window.Telegram?.WebApp;
tg?.ready();

const state = { telegramId: null, adminToken: null, isSuperAdmin: false, inTelegram: !!tg?.initData };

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
  // Preferred: Telegram's own signed initData - cryptographically proves
  // who's calling, can't be spoofed by typing a different id. Only used
  // when this panel was actually opened from within Telegram.
  if (state.inTelegram && tg?.initData) {
    headers["X-Telegram-Init-Data"] = tg.initData;
  } else {
    // Fallback for a plain desktop browser (no Telegram context to sign
    // anything): a claimed Telegram ID is only honored server-side if
    // paired with the correct admin token secret.
    headers["X-Telegram-Id"] = state.telegramId || "";
    headers["X-Admin-Token"] = state.adminToken || "";
  }
  const res = await fetch(path, { ...options, headers });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Request failed");
  return data;
}

async function login() {
  const me = await api("/api/admin/me");
  if (!me.is_admin) throw new Error("Access denied - this identity is not registered as an admin.");
  state.isSuperAdmin = me.is_super_admin;
  if (!state.inTelegram) {
    localStorage.setItem("ethio_bingo_admin_id", state.telegramId);
    localStorage.setItem("ethio_bingo_admin_token", state.adminToken);
  }
  document.getElementById("login-screen").classList.add("hidden");
  document.getElementById("admin-shell").classList.remove("hidden");
  document.getElementById("role-badge").textContent = state.isSuperAdmin ? "Super Admin" : "Admin";
  document.querySelectorAll(".super-only").forEach((el) => el.classList.toggle("hidden", !state.isSuperAdmin));
  await Promise.all([
    loadOverviewStats(),
    loadDeposits(),
    loadWithdrawals(),
    loadPaymentMethods(),
    loadUsers(),
    loadGames(),
    state.isSuperAdmin && loadAdmins(),
    state.isSuperAdmin && loadSettings(),
  ]);
}

function logout() {
  localStorage.removeItem("ethio_bingo_admin_id");
  localStorage.removeItem("ethio_bingo_admin_token");
  location.reload();
}

// --- Tabs ---
function wireTabs() {
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      document.getElementById(`tab-${btn.dataset.tab}`).classList.add("active");
    });
  });
}

// --- Deposits ---
async function loadDeposits() {
  const { deposits } = await api("/api/admin/deposits/pending");
  const list = document.getElementById("deposits-list");
  list.innerHTML = "";
  if (!deposits.length) {
    const p = document.createElement("p");
    p.className = "muted";
    p.textContent = "No pending deposits.";
    list.appendChild(p);
    return;
  }
  const frag = document.createDocumentFragment();
  deposits.forEach((d) => {
    const row = document.createElement("div");
    row.className = "admin-row";
    row.dataset.id = d.id;

    const info = document.createElement("div");
    info.className = "info";
    const nameStrong = document.createElement("strong");
    nameStrong.textContent = d.player_name;
    info.appendChild(nameStrong);
    info.appendChild(document.createElement("br"));
    info.appendChild(document.createTextNode(`${d.amount} ETB via ${d.payment_method}`));
    info.appendChild(document.createElement("br"));
    const dateSpan = document.createElement("span");
    dateSpan.className = "muted";
    dateSpan.textContent = new Date(d.created_at).toLocaleString();
    info.appendChild(dateSpan);
    if (d.screenshot_url) {
      info.appendChild(document.createElement("br"));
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
    row.appendChild(info);

    const actions = document.createElement("div");
    actions.className = "actions";
    const btnApprove = document.createElement("button");
    btnApprove.className = "btn-approve";
    btnApprove.dataset.action = "approve-deposit";
    btnApprove.dataset.id = d.id;
    btnApprove.textContent = "Approve";
    const btnReject = document.createElement("button");
    btnReject.className = "btn-reject";
    btnReject.dataset.action = "reject-deposit";
    btnReject.dataset.id = d.id;
    btnReject.textContent = "Reject";
    actions.append(btnApprove, btnReject);
    row.appendChild(actions);

    frag.appendChild(row);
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
    p.textContent = "No pending withdrawals.";
    list.appendChild(p);
    return;
  }
  const frag = document.createDocumentFragment();
  withdrawals.forEach((w) => {
    const row = document.createElement("div");
    row.className = "admin-row";
    row.dataset.id = w.id;

    const info = document.createElement("div");
    info.className = "info";
    const nameStrong = document.createElement("strong");
    nameStrong.textContent = w.legal_name;
    info.appendChild(nameStrong);
    info.appendChild(document.createTextNode(` (${w.player_name})`));
    info.appendChild(document.createElement("br"));
    info.appendChild(document.createTextNode(`${w.amount} ETB via ${w.payment_method} to ${w.withdrawal_address}`));
    info.appendChild(document.createElement("br"));
    const dateSpan = document.createElement("span");
    dateSpan.className = "muted";
    dateSpan.textContent = new Date(w.created_at).toLocaleString();
    info.appendChild(dateSpan);
    row.appendChild(info);

    const actions = document.createElement("div");
    actions.className = "actions";
    const btnApprove = document.createElement("button");
    btnApprove.className = "btn-approve";
    btnApprove.dataset.action = "approve-withdrawal";
    btnApprove.dataset.id = w.id;
    btnApprove.textContent = "Mark Paid";
    const btnReject = document.createElement("button");
    btnReject.className = "btn-reject";
    btnReject.dataset.action = "reject-withdrawal";
    btnReject.dataset.id = w.id;
    btnReject.textContent = "Reject & Refund";
    actions.append(btnApprove, btnReject);
    row.appendChild(actions);

    frag.appendChild(row);
  });
  list.appendChild(frag);
}

// --- Overview ---
async function loadOverviewStats() {
  try {
    const s = await api("/api/admin/report");
    const box = document.getElementById("overview-stats");
    const stats = [
      ["Room state", s.room_state],
      ["Players in round", s.players_in_round],
      ["Prize pool", `${s.prize_pool} ETB`],
      ["Pending deposits", s.pending_deposits],
      ["Pending withdrawals", s.pending_withdrawals],
      ["Registered users", s.registered_users],
      ["Games played (recent)", s.games_played_recent],
      ["Paid out (recent)", `${s.total_paid_out_recent} ETB`],
    ];
    box.innerHTML = "";
    const frag = document.createDocumentFragment();
    stats.forEach(([label, value]) => {
      const statBox = document.createElement("div");
      statBox.className = "stat-box";
      const valDiv = document.createElement("div");
      valDiv.className = "stat-value";
      valDiv.textContent = value;
      const labDiv = document.createElement("div");
      labDiv.className = "stat-label";
      labDiv.textContent = label;
      statBox.append(valDiv, labDiv);
      frag.appendChild(statBox);
    });
    box.appendChild(frag);
  } catch (e) {
    toast("Failed to load overview stats", "error");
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
      const row = document.createElement("div");
      row.className = "admin-row";
      row.dataset.id = g.id;
      row.style.flexDirection = "column";
      row.style.alignItems = "stretch";

      const info = document.createElement("div");
      info.className = "info";
      const stateStrong = document.createElement("strong");
      stateStrong.textContent = g.state.toUpperCase();
      info.appendChild(stateStrong);
      info.appendChild(document.createTextNode(` · ${g.players_count} cartela(s) · ${g.called_numbers_count} numbers called · Pool: ${g.prize_pool} ETB`));
      info.appendChild(document.createElement("br"));
      const dateSpan = document.createElement("span");
      dateSpan.className = "muted small";
      dateSpan.textContent = new Date(g.created_at).toLocaleString();
      info.appendChild(dateSpan);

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
      } else {
        const noWinner = document.createElement("span");
        noWinner.className = "muted small";
        noWinner.textContent = " No winner yet";
        info.appendChild(noWinner);
      }
      row.appendChild(info);
      frag.appendChild(row);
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
    const row = document.createElement("div");
    row.className = "admin-row";
    row.dataset.id = u.id;

    const info = document.createElement("div");
    info.className = "info";
    const nameStrong = document.createElement("strong");
    nameStrong.textContent = u.display_name;
    info.appendChild(nameStrong);
    info.appendChild(document.createTextNode(` (${u.telegram_id})`));
    info.appendChild(document.createElement("br"));
    info.appendChild(document.createTextNode(`${u.phone_number || "No phone"} · ${u.registration_state}`));
    info.appendChild(document.createElement("br"));
    const statsSpan = document.createElement("span");
    statsSpan.className = "muted small";
    statsSpan.textContent = `Balance: ${u.balance} ETB · Won: ${u.won_balance} ETB · Bonus: ${u.bonus_balance} ETB · Lifetime deposited: ${u.lifetime_deposited} ETB`;
    info.appendChild(statsSpan);
    row.appendChild(info);
    frag.appendChild(row);
  });
  list.appendChild(frag);
}

// --- Payment methods ---
async function loadPaymentMethods() {
  const { methods } = await api("/api/admin/payment-methods");
  const list = document.getElementById("payment-methods-list");
  list.innerHTML = "";
  const frag = document.createDocumentFragment();
  methods.forEach((m) => {
    const row = document.createElement("div");
    row.className = "admin-row";
    row.dataset.id = m.id;

    const info = document.createElement("div");
    info.className = "info";
    const nameStrong = document.createElement("strong");
    nameStrong.textContent = m.name;
    info.appendChild(nameStrong);
    info.appendChild(document.createTextNode(` (${m.key}) - ${m.account_info} / ${m.account_holder || "Yonas Girma"}`));
    info.appendChild(document.createElement("br"));
    const statusSpan = document.createElement("span");
    statusSpan.className = "muted";
    statusSpan.textContent = `${m.active ? "Active" : "Inactive"} · deposit:${m.supports_deposit} · withdrawal:${m.supports_withdrawal}`;
    info.appendChild(statusSpan);
    row.appendChild(info);

    const actions = document.createElement("div");
    actions.className = "actions";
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
    row.appendChild(actions);

    frag.appendChild(row);
  });
  list.appendChild(frag);
  list._methods = methods;
}

document.getElementById("payment-method-form").addEventListener("submit", async (e) => {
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
    const row = document.createElement("div");
    row.className = "admin-row";
    row.dataset.id = a.telegram_id;

    const info = document.createElement("div");
    info.className = "info";
    info.textContent = `${a.telegram_id} ${a.is_super_admin ? "👑 Super Admin" : ""}`;
    row.appendChild(info);

    const actions = document.createElement("div");
    actions.className = "actions";
    if (!a.is_super_admin) {
      const btnRemove = document.createElement("button");
      btnRemove.className = "btn-delete";
      btnRemove.dataset.action = "remove-admin";
      btnRemove.dataset.id = a.telegram_id;
      btnRemove.textContent = "Remove";
      actions.appendChild(btnRemove);
    }
    row.appendChild(actions);
    frag.appendChild(row);
  });
  list.appendChild(frag);
}

document.getElementById("add-admin-form").addEventListener("submit", async (e) => {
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
  document.getElementById("s-countdown").value = s.lobby_countdown_seconds;
  document.getElementById("s-draw-interval").value = s.draw_interval;
  document.getElementById("s-min-dep").value = s.min_deposit;
  document.getElementById("s-max-dep").value = s.max_deposit;
  document.getElementById("s-min-wd").value = s.min_withdrawal;
  document.getElementById("s-max-wd").value = s.max_withdrawal;
  document.getElementById("s-payout").value = s.payout_ratio;
}

document.getElementById("settings-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    await api("/api/admin/settings", {
      method: "PUT",
      body: JSON.stringify({
        stake_amount: Number(document.getElementById("s-stake").value),
        free_credit_amount: Number(document.getElementById("s-bonus").value),
        lobby_countdown_seconds: Number(document.getElementById("s-countdown").value),
        draw_interval: Number(document.getElementById("s-draw-interval").value),
        min_deposit: Number(document.getElementById("s-min-dep").value),
        max_deposit: Number(document.getElementById("s-max-dep").value),
        min_withdrawal: Number(document.getElementById("s-min-wd").value),
        max_withdrawal: Number(document.getElementById("s-max-wd").value),
        payout_ratio: Number(document.getElementById("s-payout").value),
      }),
    });
    toast("Settings saved", "success");
  } catch (err) {
    toast(err.message, "error");
  }
});

// --- Row action delegation ---
document.addEventListener("click", async (e) => {
  const btn = e.target.closest("button[data-action]");
  if (!btn) return;
  const { action, id } = btn.dataset;
  try {
    if (action === "approve-deposit") { await api(`/api/admin/deposits/${id}/approve`, { method: "POST" }); await loadDeposits(); toast("Deposit approved", "success"); }
    if (action === "reject-deposit") { await api(`/api/admin/deposits/${id}/reject`, { method: "POST", body: "{}" }); await loadDeposits(); toast("Deposit rejected", "success"); }
    if (action === "approve-withdrawal") { await api(`/api/admin/withdrawals/${id}/approve`, { method: "POST" }); await loadWithdrawals(); toast("Withdrawal marked paid", "success"); }
    if (action === "reject-withdrawal") { await api(`/api/admin/withdrawals/${id}/reject`, { method: "POST", body: "{}" }); await loadWithdrawals(); toast("Withdrawal rejected & refunded", "success"); }
    if (action === "delete-method") { await api(`/api/admin/payment-methods/${id}`, { method: "DELETE" }); await loadPaymentMethods(); toast("Payment method deleted", "success"); }
    if (action === "remove-admin") { await api(`/api/admin/admins/${id}`, { method: "DELETE" }); await loadAdmins(); toast("Admin removed", "success"); }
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
    toast(err.message, "error");
  }
});

async function main() {
  wireTabs();

  if (state.inTelegram) {
    // Inside Telegram: identity is proven by the signed initData itself -
    // no manual ID entry, nothing to spoof.
    const loginScreen = document.getElementById("login-screen");
    loginScreen.innerHTML = "";
    const h2 = document.createElement("h2");
    h2.textContent = "🔐 Signing in...";
    const p = document.createElement("p");
    p.className = "muted";
    p.textContent = "Verifying your Telegram identity.";
    loginScreen.append(h2, p);
    try {
      await login();
    } catch (err) {
      loginScreen.innerHTML = "";
      const h2Err = document.createElement("h2");
      h2Err.textContent = "🔐 Access Denied";
      const pErr = document.createElement("p");
      pErr.className = "error-text";
      pErr.textContent = err.message;
      loginScreen.append(h2Err, pErr);
    }
    return;
  }

  // Plain browser (no Telegram context): requires both a claimed
  // Telegram ID and the admin token secret - disabled entirely unless
  // ADMIN_PANEL_ACCESS_TOKEN is configured server-side.
  const savedId = localStorage.getItem("ethio_bingo_admin_id") || "";
  const savedToken = localStorage.getItem("ethio_bingo_admin_token") || "";
  document.getElementById("login-telegram-id").value = savedId;
  document.getElementById("login-admin-token").value = savedToken;

  document.getElementById("login-btn").addEventListener("click", async () => {
    const id = document.getElementById("login-telegram-id").value.trim();
    const token = document.getElementById("login-admin-token").value.trim();
    if (!id || !token) {
      document.getElementById("login-error").textContent = "Both Telegram ID and admin token are required outside Telegram.";
      return;
    }
    state.telegramId = id;
    state.adminToken = token;
    try {
      await login();
    } catch (err) {
      document.getElementById("login-error").textContent = err.message;
    }
  });
  document.getElementById("logout-btn").addEventListener("click", logout);

  if (savedId && savedToken) {
    state.telegramId = savedId;
    state.adminToken = savedToken;
    try {
      await login();
    } catch (err) {
      document.getElementById("login-error").textContent = err.message;
    }
  }
}

main();
