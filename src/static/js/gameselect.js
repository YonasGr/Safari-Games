// Safari Games - game selection hub
//
// This page is the shared entry point for every game and the ONE place
// the profile/wallet (deposit, withdraw, transaction history, referrals)
// lives - that's account-level functionality, shared across every game,
// not specific to any one of them. Each game itself (Bingo, Fruit Reels,
// Keno) is its own separate page with its own header that shows balance
// read-only; tapping a game card here just navigates there.
//
// The wallet/profile code below is ported directly from app.js (Bingo's
// former all-in-one page) rather than rewritten from scratch - it's
// tested, working, real-money-handling code, and this move is a relocate,
// not a rebuild.

const tg = window.Telegram?.WebApp;
tg?.ready();
tg?.expand();

const API = "";

const state = {
  playerId: null,
  telegramId: null,
  displayName: "Player",
  supportContact: "@safari_support_1",
  paymentMethods: [],
  withdrawAccounts: {},
  selectedDepositMethod: null,
  selectedWithdrawMethod: null,
  depositScreenshotDataUrl: null,
};

// ---------------------------------------------------------------------
// Identity
// ---------------------------------------------------------------------
function initIdentity() {
  const user = tg?.initDataUnsafe?.user;
  if (user) {
    state.telegramId = String(user.id);
    state.playerId = `tg_${user.id}`;
    state.displayName = [user.first_name, user.last_name].filter(Boolean).join(" ") || user.username || "Player";
    return;
  }
  throw new Error("For your security, this must be opened from the official Telegram bot.");
}

// ---------------------------------------------------------------------
// View + toast helpers
// ---------------------------------------------------------------------
function showView(id) {
  document.querySelectorAll(".view").forEach((v) => v.classList.remove("active"));
  document.getElementById(id)?.classList.add("active");
}

function toast(msg, kind = "info") {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.className = `toast ${kind}`;
  el.classList.remove("hidden");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => el.classList.add("hidden"), 3500);
}

async function api(path, options = {}) {
  const headers = { "Content-Type": "application/json", ...(options.headers || {}) };
  if (tg?.initData) headers["X-Telegram-Init-Data"] = tg.initData;
  const res = await fetch(`${API}${path}`, { ...options, headers });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = new Error(data.detail || `Request failed (${res.status})`);
    err.status = res.status;
    throw err;
  }
  return data;
}

function isIdentityError(e) {
  return e && e.status === 403;
}

function openModal(id) { document.getElementById(id).classList.remove("hidden"); }
function closeModal(id) { document.getElementById(id).classList.add("hidden"); }

// ---------------------------------------------------------------------
// Wallet / header
// ---------------------------------------------------------------------
async function refreshWallet() {
  try {
    const wallet = await api(`/api/wallet/${state.playerId}`);
    document.getElementById("balance-real").textContent = wallet.balance;
  } catch (e) { /* non-fatal - header just won't update this tick */ }
}

async function loadPaymentMethods() {
  const data = await api("/api/payment-methods");
  state.paymentMethods = data.methods;
}

// ---------------------------------------------------------------------
// Game selection cards
// ---------------------------------------------------------------------
const GAME_ROUTES = { bingo: "/bingo", slots: "/slots", keno: "/keno", aviator: "/aviator" };

function wireGameCards() {
  document.querySelectorAll(".game-card[data-game]").forEach((card) => {
    card.addEventListener("click", () => {
      const game = card.dataset.game;
      const url = GAME_ROUTES[game];
      if (url) window.location.href = url;
    });
  });
}

// ---------------------------------------------------------------------
// Deposit modal
// ---------------------------------------------------------------------
function getMethodLogo(method) {
  const key = (method?.key || "").toLowerCase();
  const name = (method?.name || "").toLowerCase();
  if (key.includes("tele") || name.includes("tele")) return "/static/img/payment/telebirr.png";
  if (key.includes("cbe") || name.includes("cbe")) return "/static/img/payment/cbebirr.png";
  return null;
}

/** Builds a method-card button (logo + name) used by both the deposit and
 * withdraw method pickers. */
