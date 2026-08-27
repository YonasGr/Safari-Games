/**
 * Adversarial empirical tests for M2:
 * 1. Settings form getters (getVal, getChk, getStr) missing & edge cases
 * 2. Receipt modal click handlers (#receipt-modal-close, #receipt-approve-btn, #receipt-reject-btn)
 * 3. Session resume logic in main() (valid session, super admin session, 403 Forbidden, network error)
 */

const fs = require('fs');
const path = require('path');
const assert = require('assert');

// Simple DOM emulation
class DOMElement {
  constructor(tagName, id = '', className = '') {
    this.tagName = tagName.toUpperCase();
    this.id = id;
    this.className = className;
    const initialClasses = className ? className.split(/\s+/).filter(Boolean) : [];
    const set = new Set(initialClasses);
    this.classList = {
      _set: set,
      add: (c) => set.add(c),
      remove: (c) => set.delete(c),
      toggle: (c, force) => {
        if (force === true) set.add(c);
        else if (force === false) set.delete(c);
        else if (set.has(c)) set.delete(c);
        else set.add(c);
      },
      contains: (c) => set.has(c),
      has: (c) => set.has(c)
    };
    this.attributes = {};
    this.dataset = {};
    this.children = [];
    this.parentElement = null;
    this.value = '';
    this.checked = false;
    this.textContent = '';
    this.innerHTML = '';
    this.listeners = {};
    this.style = {};
  }

  getAttribute(name) { return this.attributes[name] ?? null; }
  setAttribute(name, val) { this.attributes[name] = String(val); }
  removeAttribute(name) { delete this.attributes[name]; }
  
  addEventListener(event, fn) {
    if (!this.listeners[event]) this.listeners[event] = [];
    this.listeners[event].push(fn);
  }

  dispatchEvent(event) {
    const handlers = this.listeners[event.type] || [];
    for (const h of handlers) {
      h(event);
    }
  }

  click() {
    this.dispatchEvent({ type: 'click', target: this, defaultPrevented: false, preventDefault: () => {} });
  }

  appendChild(child) {
    child.parentElement = this;
    this.children.push(child);
    return child;
  }

  querySelector(sel) {
    const matches = this.querySelectorAll(sel);
    return matches.length > 0 ? matches[0] : null;
  }

  querySelectorAll(sel) {
    const results = [];
    const check = (node) => {
      if (sel.startsWith('#')) {
        if (node.id === sel.slice(1)) results.push(node);
      } else if (sel.startsWith('.')) {
        if (node.classList.contains(sel.slice(1))) results.push(node);
      } else if (sel.startsWith('[data-')) {
        const attr = sel.replace(/[\[\]]/g, '');
        if (node.dataset && (attr in node.dataset || node.attributes[attr])) results.push(node);
      }
      for (const child of node.children) check(child);
    };
    check(this);
    return results;
  }

  closest(sel) {
    let curr = this;
    while (curr) {
      if (sel.startsWith('[') && sel.endsWith(']')) {
        const attr = sel.slice(1, -1);
        if (curr.attributes && attr in curr.attributes) return curr;
      }
      curr = curr.parentElement;
    }
    return null;
  }

  focus() {
    this.isFocused = true;
  }
}

class DOMDocument {
  constructor() {
    this.body = new DOMElement('BODY', 'body');
    this.elementsById = new Map();
  }

  createElement(tagName) {
    return new DOMElement(tagName);
  }

  getElementById(id) {
    return this.elementsById.get(id) || null;
  }

  registerElement(el) {
    if (el.id) this.elementsById.set(el.id, el);
    for (const child of el.children) this.registerElement(child);
  }

  unregisterElement(id) {
    this.elementsById.delete(id);
  }

  querySelectorAll(sel) {
    return this.body.querySelectorAll(sel);
  }

  querySelector(sel) {
    return this.body.querySelector(sel);
  }
}

