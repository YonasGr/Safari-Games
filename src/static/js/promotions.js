/* Promotions tab: winner queue and deposit bonus. Uses the helpers in admin.js. */
(() => {
  const BASE = "/api/admin/promotions";
  const el = (id) => document.getElementById(id);
  const WINNER_INPUTS = {
    "winner-interval": "winner_interval_minutes",
    "winner-paused": "winner_paused",
    "winner-template": "winner_template",
  };
  const BONUS_INPUTS = {
    "bonus-enabled": "bonus_enabled", "bonus-once": "bonus_once_per_player",
    "bonus-min": "bonus_min_deposit", "bonus-type": "bonus_type",
    "bonus-value": "bonus_value", "bonus-cap": "bonus_cap",
    "bonus-wallet": "bonus_wallet", "bonus-message": "bonus_custom_message",
    "bonus-template": "bonus_template",
  };
  const REF_INPUTS = {
    "ref-enabled": "ref_enabled", "ref-amount": "ref_amount", "ref-deposit": "ref_min_deposit",
    "ref-cap": "ref_cap", "ref-budget": "ref_budget", "ref-wallet": "ref_wallet",
    "ref-message": "ref_custom_message", "ref-template": "ref_template",
  };
  // Fields the admin has typed in; a background refresh must not overwrite them.
  const dirty = new Set();

  function fill(map, settings) {
    for (const [id, key] of Object.entries(map)) {
      const input = el(id);
      if (dirty.has(id)) continue;
      if (input.type === "checkbox") input.checked = !!settings[key];
      else input.value = settings[key] ?? "";
    }
  }

  function read(map) {
    return Object.fromEntries(Object.entries(map).map(([id, key]) => {
      const input = el(id);
      return [key, input.type === "checkbox" ? input.checked : input.value];
    }));
  }

  const STATUS = { sending: "Sending now", queued: "Waiting", posted: "Posted", failed: "Failed", cancelled: "Removed" };

  function renderQueue(data) {
    const s = data.settings;
    const step = s.winner_interval_minutes * 60000;
    let next = Math.max(Date.now(), s.last_winner_post_at ? Date.parse(s.last_winner_post_at) + step : 0);
    el("winner-status").textContent = `${data.queued_count} waiting. ` +
      (s.winner_paused ? "Posting is paused." : `One every ${s.winner_interval_minutes} min.`);
    el("winner-queue").innerHTML = data.queue.map((row) => {
      let detail = STATUS[row.status] || row.status;
      if (row.status === "queued" && !s.winner_paused) {
        detail = `Around ${new Date(next).toLocaleString([], { weekday: "short", hour: "2-digit", minute: "2-digit" })}`;
        next += step;
      }
      if (row.status === "posted") detail = `Posted, ${row.delivered} delivered, ${row.failed} unreachable`;
      if (row.error) detail = row.error;
      const remove = row.status === "queued"
        ? `<button type="button" class="secondary-btn" data-remove="${Number(row.seq)}">Remove</button>` : "";
      return `<div class="promo-row"><div><strong>${escapeHtml(row.winner_name)}</strong>, ${escapeHtml(money(row.amount))}
        <small>${escapeHtml(row.phone_masked)}. ${escapeHtml(detail)}</small></div>${remove}</div>`;
    }).join("") || emptyState("🏆", "No winners queued. Paste a list above.");
  }

  function renderBonus(data) {
    const s = data.settings;
    let status = "Off.";
    if (s.bonus_enabled && !s.live_campaign_id) status = "On, but not started. It starts when you post it.";
    if (s.bonus_enabled && s.live_campaign_id) {
      const offer = s.live_type === "percent" ? `${s.live_value}%` : money(s.live_value);
      const changed = [["live_min_deposit", "bonus_min_deposit"], ["live_type", "bonus_type"], ["live_value", "bonus_value"],
        ["live_cap", "bonus_cap"], ["live_wallet", "bonus_wallet"], ["live_once_per_player", "bonus_once_per_player"]]
        .some(([a, b]) => s[a] !== s[b]);
      status = `Live: ${offer} on deposits from ${money(s.live_min_deposit)}. ` +
        `${data.bonus_totals.count} paid, ${money(data.bonus_totals.total)} in total.` +
        (changed ? " Your saved changes apply after you post again." : "");
    }
    el("bonus-status").textContent = status;
    el("bonus-preview").textContent = data.bonus_preview;
    el("bonus-actions").classList.toggle("hidden", !state.isSuperAdmin);
    el("bonus-form").querySelectorAll("input, select, textarea").forEach((i) => { i.disabled = !state.isSuperAdmin; });
  }

  let imageVersion = Date.now();

  function renderReferral(data) {
    const s = data.settings;
    let status = "Off.";
    if (s.ref_enabled && !s.ref_campaign_id) status = "On, but not started. It starts when you post it.";
    if (s.ref_enabled && s.ref_campaign_id) {
      const changed = [["ref_live_amount", "ref_amount"], ["ref_live_min_deposit", "ref_min_deposit"],
        ["ref_live_cap", "ref_cap"], ["ref_live_wallet", "ref_wallet"]].some(([a, b]) => s[a] !== s[b]);
      status = `Live: ${money(s.ref_live_amount)} per friend. ${data.referral_totals.count} paid, ` +
        `${money(data.referral_totals.total)} in total.` + (changed ? " Saved changes apply after you post again." : "");
    }
    el("ref-status").textContent = status;
    el("ref-preview").textContent = data.referral_preview;
    el("ref-image").src = `${BASE}/referral/image?v=${imageVersion}`;
    el("ref-image-reset").classList.toggle("hidden", !data.referral_custom_image);
    el("ref-actions").classList.toggle("hidden", !state.isSuperAdmin);
    el("ref-form").querySelectorAll("input, select, textarea, #ref-image-reset").forEach((i) => { i.disabled = !state.isSuperAdmin; });
  }

  window.loadPromotions = async function loadPromotions() {
    const data = await api(BASE);
    fill(WINNER_INPUTS, data.settings);
    fill(BONUS_INPUTS, data.settings);
    renderQueue(data);
    renderBonus(data);
    fill(REF_INPUTS, data.settings);
    renderReferral(data);
  };

  async function act(button, work, done) {
    if (button) button.disabled = true;
    try {
      const result = await work();
      if (done) toast(typeof done === "function" ? done(result) : done, "success");
      await window.loadPromotions();
      return true;
    } catch (err) {
      toast(err.message, "error");
      return false;
    } finally {
      if (button) button.disabled = false;
    }
  }

  const send = (path, method, body) => api(BASE + path, { method, body: body && JSON.stringify(body) });
  const clean = (map) => Object.keys(map).forEach((id) => dirty.delete(id));
  const saveBonus = async () => { await send("/bonus", "PUT", read(BONUS_INPUTS)); clean(BONUS_INPUTS); };

  el("tab-promotions").addEventListener("input", (e) => {
    if (e.target.id in WINNER_INPUTS || e.target.id in BONUS_INPUTS || e.target.id in REF_INPUTS) dirty.add(e.target.id);
  });

  el("winner-list-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    el("winner-errors").textContent = "";
    await act(e.submitter, async () => {
      try {
        const result = await send("/winners", "POST", { text: el("winner-list").value });
        el("winner-list").value = "";
        return result;
      } catch (err) {
        el("winner-errors").textContent = err.message;
        throw new Error("Nothing was queued. Fix the lines shown.");
      }
    }, (r) => `${r.added} queued` + (r.skipped ? `, ${r.skipped} duplicates skipped` : ""));
  });

  el("winner-settings-form").addEventListener("submit", (e) => {
    e.preventDefault();
    act(e.submitter, async () => {
      await send("/winners/settings", "PUT", read(WINNER_INPUTS));
      clean(WINNER_INPUTS);
    }, "Schedule saved");
  });

  el("winner-queue").addEventListener("click", (e) => {
    const button = e.target.closest("[data-remove]");
    if (button) act(button, () => send(`/winners/${button.dataset.remove}`, "DELETE"), "Removed from queue");
  });

  // Telegram's WebView may not show confirm(), so destructive buttons ask for a second tap.
  function twoTap(button, label, run) {
    const original = button.textContent;
    let timer;
    button.addEventListener("click", () => {
      if (button.dataset.armed) {
        clearTimeout(timer);
        delete button.dataset.armed;
        button.textContent = original;
        run(button);
        return;
      }
      button.dataset.armed = "1";
      button.textContent = label;
      timer = setTimeout(() => { delete button.dataset.armed; button.textContent = original; }, 4000);
    });
  }

  twoTap(el("winner-clear"), "Tap again to remove all",
    (b) => act(b, () => send("/winners", "DELETE"), "Queue cleared"));
  twoTap(el("bonus-post"), "Tap again to send to everyone",
    (b) => act(b, async () => { await saveBonus(); await send("/bonus/post", "POST"); }, "Bonus is live and being sent"));

  el("bonus-form").addEventListener("submit", (e) => {
    e.preventDefault();
    act(e.submitter, saveBonus, "Bonus saved");
  });

  const saveReferral = async () => { await send("/referral", "PUT", read(REF_INPUTS)); clean(REF_INPUTS); };
  el("ref-form").addEventListener("submit", (e) => {
    e.preventDefault();
    act(e.submitter, saveReferral, "Promotion saved");
  });
  twoTap(el("ref-post"), "Tap again to send to everyone",
    (b) => act(b, async () => { await saveReferral(); await send("/referral/post", "POST"); }, "Referral promotion is live and being sent"));
  el("ref-image-input").addEventListener("change", (e) => {
    const file = e.target.files[0];
    if (!file) return;
    if (file.size > 5 * 1024 * 1024) return toast("The image must be 5 MB or smaller", "error");
    const reader = new FileReader();
    reader.onload = () => act(null, async () => {
      await send("/referral/image", "POST", { data: reader.result });
      imageVersion = Date.now();
      e.target.value = "";
    }, "Picture saved");
    reader.readAsDataURL(file);
  });
  el("ref-image-reset").addEventListener("click", (e) =>
    act(e.target, async () => { await send("/referral/image", "DELETE"); imageVersion = Date.now(); }, "Default picture restored"));

  // Keep the queue current while the tab is open.
  setInterval(() => {
    if (!document.hidden && el("tab-promotions").classList.contains("active")) {
      window.loadPromotions().catch(() => {});
    }
  }, 15000);
})();