function buildMethodCard(method, label, onSelect) {
  const btn = document.createElement("button");
  btn.className = "method-card";
  btn.type = "button";

  const logoUrl = getMethodLogo(method);
  if (logoUrl) {
    const img = document.createElement("img");
    img.className = "method-card-logo";
    img.src = logoUrl;
    img.alt = label;
    btn.appendChild(img);
  } else {
    const placeholder = document.createElement("span");
    placeholder.className = "method-card-logo placeholder";
    placeholder.textContent = "💳";
    btn.appendChild(placeholder);
  }

  const nameSpan = document.createElement("span");
  nameSpan.textContent = label;
  btn.appendChild(nameSpan);

  const check = document.createElement("span");
  check.className = "method-card-check";
  check.textContent = "✓";
  btn.appendChild(check);

  btn.addEventListener("click", onSelect);
  return btn;
}

/** Any element with data-copy="<value>" becomes tap-to-copy with a
 * "Copied!" confirmation toast - used for every payment account number
 * shown anywhere in the app. */
function wireCopyableElements(root) {
  root.querySelectorAll("[data-copy]").forEach((el) => {
    el.addEventListener("click", async () => {
      const value = el.dataset.copy;
      try {
        await navigator.clipboard.writeText(value);
      } catch (e) {
        const tmp = document.createElement("textarea");
        tmp.value = value;
        tmp.style.position = "fixed";
        tmp.style.opacity = "0";
        document.body.appendChild(tmp);
        tmp.select();
        try { document.execCommand("copy"); } catch (e2) { /* give up silently */ }
        document.body.removeChild(tmp);
      }
      toast("Copied!", "success");
    });
  });
}

async function openDepositModal() {
  try {
    await loadPaymentMethods();
  } catch (e) {
    toast("የመክፈያ ዘዴዎችን መጫን አልተቻለም። እባክዎ እንደገና ይሞክሩ።", "error");
    return;
  }
  const list = document.getElementById("deposit-methods");
  list.innerHTML = "";
  const methods = state.paymentMethods.filter((m) => m.supports_deposit);

  if (methods.length === 0) {
    const p = document.createElement("p");
    p.className = "muted small";
    p.textContent = "በአሁኑ ጊዜ ገንዘብ ማስገቢያ የመክፈያ ዘዴ አልተዘጋጀም። እባክዎ የድጋፍ ቡድኑን ያነጋግሩ።";
    list.appendChild(p);
  } else {
    const groups = {};
    methods.forEach((m) => {
      if (!groups[m.name]) groups[m.name] = [];
      groups[m.name].push(m);
    });

    Object.keys(groups).sort().forEach((name) => {
      const group = groups[name];
      const btn = buildMethodCard(group[0], name, () => {
        document.querySelectorAll("#deposit-methods .method-card").forEach((b) => b.classList.remove("selected"));
        btn.classList.add("selected");
        if (group.length === 1) {
          selectDepositMethod(group[0].key);
        } else {
          showDepositAccountSelector(name, group);
        }
      });
      list.appendChild(btn);
    });
  }
  document.getElementById("deposit-account-info").classList.add("hidden");
  document.getElementById("deposit-amount").value = "";
  if (document.getElementById("deposit-sms-text")) {
    const smsEl = document.getElementById("deposit-sms-text");
    smsEl.value = "";
    autoGrowTextarea(smsEl);
  }
  document.getElementById("deposit-screenshot").value = "";
  document.getElementById("deposit-screenshot-preview").classList.add("hidden");
  state.depositScreenshotDataUrl = null;
  try {
    const limits = await api(`/api/wallet/${state.playerId}/limits`);
    document.getElementById("deposit-limits").textContent = `ዝቅተኛው ${limits.min_deposit} ብር · ከፍተኛው ${limits.max_deposit} ብር`;
  } catch (e) { /* non-fatal */ }
  openModal("deposit-modal");
}