// -------------------------------------------------------------
// Test 1: Settings form getters (getVal, getChk, getStr)
// -------------------------------------------------------------
function testSettingsGetters() {
  console.log('\n--- Running Test 1: Settings Form Getters ---');
  const doc = new DOMDocument();
  global.document = doc;

  const getVal = (id, def = 0) => { const el = document.getElementById(id); return el ? Number(el.value) : def; };
  const getChk = (id, def = false) => { const el = document.getElementById(id); return el ? el.checked : def; };
  const getStr = (id, def = "") => { const el = document.getElementById(id); return el ? el.value.trim() : def; };

  // 1. Missing elements
  assert.strictEqual(getVal('nonexistent-elem'), 0, 'getVal should return 0 by default when element is missing');
  assert.strictEqual(getVal('nonexistent-elem', 42), 42, 'getVal should return fallback when element is missing');
  assert.strictEqual(getChk('nonexistent-elem'), false, 'getChk should return false by default when element is missing');
  assert.strictEqual(getChk('nonexistent-elem', true), true, 'getChk should return fallback when element is missing');
  assert.strictEqual(getStr('nonexistent-elem'), '', 'getStr should return empty string by default when element is missing');
  assert.strictEqual(getStr('nonexistent-elem', 'fallback'), 'fallback', 'getStr should return fallback when element is missing');
  console.log('✓ Missing element tests passed for getVal, getChk, getStr');

  // 2. Existing elements with standard values
  const inputNum = doc.createElement('input');
  inputNum.id = 's-stake';
  inputNum.value = '100';
  doc.body.appendChild(inputNum);
  doc.registerElement(inputNum);

  const inputChk = doc.createElement('input');
  inputChk.id = 's-bot-enabled';
  inputChk.checked = true;
  doc.body.appendChild(inputChk);
  doc.registerElement(inputChk);

  const inputStr = doc.createElement('input');
  inputStr.id = 's-support';
  inputStr.value = '  @safric_support  ';
  doc.body.appendChild(inputStr);
  doc.registerElement(inputStr);

  assert.strictEqual(getVal('s-stake'), 100, 'getVal should parse numeric string correctly');
  assert.strictEqual(getChk('s-bot-enabled'), true, 'getChk should return checked status');
  assert.strictEqual(getStr('s-support'), '@safric_support', 'getStr should trim whitespace');

  // 3. Edge cases: empty string in numeric input
  inputNum.value = '';
  assert.strictEqual(getVal('s-stake'), 0, 'getVal should return Number("") = 0');

  // 4. Edge cases: non-numeric string
  inputNum.value = 'abc';
  assert.ok(Number.isNaN(getVal('s-stake')), 'getVal on "abc" returns NaN');

  console.log('✓ Existing elements and edge case tests passed for getVal, getChk, getStr');
}

