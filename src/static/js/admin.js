const tg = window.Telegram?.WebApp;
tg?.ready();

const state = { telegramId: null, isSuperAdmin: false };

function toast(msg, kind = "info") {
  const el = document.getElementById("admin-toast");
  el.textContent = msg;
  el.className = `toast ${kind}`;
  el.classList.remove("hidden");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => el.classList.add("hidden"), 3500);
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      "X-Telegram-Id": state.telegramId || "",
      ...(options.headers || {}),
    },
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Request failed");
  return data;
}

async function login(telegramId) {
  state.telegramId = telegramId;
  const me = await api("/api/admin/me");
  if (!me.is_admin) throw new Error("This Telegram ID is not registered as an admin.");
  state.isSuperAdmin = me.is_super_admin;
  localStorage.setItem("ethio_bingo_admin_id", telegramId);
  document.getElementById("login-screen").classList.add("hidden");
  document.getElementById("admin-shell").classList.remove("hidden");
  document.getElementById("role-badge").textContent = state.isSuperAdmin ? "Super Admin" : "Admin";
  document.querySelectorAll(".super-only").forEach((el) => el.classList.toggle("hidden", !state.isSuperAdmin));
  await Promise.all([loadDeposits(), loadWithdrawals(), loadPaymentMethods(), state.isSuperAdmin && loadAdmins(), state.isSuperAdmin && loadSettings()]);
}

function logout() {
  localStorage.removeItem("ethio_bingo_admin_id");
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
  list.innerHTML = deposits.length
    ? deposits
        .map(
          (d) => `<div class="admin-row" data-id="${d.id}">
            <div class="info"><strong>${d.player_name}</strong><br>${d.amount} ETB via ${d.payment_method}<br><span class="muted">${new Date(d.created_at).toLocaleString()}</span>
            ${d.screenshot_url ? `<br><a href="${d.screenshot_url}" target="_blank"><img src="${d.screenshot_url}" class="deposit-thumb" alt="Payment screenshot"></a>` : ""}</div>
            <div class="actions">
              <button class="btn-approve" data-action="approve-deposit" data-id="${d.id}">Approve</button>
              <button class="btn-reject" data-action="reject-deposit" data-id="${d.id}">Reject</button>
            </div>
          </div>`
        )
        .join("")
    : `<p class="muted">No pending deposits.</p>`;
}

// --- Withdrawals ---
async function loadWithdrawals() {
  const { withdrawals } = await api("/api/admin/withdrawals/pending");
  const list = document.getElementById("withdrawals-list");
  list.innerHTML = withdrawals.length
    ? withdrawals
        .map(
          (w) => `<div class="admin-row" data-id="${w.id}">
            <div class="info"><strong>${w.legal_name}</strong> (${w.player_name})<br>${w.amount} ETB via ${w.payment_method} to ${w.withdrawal_address}<br><span class="muted">${new Date(w.created_at).toLocaleString()}</span></div>
            <div class="actions">
              <button class="btn-approve" data-action="approve-withdrawal" data-id="${w.id}">Mark Paid</button>
              <button class="btn-reject" data-action="reject-withdrawal" data-id="${w.id}">Reject & Refund</button>
            </div>
          </div>`
        )
        .join("")
    : `<p class="muted">No pending withdrawals.</p>`;
}

// --- Payment methods ---
async function loadPaymentMethods() {
  const { methods } = await api("/api/admin/payment-methods");
  const list = document.getElementById("payment-methods-list");
  list.innerHTML = methods
    .map(
      (m) => `<div class="admin-row" data-id="${m.id}">
        <div class="info"><strong>${m.name}</strong> (${m.key}) - ${m.account_info} / ${m.account_holder || "Yonas Girma"}<br>
        <span class="muted">${m.active ? "Active" : "Inactive"} · deposit:${m.supports_deposit} · withdrawal:${m.supports_withdrawal}</span></div>
        <div class="actions">
          <button class="btn-approve" data-action="edit-method" data-id="${m.id}">Edit</button>
          <button class="btn-delete" data-action="delete-method" data-id="${m.id}">Delete</button>
        </div>
      </div>`
    )
    .join("");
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
  list.innerHTML = admins
    .map(
      (a) => `<div class="admin-row" data-id="${a.telegram_id}">
        <div class="info">${a.telegram_id} ${a.is_super_admin ? "👑 Super Admin" : ""}</div>
        <div class="actions">${a.is_super_admin ? "" : `<button class="btn-delete" data-action="remove-admin" data-id="${a.telegram_id}">Remove</button>`}</div>
      </div>`
    )
    .join("");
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
  const tgUser = tg?.initDataUnsafe?.user;
  const savedId = localStorage.getItem("ethio_bingo_admin_id");
  const prefill = (tgUser && String(tgUser.id)) || savedId || "";
  document.getElementById("login-telegram-id").value = prefill;

  document.getElementById("login-btn").addEventListener("click", async () => {
    const id = document.getElementById("login-telegram-id").value.trim();
    if (!id) return;
    try {
      await login(id);
    } catch (err) {
      document.getElementById("login-error").textContent = err.message;
    }
  });
  document.getElementById("logout-btn").addEventListener("click", logout);

  if (prefill) {
    try {
      await login(prefill);
    } catch (err) {
      document.getElementById("login-error").textContent = err.message;
    }
  }
}

main();