function selectDepositMethod(key) {
  state.selectedDepositMethod = key;
  const method = state.paymentMethods.find((m) => m.key === key);
  const box = document.getElementById("deposit-account-info");
  if (method) {
    box.innerHTML = "";

    const logoUrl = getMethodLogo(method);
    if (logoUrl) {
      const img = document.createElement("img");
      img.className = "account-info-logo";
      img.src = logoUrl;
      img.alt = method.name;
      box.appendChild(img);
    }

    const body = document.createElement("div");
    body.className = "account-info-body";

    const nameStrong = document.createElement("span");
    nameStrong.className = "account-info-name";
    nameStrong.textContent = method.name;
    body.appendChild(nameStrong);

    const row1 = document.createElement("div");
    row1.className = "account-info-row";
    row1.appendChild(document.createTextNode(`የሂሳብ ባለቤት፦ ${method.account_holder || "አልተገለጸም"}`));
    body.appendChild(row1);

    const row2 = document.createElement("div");
    row2.className = "account-info-row";
    row2.appendChild(document.createTextNode("የሂሳብ ቁጥር፦ "));
    const copySpan = document.createElement("span");
    copySpan.className = "copyable";
    copySpan.dataset.copy = method.account_info;
    copySpan.title = "ለመቅዳት ይንኩ";
    copySpan.textContent = `${method.account_info} 📋`;
    row2.appendChild(copySpan);
    body.appendChild(row2);

    if (method.instructions) {
      const instrSpan = document.createElement("div");
      instrSpan.className = "muted small";
      instrSpan.style.marginTop = "4px";
      instrSpan.textContent = method.instructions;
      body.appendChild(instrSpan);
    }

    box.appendChild(body);
    box.classList.remove("hidden");
    wireCopyableElements(box);
  }
}

function showDepositAccountSelector(name, accounts) {
  const box = document.getElementById("deposit-account-info");
  box.innerHTML = "";
  box.classList.remove("hidden");
  box.style.display = "block";

  const title = document.createElement("p");
  title.className = "small muted";
  title.style.marginBottom = "8px";
  title.textContent = `ገንዘቡን የሚልኩበትን ${name} ሂሳብ ይምረጡ፦`;
  box.appendChild(title);

  const grid = document.createElement("div");
  grid.style.display = "grid";
  grid.style.gap = "8px";

  accounts.forEach((m) => {
    const btn = document.createElement("button");
    btn.className = "secondary-btn";
    btn.style.margin = "0";
    btn.style.fontSize = "0.85rem";
    btn.style.padding = "10px";
    btn.style.textAlign = "left";
    btn.textContent = `${m.account_holder} (${m.account_info})`;
    btn.addEventListener("click", () => {
      box.style.display = "flex";
      selectDepositMethod(m.key);
    });
    grid.appendChild(btn);
  });
  box.appendChild(grid);
}

function wireDepositScreenshotInput() {
  document.getElementById("deposit-screenshot")?.addEventListener("change", (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    if (file.size > 6 * 1024 * 1024) {
      toast("የመረጡት ስክሪንሾት ከ6 ሜጋባይት መብለጥ የለበትም።", "error");
      e.target.value = "";
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      state.depositScreenshotDataUrl = reader.result;
      const preview = document.getElementById("deposit-screenshot-preview");
      preview.src = reader.result;
      preview.classList.remove("hidden");
    };
    reader.readAsDataURL(file);
  });
}

/** Grows a textarea's height to fit its content instead of scrolling
 * internally - used for the deposit SMS box since pasted SMS text
 * varies a lot in length. */
function autoGrowTextarea(el) {
  el.style.height = "auto";
  el.style.height = `${el.scrollHeight}px`;
}

function wireAutoGrowTextareas() {
  const el = document.getElementById("deposit-sms-text");
  if (!el) return;
  const grow = () => autoGrowTextarea(el);
  el.addEventListener("input", grow);
  el.addEventListener("paste", () => setTimeout(grow, 0));
  grow();
}

async function submitDeposit() {
  const amount = Number(document.getElementById("deposit-amount").value);
  const smsText = document.getElementById("deposit-sms-text")?.value?.trim();

  if (!state.selectedDepositMethod) return toast("መጀመሪያ ገንዘብ የሚልኩበትን የመክፈያ ዘዴ ይምረጡ።", "error");
  if (!amount) return toast("የላኩትን የገንዘብ መጠን ያስገቡ።", "error");
  if (!smsText) return toast("የግብይቱን ኤስኤምኤስ መልዕክት ሙሉውን ይለጥፉ፤ ይህ መረጃ ያስፈልጋል።", "error");
  if (!state.depositScreenshotDataUrl) {
    return toast("የግብይቱን ስክሪንሾት ያያይዙ፤ ያለ ስክሪንሾት የገንዘብ ማስገቢያ ጥያቄውን መላክ አይቻልም።", "error");
  }
  const btn = document.getElementById("deposit-submit-btn");
  btn.disabled = true;
  try {
    const res = await api(`/api/wallet/${state.playerId}/deposit`, {
      method: "POST",
      body: JSON.stringify({
        amount,
        payment_method: state.selectedDepositMethod,
        sms_text: smsText,
        screenshot_base64: state.depositScreenshotDataUrl,
      }),
    });
    toast(res.message, "success");
    closeModal("deposit-modal");
    refreshWallet();
  } catch (e) {
    toast(e.message, "error");
  } finally {
    btn.disabled = false;
  }
}