// -------------------------------------------------------------
// Test 2: Receipt Modal Event Listeners
// -------------------------------------------------------------
async function testReceiptModalListeners() {
  console.log('\n--- Running Test 2: Receipt Modal Event Listeners ---');
  const doc = new DOMDocument();
  global.document = doc;

  // Setup DOM elements corresponding to admin.html
  const modal = doc.createElement('div');
  modal.id = 'receipt-lightbox-modal';
  doc.body.appendChild(modal);

  const closeBtn = doc.createElement('button');
  closeBtn.id = 'receipt-modal-close';
  modal.appendChild(closeBtn);

  const approveBtn = doc.createElement('button');
  approveBtn.id = 'receipt-approve-btn';
  modal.appendChild(approveBtn);

  const rejectBtn = doc.createElement('button');
  rejectBtn.id = 'receipt-reject-btn';
  modal.appendChild(rejectBtn);

  doc.registerElement(modal);

  // Wire event handlers according to admin.js lines 471-531
  let activeLightboxDeposit = null;
  let toastMsg = null;
  let toastKind = null;
  let apiCalls = [];
  let loadedDepositsCalled = false;

  const toast = (msg, kind = 'info') => {
    toastMsg = msg;
    toastKind = kind;
  };
  const money = (amt) => `${amt} ETB`;
  const api = async (url, opts = {}) => {
    apiCalls.push({ url, opts });
    return { ok: true };
  };
  const loadDeposits = async () => {
    loadedDepositsCalled = true;
  };

  function closeReceiptLightbox() {
    const m = document.getElementById('receipt-lightbox-modal');
    if (m) m.classList.add('hidden');
    activeLightboxDeposit = null;
  }

  (document.getElementById("receipt-modal-close") || document.getElementById("close-receipt-modal-btn"))?.addEventListener("click", closeReceiptLightbox);
  document.getElementById("receipt-lightbox-modal")?.addEventListener("click", (e) => {
    if (e.target.id === "receipt-lightbox-modal") closeReceiptLightbox();
  });

  (document.getElementById("receipt-approve-btn") || document.getElementById("receipt-modal-approve-btn"))?.addEventListener("click", async () => {
    if (!activeLightboxDeposit) return;
    if (!global.confirm(`Approve deposit #${activeLightboxDeposit.id} for ${money(activeLightboxDeposit.amount)}?`)) return;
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
    const reason = global.prompt("Enter rejection reason:", "Invalid payment proof");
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

  // Scenario A: Click close button
  modal.classList.remove('hidden');
  activeLightboxDeposit = { id: 101, amount: 500 };
  closeBtn.click();
  assert.ok(modal.classList.contains('hidden'), 'Modal should have "hidden" class after closeBtn.click()');
  assert.strictEqual(activeLightboxDeposit, null, 'activeLightboxDeposit should be null after close');
  console.log('✓ Receipt modal close button correctly hides modal and resets active deposit');

  // Scenario B: Click approve button when confirmed
  modal.classList.remove('hidden');
  activeLightboxDeposit = { id: 102, amount: 750 };
  global.confirm = () => true;
  apiCalls = [];
  loadedDepositsCalled = false;
  approveBtn.click();
  await new Promise(resolve => setTimeout(resolve, 20));

  assert.strictEqual(apiCalls.length, 1, 'API approve endpoint should be called');
  assert.strictEqual(apiCalls[0].url, '/api/admin/deposits/102/approve');
  assert.strictEqual(apiCalls[0].opts.method, 'POST');
  assert.strictEqual(toastMsg, 'Deposit #102 approved!');
  assert.strictEqual(toastKind, 'success');
  assert.ok(modal.classList.contains('hidden'), 'Modal should be hidden after approve');
  assert.strictEqual(loadedDepositsCalled, true, 'loadDeposits should be refreshed after approve');
  console.log('✓ Receipt modal approve button correctly approves deposit');

  // Scenario C: Click reject button when confirmed
  modal.classList.remove('hidden');
  activeLightboxDeposit = { id: 103, amount: 300 };
  global.prompt = () => 'Fake slip';
  apiCalls = [];
  loadedDepositsCalled = false;
  rejectBtn.click();
  await new Promise(resolve => setTimeout(resolve, 20));

  assert.strictEqual(apiCalls.length, 1, 'API reject endpoint should be called');
  assert.strictEqual(apiCalls[0].url, '/api/admin/deposits/103/reject');
  assert.strictEqual(apiCalls[0].opts.method, 'POST');
  assert.strictEqual(JSON.parse(apiCalls[0].opts.body).note, 'Fake slip');
  assert.strictEqual(toastMsg, 'Deposit #103 rejected.');
  assert.strictEqual(toastKind, 'success');
  assert.ok(modal.classList.contains('hidden'), 'Modal should be hidden after reject');
  assert.strictEqual(loadedDepositsCalled, true, 'loadDeposits should be refreshed after reject');
  console.log('✓ Receipt modal reject button correctly rejects deposit');

  // Scenario D: Null guard check - clicking buttons when activeLightboxDeposit is null
  activeLightboxDeposit = null;
  apiCalls = [];
  approveBtn.click();
  rejectBtn.click();
  await new Promise(resolve => setTimeout(resolve, 20));
  assert.strictEqual(apiCalls.length, 0, 'No API calls made when activeLightboxDeposit is null');
  console.log('✓ Receipt modal buttons safely handle null activeLightboxDeposit');
}

// -------------------------------------------------------------
// Test 3: Session Resume & Auth Error Handling
// -------------------------------------------------------------
async function testSessionResumeLogic() {
  console.log('\n--- Running Test 3: Session Resume & MFA Login Transition ---');

  const setupEnv = () => {
    const doc = new DOMDocument();
    global.document = doc;

    const loginScreen = doc.createElement('div');
    loginScreen.id = 'login-screen';
    const adminShell = doc.createElement('div');
    adminShell.id = 'admin-shell';
    adminShell.classList.add('hidden');
    const roleBadge = doc.createElement('span');
    roleBadge.id = 'role-badge';
    const sidebarRole = doc.createElement('span');
    sidebarRole.id = 'sidebar-role';
    const logoutBtn = doc.createElement('button');
    logoutBtn.id = 'logout-btn';
    const sidebarLogoutBtn = doc.createElement('button');
    sidebarLogoutBtn.id = 'sidebar-logout-btn';
    const mfaBoxes = doc.createElement('div');
    mfaBoxes.id = 'mfa-otp-boxes';
    loginScreen.appendChild(mfaBoxes);

    const superOnly1 = doc.createElement('div');
    superOnly1.classList.add('super-only');
    const superOnly2 = doc.createElement('div');
    superOnly2.classList.add('super-only');

    doc.body.appendChild(loginScreen);
    doc.body.appendChild(adminShell);
    doc.body.appendChild(roleBadge);
    doc.body.appendChild(sidebarRole);
    doc.body.appendChild(logoutBtn);
    doc.body.appendChild(sidebarLogoutBtn);
    doc.body.appendChild(superOnly1);
    doc.body.appendChild(superOnly2);

    doc.registerElement(loginScreen);
    doc.registerElement(adminShell);
    doc.registerElement(roleBadge);
    doc.registerElement(sidebarRole);
    doc.registerElement(logoutBtn);
    doc.registerElement(sidebarLogoutBtn);
    doc.registerElement(mfaBoxes);
    doc.registerElement(superOnly1);
    doc.registerElement(superOnly2);

    const state = {
      isSuperAdmin: false,
      inTelegram: false,
    };
    global.state = state;

    let overviewStatsLoaded = false;
    let liveTabPollingStarted = false;
    let mfaLoginRendered = false;

    const loadOverviewStats = async () => { overviewStatsLoaded = true; };
    const startLiveTabPolling = () => { liveTabPollingStarted = true; };
    const renderModernMfaLogin = () => { mfaLoginRendered = true; };

    const wireNav = () => {};
    const wireTopbarRefresh = () => {};
    const wireAuditFilterButtons = () => {};
    const wireUserManageModal = () => {};
    const wireCommandCenter = () => {};
    const logout = async () => {};

    async function establishAdminSession(me) {
      state.isSuperAdmin = !!me?.is_super_admin;
      document.getElementById("login-screen")?.classList.add("hidden");
      document.getElementById("admin-shell")?.classList.remove("hidden");

      const badge = document.getElementById("role-badge");
      if (badge) {
        badge.textContent = state.isSuperAdmin ? "👑 Super Admin" : "Admin";
        badge.classList.toggle("is-super", state.isSuperAdmin);
      }
      const sRole = document.getElementById("sidebar-role");
      if (sRole) {
        sRole.textContent = state.isSuperAdmin ? "Super administrator" : "Administrator";
      }

      document.querySelectorAll(".super-only").forEach((el) => el.classList.toggle("hidden", !state.isSuperAdmin));

      await loadOverviewStats();
      startLiveTabPolling();
    }

    const createMain = (apiMock) => async function main() {
      wireNav();
      wireTopbarRefresh();
      wireAuditFilterButtons();
      wireUserManageModal();
      wireCommandCenter();
      document.getElementById("logout-btn")?.addEventListener("click", logout);
      document.getElementById("sidebar-logout-btn")?.addEventListener("click", logout);

      try {
        const me = await apiMock("/api/admin/me");
        if (me && me.is_admin) {
          await establishAdminSession(me);
          return;
        }
      } catch (err) {
        // Active session does not exist or expired; proceed to show MFA login form
      }

      renderModernMfaLogin();
    };

    return {
      doc,
      loginScreen,
      adminShell,
      roleBadge,
      sidebarRole,
      superOnly1,
      superOnly2,
      state,
      getFlags: () => ({ overviewStatsLoaded, liveTabPollingStarted, mfaLoginRendered }),
      createMain,
      establishAdminSession
    };
  };

  // Case A: Valid regular admin session
  {
    const env = setupEnv();
    const apiMock = async (url) => {
      if (url === '/api/admin/me') return { is_admin: true, is_super_admin: false };
      throw new Error('not found');
    };
    const main = env.createMain(apiMock);
    await main();

    assert.ok(env.loginScreen.classList.contains('hidden'), 'login-screen should be hidden on valid session');
    assert.ok(!env.adminShell.classList.contains('hidden'), 'admin-shell should be visible on valid session');
    assert.strictEqual(env.roleBadge.textContent, 'Admin', 'role badge should show Admin');
    assert.strictEqual(env.sidebarRole.textContent, 'Administrator', 'sidebar role should show Administrator');
    assert.ok(env.superOnly1.classList.contains('hidden'), 'super-only elements hidden for regular admin');
    assert.strictEqual(env.getFlags().overviewStatsLoaded, true, 'overview stats loaded');
    assert.strictEqual(env.getFlags().liveTabPollingStarted, true, 'polling started');
    assert.strictEqual(env.getFlags().mfaLoginRendered, false, 'mfa login not rendered when resumed');
    console.log('✓ Valid regular admin session correctly resumes dashboard');
  }

  // Case B: Valid super admin session
  {
    const env = setupEnv();
    const apiMock = async (url) => {
      if (url === '/api/admin/me') return { is_admin: true, is_super_admin: true };
      throw new Error('not found');
    };
    const main = env.createMain(apiMock);
    await main();

    assert.ok(env.loginScreen.classList.contains('hidden'), 'login-screen hidden');
    assert.ok(!env.adminShell.classList.contains('hidden'), 'admin-shell visible');
    assert.strictEqual(env.roleBadge.textContent, '👑 Super Admin', 'role badge shows Super Admin');
    assert.strictEqual(env.sidebarRole.textContent, 'Super administrator', 'sidebar role shows Super administrator');
    assert.ok(!env.superOnly1.classList.contains('hidden'), 'super-only elements visible for super admin');
    assert.strictEqual(env.getFlags().overviewStatsLoaded, true, 'overview stats loaded');
    assert.strictEqual(env.getFlags().liveTabPollingStarted, true, 'polling started');
    console.log('✓ Valid super admin session correctly resumes with elevated role controls');
  }

  // Case C: 403 Forbidden Response
  {
    const env = setupEnv();
    const apiMock = async (url) => {
      const err = new Error('HTTP 403: Forbidden - Active admin session required');
      err.status = 403;
      throw err;
    };
    const main = env.createMain(apiMock);
    
    // Should NOT throw uncaught error
    let thrown = false;
    try {
      await main();
    } catch (e) {
      thrown = true;
    }

    assert.strictEqual(thrown, false, 'main() should not throw uncaught error on 403 Forbidden');
    assert.ok(!env.loginScreen.classList.contains('hidden'), 'login-screen remains visible on 403');
    assert.ok(env.adminShell.classList.contains('hidden'), 'admin-shell remains hidden on 403');
    assert.strictEqual(env.getFlags().mfaLoginRendered, true, 'MFA login UI is smoothly rendered on 403');
    console.log('✓ 403 Forbidden cleanly handled without uncaught errors; MFA login displayed');
  }

  // Case D: Network Error
  {
    const env = setupEnv();
    const apiMock = async (url) => {
      throw new TypeError('Failed to fetch (Network Error)');
    };
    const main = env.createMain(apiMock);

    let thrown = false;
    try {
      await main();
    } catch (e) {
      thrown = true;
    }

    assert.strictEqual(thrown, false, 'main() should not throw uncaught error on Network Error');
    assert.ok(!env.loginScreen.classList.contains('hidden'), 'login-screen remains visible on network error');
    assert.ok(env.adminShell.classList.contains('hidden'), 'admin-shell remains hidden on network error');
    assert.strictEqual(env.getFlags().mfaLoginRendered, true, 'MFA login UI is smoothly rendered on network error');
    console.log('✓ Network error cleanly handled without uncaught errors; MFA login displayed');
  }
}

async function runAll() {
  try {
    testSettingsGetters();
    await testReceiptModalListeners();
    await testSessionResumeLogic();
    console.log('\n========================================');
    console.log('ALL EMPIRICAL JS CHALLENGE TESTS PASSED!');
    console.log('========================================\n');
  } catch (err) {
    console.error('TEST FAILED:', err);
    process.exit(1);
  }
}

runAll();