// ---------------------------------------------------------------------
// Withdraw modal
// ---------------------------------------------------------------------
async function openWithdrawModal() {
  try {
    await loadPaymentMethods();
  } catch (e) {
    toast("የመክፈያ ዘዴዎችን መጫን አልተቻለም። እባክዎ እንደገና ይሞክሩ።", "error");
    return;
  }
  try {
    const res = await api(`/api/wallet/${state.playerId}/withdrawal-accounts`);
    state.withdrawAccounts = res.accounts || {};
  } catch (e) {
    state.withdrawAccounts = {};
  }
  const list = document.getElementById("withdraw-methods");
  list.innerHTML = "";
  const methods = state.paymentMethods.filter((m) => m.supports_withdrawal);

  if (methods.length === 0) {
    const p = document.createElement("p");
    p.className = "muted small";
    p.textContent = "በአሁኑ ጊዜ ገንዘብ ማውጫ የመክፈያ ዘዴ አልተዘጋጀም። እባክዎ የድጋፍ ቡድኑን ያነጋግሩ።";
    list.appendChild(p);
  } else {
    methods.forEach((m) => {
      const btn = buildMethodCard(m, m.name, () => {
        document.querySelectorAll("#withdraw-methods .method-card").forEach((b) => b.classList.remove("selected"));
        btn.classList.add("selected");
        selectWithdrawMethod(m.key);
      });
      list.appendChild(btn);
    });
  }
  document.getElementById("withdraw-address-step").classList.remove("hidden");
  document.getElementById("withdraw-form-step").classList.add("hidden");
  try {
    const [limits, wallet] = await Promise.all([
      api(`/api/wallet/${state.playerId}/limits`),
      api(`/api/wallet/${state.playerId}`),
    ]);
    document.getElementById("withdraw-limits").textContent =
      `ማውጣት የሚችሉት የአሸነፉትን ገንዘብ ብቻ ነው፦ ${wallet.won_balance} ብር። ዝቅተኛው ${limits.min_withdrawal} ብር · ከፍተኛው ${limits.max_withdrawal} ብር። ` +
      "ያስገቡትን ገንዘብ ለጨዋታ መጠቀም ይችላሉ፤ በቀጥታ ማውጣት ግን አይችሉም።";
  } catch (e) { /* non-fatal */ }
  openModal("withdraw-modal");
}

function selectWithdrawMethod(key) {
  state.selectedWithdrawMethod = key;
  const method = state.paymentMethods.find((m) => m.key === key);
  document.getElementById("withdraw-method-name").textContent = method?.name || "የመክፈያ";
  const existing = state.withdrawAccounts[key];
  document.getElementById("withdraw-address").value = existing || "";
  document.getElementById("withdraw-form-step").classList.toggle("hidden", !existing);
}

async function saveWithdrawAddress() {
  if (!state.selectedWithdrawMethod) return toast("መጀመሪያ ገንዘቡ የሚገባበትን የመክፈያ ዘዴ ይምረጡ።", "error");
  const address = document.getElementById("withdraw-address").value.trim();
  if (!address) return toast("ገንዘቡ የሚገባበትን የሂሳብ ቁጥር ያስገቡ።", "error");
  try {
    await api(`/api/wallet/${state.playerId}/withdrawal-accounts`, {
      method: "POST",
      body: JSON.stringify({ method_key: state.selectedWithdrawMethod, address }),
    });
    state.withdrawAccounts[state.selectedWithdrawMethod] = address;
    document.getElementById("withdraw-form-step").classList.remove("hidden");
    toast("የሂሳብ ቁጥሩ ተቀምጧል።", "success");
  } catch (e) {
    toast(e.message, "error");
  }
}

async function submitWithdrawal() {
  const amount = Number(document.getElementById("withdraw-amount").value);
  const legalName = document.getElementById("withdraw-legal-name").value.trim();
  if (!state.selectedWithdrawMethod) return toast("መጀመሪያ ገንዘቡ የሚገባበትን የመክፈያ ዘዴ ይምረጡ።", "error");
  if (!amount) return toast("ማውጣት የሚፈልጉትን የገንዘብ መጠን ያስገቡ።", "error");
  if (!legalName) return toast("በመክፈያ ሂሳቡ ላይ የተመዘገበውን ሙሉ ስም ያስገቡ።", "error");
  try {
    const res = await api(`/api/wallet/${state.playerId}/withdraw`, {
      method: "POST",
      body: JSON.stringify({ amount, payment_method: state.selectedWithdrawMethod, legal_name: legalName }),
    });
    toast(res.message, "success");
    closeModal("withdraw-modal");
    refreshWallet();
  } catch (e) {
    toast(e.message, "error");
  }
}

// ---------------------------------------------------------------------
// History modal
// ---------------------------------------------------------------------
async function openHistoryModal() {
  const res = await api(`/api/wallet/${state.playerId}/transactions`);
  const list = document.getElementById("history-list");
  list.innerHTML = "";
  if (res.transactions.length === 0) {
    const p = document.createElement("p");
    p.className = "muted";
    p.textContent = "No transactions yet.";
    list.appendChild(p);
  } else {
    const frag = document.createDocumentFragment();
    res.transactions.forEach((t) => {
      const row = document.createElement("div");
      row.className = "history-row";

      const type = document.createElement("span");
      type.textContent = t.type.replace(/_/g, " ");

      const amt = document.createElement("span");
      amt.className = t.amount >= 0 ? "positive" : "negative";
      amt.textContent = `${t.amount >= 0 ? "+" : ""}${t.amount} ETB`;

      const status = document.createElement("span");
      status.className = "muted small";
      status.textContent = t.status;

      row.append(type, amt, status);
      frag.appendChild(row);
    });
    list.appendChild(frag);
  }
  openModal("history-modal");
}

// ---------------------------------------------------------------------
// Profile drawer
// ---------------------------------------------------------------------
function getSupportLink() {
  const contact = state.supportContact || "@safari_support_1";
  if (contact.startsWith("@")) return `https://t.me/${contact.substring(1)}`;
  if (contact.startsWith("http://") || contact.startsWith("https://")) return contact;
  return `https://t.me/${contact}`;
}

function openProfileDrawer() {
  document.getElementById("profile-backdrop").classList.remove("hidden");
  document.getElementById("profile-drawer").classList.add("open");
  updateLinkTelegramVisibility();
  populateProfileDrawer();
}

function closeProfileDrawer() {
  document.getElementById("profile-backdrop").classList.add("hidden");
  document.getElementById("profile-drawer").classList.remove("open");
}

async function populateProfileDrawer() {
  const fields = document.getElementById("profile-fields");
  fields.innerHTML = "";
  const loadingMsg = document.createElement("p");
  loadingMsg.className = "muted small";
  loadingMsg.textContent = "Loading...";
  fields.appendChild(loadingMsg);

  const tgUser = tg?.initDataUnsafe?.user;
  let profile = null;
  try {
    profile = await api(`/api/profile/${state.playerId}`);
  } catch (e) {
    fields.innerHTML = "";
    const errorMsg = document.createElement("p");
    errorMsg.className = "muted small";
    errorMsg.textContent = isIdentityError(e)
      ? "Session needs refresh — close and reopen the app from Telegram."
      : "Profile info unavailable — it will update automatically.";
    fields.appendChild(errorMsg);
    setTimeout(() => populateProfileDrawer(), 8000);
    return;
  }

  fields.innerHTML = "";
  const frag = document.createDocumentFragment();

  const addSection = (title, items) => {
    const head = document.createElement("div");
    head.className = "profile-section-title";
    head.textContent = title;
    frag.appendChild(head);

    const group = document.createElement("div");
    group.className = "profile-group";
    items.forEach(([label, value, extraClass]) => {
      const field = document.createElement("div");
      field.className = "profile-field";
      const lbl = document.createElement("span");
      lbl.className = "label";
      lbl.textContent = label;
      const val = document.createElement("span");
      val.className = "value" + (extraClass ? ` ${extraClass}` : "");
      val.textContent = value;
      field.append(lbl, val);
      group.appendChild(field);
    });
    frag.appendChild(group);
  };

  addSection("Identity", [
    ["Name", tgUser ? [tgUser.first_name, tgUser.last_name].filter(Boolean).join(" ") : profile.display_name || "-"],
    ["Username", tgUser?.username ? `@${tgUser.username}` : "-"],
    ["User ID", String(tgUser?.id || profile.telegram_id || "-")],
  ]);

  addSection("Account", [
    ["Contact", profile.phone_number || "Not shared"],
    ["Status", profile.is_registered ? "Registered" : "Unregistered", profile.is_registered ? "success" : ""],
  ]);

  addSection("Wallet", [
    ["Total Balance", `${profile.balance} ETB`, "highlight"],
    ["Withdrawable", `${profile.won_balance} ETB`, "success"],
    ["Bonus Credit", `${profile.bonus_balance} ETB`],
    ["Lifetime In", `${profile.lifetime_deposited} ETB`],
  ]);

  fields.appendChild(frag);
}

// ---------------------------------------------------------------------
// Referral modal
// ---------------------------------------------------------------------
async function openReferralModal() {
  openModal("referral-modal");
  const content = document.getElementById("referral-modal-content");
  content.innerHTML = '<div class="loader" style="margin: 2rem auto;"></div>';

  try {
    const ref = await api(`/api/referral-link/${state.playerId}`);
    content.innerHTML = "";

    const statsRow = document.createElement("div");
    statsRow.className = "referral-stats-row";
    statsRow.innerHTML = `
      <div class="ref-stat">
        <span class="ref-stat-val">${ref.total_invited || 0}</span>
        <span class="ref-stat-lbl">Total Invited</span>
      </div>
      <div class="ref-stat">
        <span class="ref-stat-val">${ref.referral_count}/${ref.max_referrals}</span>
        <span class="ref-stat-lbl">Paid Invites</span>
      </div>
      <div class="ref-stat">
        <span class="ref-stat-val">${ref.bonus_per_referral} ETB</span>
        <span class="ref-stat-lbl">Per Invite</span>
      </div>
    `;
    content.appendChild(statsRow);

    const label = document.createElement("label");
    label.className = "field-label";
    label.textContent = "Your Referral Link";

    const linkWrap = document.createElement("div");
    linkWrap.className = "referral-link-wrap";

    const linkInput = document.createElement("input");
    linkInput.type = "text";
    linkInput.readOnly = true;
    linkInput.className = "referral-link-input";
    linkInput.value = ref.referral_link;

    const copyBtn = document.createElement("button");
    copyBtn.className = "referral-copy-btn";
    copyBtn.textContent = "Copy";

    copyBtn.addEventListener("click", async () => {
      try {
        if (navigator.clipboard) {
          await navigator.clipboard.writeText(ref.referral_link);
        } else {
          linkInput.select();
          document.execCommand("copy");
        }
        copyBtn.textContent = "Copied!";
        setTimeout(() => { copyBtn.textContent = "Copy"; }, 2000);
        toast("Copied!", "success");
      } catch (_) {
        toast("Could not copy", "error");
      }
    });

    linkWrap.append(linkInput, copyBtn);
    content.append(label, linkWrap);

    const shareBtn = document.createElement("button");
    shareBtn.className = "referral-share-btn";
    shareBtn.textContent = "📤 Share via Telegram";
    shareBtn.addEventListener("click", () => {
      const freeCredit = ref.free_credit_amount || 50;
      const shareText = `🎮 Join me on Safari Games! 🎪\n\nI'm playing Ethio Bingo, the ultimate live 75-ball bingo game! Play with real people, win awesome payouts, and claim your ${freeCredit} ETB FREE welcome credit immediately! 💰\n\n👇 TAP HERE TO PLAY NOW AND CLAIM YOUR FREE CREDIT! 👇`;
      const shareUrl = `https://t.me/share/url?url=${encodeURIComponent(ref.referral_link)}&text=${encodeURIComponent(shareText)}`;
      if (tg?.openTelegramLink) {
        tg.openTelegramLink(shareUrl);
      } else {
        window.open(shareUrl, "_blank");
      }
    });
    content.appendChild(shareBtn);

    if (ref.slots_remaining <= 0) {
      const maxMsg = document.createElement("p");
      maxMsg.className = "muted small";
      maxMsg.style.textAlign = "center";
      maxMsg.style.marginTop = "1rem";
      maxMsg.textContent = `You've reached the maximum of ${ref.max_referrals} referrals. Well done! 🎉`;
      content.appendChild(maxMsg);
    }
  } catch (err) {
    content.innerHTML = '<p class="muted small" style="text-align: center; padding: 1rem 0;">Failed to load referral stats. Please make sure you are registered through the Telegram bot first.</p>';
  }
}

function openSupport() {
  const link = getSupportLink();
  if (tg?.openTelegramLink) {
    tg.openTelegramLink(link);
  } else {
    window.open(link, "_blank");
  }
}

// ---------------------------------------------------------------------
// Link Telegram Account (for players using the web version outside
// Telegram) - see /api/link/* in the backend.
// ---------------------------------------------------------------------
function updateLinkTelegramVisibility() {
  const row = document.getElementById("link-telegram-row");
  const linkedRow = document.getElementById("link-telegram-linked-row");
  if (!row || !linkedRow) return;

  if (tg?.initData) {
    row.classList.add("hidden");
    linkedRow.classList.add("hidden");
    return;
  }
  if (state.playerId?.startsWith("tg_")) {
    row.classList.add("hidden");
    linkedRow.classList.remove("hidden");
  } else {
    row.classList.remove("hidden");
    linkedRow.classList.add("hidden");
  }
}

let linkPollTimer = null;

function openLinkTelegramModal() {
  document.getElementById("link-telegram-start").classList.remove("hidden");
  document.getElementById("link-telegram-pending").classList.add("hidden");
  document.getElementById("link-telegram-success").classList.add("hidden");
  const statusEl = document.getElementById("link-telegram-status");
  statusEl.innerHTML = '<span class="link-telegram-spinner"></span> Waiting for confirmation...';
  clearInterval(linkPollTimer);
  openModal("link-telegram-modal");
}

async function generateLinkCode() {
  const btn = document.getElementById("link-telegram-generate-btn");
  btn.disabled = true;
  btn.textContent = "Generating...";
  try {
    const res = await api("/api/link/create", {
      method: "POST",
      body: JSON.stringify({ player_id: state.playerId }),
    });
    document.getElementById("link-telegram-code").textContent = res.code;

    const openBtn = document.getElementById("link-telegram-open-btn");
    const hint = document.getElementById("link-telegram-manual-hint");
    if (res.deep_link) {
      openBtn.href = res.deep_link;
      openBtn.classList.remove("hidden");
      hint.textContent = `Or send /link ${res.code} to the bot manually.`;
    } else {
      openBtn.classList.add("hidden");
      hint.textContent = `Open our Telegram bot and send: /link ${res.code}`;
    }

    document.getElementById("link-telegram-start").classList.add("hidden");
    document.getElementById("link-telegram-pending").classList.remove("hidden");
    startLinkPolling(res.code);
  } catch (e) {
    toast(e.message || "Couldn't generate a code - please try again.", "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "Generate Code";
  }
}

function startLinkPolling(code) {
  clearInterval(linkPollTimer);
  linkPollTimer = setInterval(async () => {
    if (document.getElementById("link-telegram-modal").classList.contains("hidden")) {
      clearInterval(linkPollTimer);
      return;
    }
    let res;
    try {
      res = await api(`/api/link/status/${code}`);
    } catch (e) {
      return;
    }
    if (res.status === "linked") {
      clearInterval(linkPollTimer);
      await completeAccountLink(res);
    } else if (res.status === "expired") {
      clearInterval(linkPollTimer);
      document.getElementById("link-telegram-status").innerHTML =
        "⚠️ Code expired - close this and generate a new one.";
    }
  }, 3000);
}

async function completeAccountLink(res) {
  localStorage.setItem("ethio_bingo_linked_player_id", res.player_id);
  localStorage.setItem("ethio_bingo_web_session_token", res.session_token);
  state.playerId = res.player_id;
  state.webSessionToken = res.session_token;
  state.telegramId = res.player_id.replace(/^tg_/, "");

  document.getElementById("link-telegram-pending").classList.add("hidden");
  document.getElementById("link-telegram-success").classList.remove("hidden");
  updateLinkTelegramVisibility();

  await refreshWallet();
  populateProfileDrawer();
  toast("Telegram account linked!", "success");

  setTimeout(() => closeModal("link-telegram-modal"), 1800);
}

// ---------------------------------------------------------------------
// Wire up
// ---------------------------------------------------------------------
function wireEvents() {
  wireGameCards();
  wireDepositScreenshotInput();
  wireAutoGrowTextareas();

  document.getElementById("hub-tab-profile")?.addEventListener("click", () => {
    setHubTab("profile");
    openProfileDrawer();
  });
  document.getElementById("profile-close-btn")?.addEventListener("click", () => {
    closeProfileDrawer();
    setHubTab("games");
  });
  document.getElementById("profile-backdrop")?.addEventListener("click", () => {
    closeProfileDrawer();
    setHubTab("games");
  });

  document.getElementById("hub-tab-games")?.addEventListener("click", () => setHubTab("games"));
  document.getElementById("hub-tab-deposit")?.addEventListener("click", () => {
    setHubTab("deposit");
    openDepositModal();
  });
  document.getElementById("hub-tab-withdraw")?.addEventListener("click", () => {
    setHubTab("withdraw");
    openWithdrawModal();
  });
  document.getElementById("hub-tab-refer")?.addEventListener("click", () => {
    setHubTab("refer");
    openReferralModal();
  });
  document.getElementById("link-telegram-row")?.addEventListener("click", () => {
    closeProfileDrawer();
    openLinkTelegramModal();
  });
  document.getElementById("link-telegram-generate-btn")?.addEventListener("click", generateLinkCode);

  document.getElementById("support-btn")?.addEventListener("click", openSupport);
  document.getElementById("balance-btn")?.addEventListener("click", openHistoryModal);
  document.getElementById("header-profile-btn")?.addEventListener("click", () => {
    setHubTab("profile");
    openProfileDrawer();
  });
  document.getElementById("quick-deposit-btn")?.addEventListener("click", () => {
    setHubTab("deposit");
    openDepositModal();
  });
  document.getElementById("quick-withdraw-btn")?.addEventListener("click", () => {
    setHubTab("withdraw");
    openWithdrawModal();
  });
  document.getElementById("deposit-submit-btn")?.addEventListener("click", submitDeposit);
  document.getElementById("save-address-btn")?.addEventListener("click", saveWithdrawAddress);
  document.getElementById("withdraw-submit-btn")?.addEventListener("click", submitWithdrawal);
  document.querySelectorAll(".modal-close").forEach((btn) =>
    btn.addEventListener("click", () => closeModal(btn.dataset.close))
  );
  // Deposit/withdraw modals aren't their own screen - closing either one
  // (backdrop tap or the × button) drops the bottom nav back to Games.
  document.getElementById("deposit-modal")?.addEventListener("click", (e) => {
    if (e.target.id === "deposit-modal" || e.target.dataset.close === "deposit-modal") setHubTab("games");
  });
  document.getElementById("withdraw-modal")?.addEventListener("click", (e) => {
    if (e.target.id === "withdraw-modal" || e.target.dataset.close === "withdraw-modal") setHubTab("games");
  });
  document.getElementById("referral-modal")?.addEventListener("click", (e) => {
    if (e.target.id === "referral-modal" || e.target.dataset.close === "referral-modal") setHubTab("games");
  });
}

// Highlights the active bottom-nav tab. Deposit/Withdraw/Refer/Profile open
// their existing modal/drawer on top of this same screen rather than
// navigating anywhere, so this only ever toggles the visual state.
function setHubTab(tab) {
  document.querySelectorAll(".hub-tab-btn").forEach((btn) => btn.classList.remove("active"));
  document.getElementById(`hub-tab-${tab}`)?.classList.add("active");
}

// ---------------------------------------------------------------------
// Bootstrap
// ---------------------------------------------------------------------
async function main() {
  try {
    initIdentity();
    wireEvents();
    document.getElementById("top-bar").classList.remove("hidden");
    document.getElementById("hub-tabbar")?.classList.remove("hidden");
    document.getElementById("support-btn")?.classList.remove("hidden");
    await refreshWallet();
    try {
      const limits = await api(`/api/wallet/${state.playerId}/limits`);
      state.supportContact = limits.support_contact || "@safari_support_1";
    } catch (e) {
      state.supportContact = "@safari_support_1";
    }
    showView("game-select-view");
    setInterval(refreshWallet, 8000);
  } catch (e) {
    console.error(e);
    showLoadError(e);
  }
}

function showLoadError(e) {
  const view = document.getElementById("loading-view");
  view.innerHTML = "";
  const icon = document.createElement("p");
  icon.style.fontSize = "2.5rem";
  icon.textContent = "⚠️";
  const title = document.createElement("h3");
  title.style.marginBottom = "0.5rem";
  title.textContent = "Failed to load";
  const msg = document.createElement("p");
  msg.className = "muted small";
  msg.style.maxWidth = "320px";
  msg.style.textAlign = "center";
  msg.textContent = e?.message || "Something went wrong. Please reopen the app.";
  view.append(icon, title, msg);
}

main();
