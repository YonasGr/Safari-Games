"""
Adversarial stress-testing and empirical validation for Milestone M2:
1. Economy loaders under null, empty, and malformed API payloads.
2. SVG chart renderer under empty, missing-field, and boundary timeSeries arrays.
3. Paytable editors, readers, and hypergeometric RTP calculations under invalid/extreme inputs.
4. Cache-busting and session resume configuration.
"""
import json
import math
import subprocess
from pathlib import Path
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
ADMIN_JS_PATH = REPO_ROOT / "src" / "static" / "js" / "admin.js"
ADMIN_HTML_PATH = REPO_ROOT / "src" / "templates" / "admin.html"
MAIN_PY_PATH = REPO_ROOT / "src" / "api" / "main.py"


def run_node_eval(script: str) -> dict:
    """Execute a Node.js snippet in a controlled VM sandbox and return parsed JSON result."""
    wrapped_script = f"""
const fs = require('fs');
const vm = require('vm');

const adminCode = fs.readFileSync('{ADMIN_JS_PATH}', 'utf-8');

// Build lightweight DOM mock
const elements = {{}};
function createElementMock(tag) {{
    const el = {{
        tagName: tag.toUpperCase(),
        innerHTML: '',
        textContent: '',
        className: '',
        classList: {{
            _classes: new Set(),
            add(c) {{ this._classes.add(c); }},
            remove(c) {{ this._classes.delete(c); }},
            contains(c) {{ return this._classes.has(c); }},
            toggle(c, force) {{
                if (force === undefined) {{
                    if (this._classes.has(c)) this._classes.delete(c);
                    else this._classes.add(c);
                }} else if (force) {{
                    this._classes.add(c);
                }} else {{
                    this._classes.delete(c);
                }}
            }}
        }},
        attributes: {{}},
        dataset: {{}},
        children: [],
        style: {{}},
        value: '',
        checked: false,
        type: '',
        title: '',
        setAttribute(k, v) {{ this.attributes[k] = String(v); }},
        getAttribute(k) {{ return this.attributes[k] || null; }},
        appendChild(child) {{ this.children.push(child); return child; }},
        querySelector(sel) {{
            if (sel.startsWith('.')) {{
                const cls = sel.slice(1);
                for (const child of this.children) {{
                    if (child.className && child.className.includes(cls)) return child;
                }}
            }}
            return null;
        }},
        querySelectorAll(sel) {{
            const results = [];
            if (sel.startsWith('.')) {{
                const cls = sel.slice(1);
                for (const child of this.children) {{
                    if (child.className && child.className.includes(cls)) results.push(child);
                }}
            }}
            return results;
        }},
        addEventListener(event, handler) {{
            this._handlers = this._handlers || {{}};
            this._handlers[event] = this._handlers[event] || [];
            this._handlers[event].push(handler);
        }},
        closest(sel) {{ return null; }}
    }};
    return el;
}}

function getOrCreateElement(id) {{
    if (!elements[id]) {{
        elements[id] = createElementMock('div');
        elements[id].id = id;
    }}
    return elements[id];
}}

const mockDocument = {{
    getElementById(id) {{
        return elements[id] || null;
    }},
    querySelector(sel) {{
        if (sel.startsWith('#')) return elements[sel.slice(1)] || null;
        if (sel.startsWith('.')) {{
            const cls = sel.slice(1);
            for (const id in elements) {{
                if (elements[id].className && elements[id].className.includes(cls)) return elements[id];
            }}
        }}
        return null;
    }},
    querySelectorAll(sel) {{
        const res = [];
        if (sel.startsWith('#')) {{
            const parts = sel.split(' ');
            const id = parts[0].slice(1);
            const parent = elements[id];
            if (!parent) return [];
            const subSel = parts.slice(1).join(' ');
            if (subSel.startsWith('.')) {{
                const cls = subSel.slice(1);
                return parent._simulatedRows || [];
            }}
            return [];
        }}
        if (sel.startsWith('.')) {{
            const cls = sel.slice(1);
            for (const id in elements) {{
                if (elements[id].className && elements[id].className.includes(cls)) res.push(elements[id]);
            }}
        }}
        return res;
    }},
    createElement(tag) {{
        return createElementMock(tag);
    }},
    addEventListener(event, handler) {{}},
    hidden: false
}};

const mockWindow = {{
    Telegram: {{ WebApp: {{ ready() {{}}, expand() {{}}, initData: 'mock_data' }} }},
    scrollTo() {{}},
    state: {{}},
    document: mockDocument,
    location: {{ reload() {{}} }},
    navigator: {{ clipboard: {{ writeText() {{ return Promise.resolve(); }} }} }}
}};

let mockApiResponses = {{}};
function setMockApiResponse(path, resp) {{
    mockApiResponses[path] = resp;
}}

const sandbox = {{
    window: mockWindow,
    document: mockDocument,
    navigator: mockWindow.navigator,
    location: mockWindow.location,
    elements: elements,
    getOrCreateElement: getOrCreateElement,
    setMockApiResponse: setMockApiResponse,
    console: console,
    setTimeout: setTimeout,
    clearTimeout: clearTimeout,
    setInterval: setInterval,
    clearInterval: clearInterval,
    Promise: Promise,
    Math: Math,
    Number: Number,
    String: String,
    Array: Array,
    Object: Object,
    JSON: JSON,
    Date: Date,
    Set: Set,
    encodeURIComponent: encodeURIComponent,
    fetch: async (url, opts) => {{
        if (mockApiResponses[url] !== undefined) {{
            const r = mockApiResponses[url];
            return {{
                ok: true,
                status: 200,
                json: async () => (typeof r === 'function' ? r() : r)
            }};
        }}
        return {{
            ok: true,
            status: 200,
            json: async () => ({{}})
        }};
    }}
}};

vm.createContext(sandbox);

// Prepopulate standard elements before loading adminCode
[
    'admin-toast', 'economy-wallets', 'economy-chart', 'economy-summary',
    'economy-aviator-stats', 'economy-slots-stats', 'economy-keno-stats',
    'economy-top-depositors', 'economy-top-winners', 'economy-user-history',
    'economy-user-search', 'economy-user-load-btn', 'slots-paytable-editor-rows',
    'ss-estimated-rtp', 'keno-settings-paytable-tabs', 'keno-paytable-editor-rows',
    'keno-estimated-rtp-help'
].forEach(id => getOrCreateElement(id));

// Load admin.js in sandbox
vm.runInContext(adminCode, sandbox);

// Now execute user-supplied test runner
const userRunner = async () => {{
    {script}
}};

userRunner().then(res => {{
    console.log('__JSON_START__' + JSON.stringify(res) + '__JSON_END__');
}}).catch(err => {{
    console.log('__JSON_START__' + JSON.stringify({{ error: err.message, stack: err.stack }}) + '__JSON_END__');
}});
"""
    result = subprocess.run(
        ["node", "-e", wrapped_script],
        capture_output=True,
        text=True,
        check=False
    )
    if result.returncode != 0:
        raise RuntimeError(f"Node execution failed (code {result.returncode}):\n{result.stderr}\nStdout:\n{result.stdout}")
    
    stdout = result.stdout
    if "__JSON_START__" not in stdout or "__JSON_END__" not in stdout:
        raise RuntimeError(f"No JSON output from Node script:\n{stdout}\nStderr:\n{result.stderr}")
    
    json_str = stdout.split("__JSON_START__")[1].split("__JSON_END__")[0]
    return json.loads(json_str)


class TestEconomyLoadersAdversarial:
    """Stress-test economy loaders with empty, null, and malformed API payloads."""

    def test_load_economy_empty_and_defensive_payloads(self):
        """Verify loadEconomy handles empty objects, null summaries, and malformed inner metrics."""
        script = """
        const results = [];
        const testPayloads = [
            {},
            { summary: null, time_series: null, top_depositors: null, top_winners: null },
            { summary: {}, time_series: [] },
            {
                summary: {
                    total_real_balance: null,
                    total_bonus_balance: undefined,
                    total_won_balance: 0,
                    net_house_margin: -1500,
                    active_wallets: null,
                    deposit_count: null
                },
                time_series: null,
                top_depositors: [{ player_id: null, display_name: null, total_deposited: null }],
                top_winners: null
            },
            {
                summary: {
                    total_real_balance: "5000",
                    net_house_margin: "invalid",
                    active_wallets: 100
                }
            }
        ];

        for (const payload of testPayloads) {
            setMockApiResponse('/api/admin/economy', payload);
            setMockApiResponse('/api/admin/slots/stats', { lifetime: null, today: null });
            setMockApiResponse('/api/admin/keno/stats', { lifetime: null, today: null });
            setMockApiResponse('/api/admin/aviator/stats', { lifetime: null, today: null });

            try {
                await sandbox.loadEconomy();
                const walletsHtml = elements['economy-wallets'].innerHTML;
                const summaryHtml = elements['economy-summary'].innerHTML;
                results.push({ success: true, walletsRendered: !!walletsHtml, summaryRendered: !!summaryHtml });
            } catch (err) {
                results.push({ success: false, error: err.message });
            }
        }
        return { tests: results };
        """
        res = run_node_eval(script)
        assert "error" not in res, f"Runner failed: {res.get('error')}"
        tests = res.get("tests", [])
        assert len(tests) == 5
        for idx, t in enumerate(tests):
            assert t["success"] is True, f"Payload #{idx} threw error: {t.get('error')}"
            assert t["walletsRendered"] is True
            assert t["summaryRendered"] is True

    def test_load_economy_null_top_level_payload_reproduction(self):
        """Document empirical behavior when top-level economy payload is null or undefined."""
        script = """
        const results = [];
        const testPayloads = [null, undefined];

        for (const payload of testPayloads) {
            setMockApiResponse('/api/admin/economy', payload);
            setMockApiResponse('/api/admin/slots/stats', { lifetime: null, today: null });
            setMockApiResponse('/api/admin/keno/stats', { lifetime: null, today: null });
            setMockApiResponse('/api/admin/aviator/stats', { lifetime: null, today: null });

            elements['admin-toast'].textContent = '';
            try {
                await sandbox.loadEconomy();
                const toastMsg = elements['admin-toast'].textContent;
                results.push({ success: true, toastMsg: toastMsg });
            } catch (err) {
                results.push({ success: false, uncaughtError: err.message });
            }
        }
        return { tests: results };
        """
        res = run_node_eval(script)
        assert "error" not in res
        tests = res.get("tests", [])
        # Both null and undefined execute safely without uncaught exceptions
        for t in tests:
            assert t["success"] is True

    def test_load_aviator_economy_malformed_payloads(self):
        script = """
        const results = [];
        const payloads = [
            null,
            {},
            { lifetime: null, today: undefined },
            { lifetime: { total_wagered: null, total_paid_out: null, bet_count: 0 }, today: null },
            { lifetime: { total_wagered: 1000, total_paid_out: 800, bet_count: 10, win_count: 4 }, today: { bet_count: 2, total_wagered: 200 } },
            { house_edge_percent: null, enabled: false, admin_only_mode: true }
        ];

        for (const p of payloads) {
            setMockApiResponse('/api/admin/aviator/stats', p);
            try {
                await sandbox.loadAviatorEconomy();
                const html = elements['economy-aviator-stats'].innerHTML;
                results.push({ success: true, rendered: !!html, htmlSnippet: html.slice(0, 80) });
            } catch (e) {
                results.push({ success: false, error: e.message });
            }
        }
        return { tests: results };
        """
        res = run_node_eval(script)
        assert "error" not in res
        for idx, t in enumerate(res["tests"]):
            assert t["success"] is True, f"Aviator payload #{idx} failed: {t.get('error')}"
            assert t["rendered"] is True

    def test_load_slots_economy_malformed_payloads(self):
        script = """
        const results = [];
        const payloads = [
            null,
            {},
            { lifetime: null, today: null, estimated_rtp: null, total_bonus_liability: null },
            { lifetime: { total_wagered: 500, total_paid_out: 400, spin_count: 20, win_count: 5 }, today: { spin_count: 5 } },
            { enabled: false, admin_only_mode: false, estimated_rtp: 94.5 }
        ];

        for (const p of payloads) {
            setMockApiResponse('/api/admin/slots/stats', p);
            try {
                await sandbox.loadSlotsEconomy();
                const html = elements['economy-slots-stats'].innerHTML;
                results.push({ success: true, rendered: !!html });
            } catch (e) {
                results.push({ success: false, error: e.message });
            }
        }
        return { tests: results };
        """
        res = run_node_eval(script)
        assert "error" not in res
        for idx, t in enumerate(res["tests"]):
            assert t["success"] is True, f"Slots payload #{idx} failed: {t.get('error')}"
            assert t["rendered"] is True

    def test_load_keno_economy_malformed_payloads(self):
        script = """
        const results = [];
        const payloads = [
            null,
            {},
            { lifetime: null, today: null, estimated_rtp: null },
            { lifetime: { total_wagered: 1000, total_paid_out: 900, ticket_count: 50, win_count: 15 }, estimated_rtp: { "1": 92.0, "2": 95.0 } },
            { estimated_rtp: { "1": "invalid", "2": null } },
            { enabled: false, admin_only_mode: true }
        ];

        for (const p of payloads) {
            setMockApiResponse('/api/admin/keno/stats', p);
            try {
                await sandbox.loadKenoEconomy();
                const html = elements['economy-keno-stats'].innerHTML;
                results.push({ success: true, rendered: !!html });
            } catch (e) {
                results.push({ success: false, error: e.message });
            }
        }
        return { tests: results };
        """
        res = run_node_eval(script)
        assert "error" not in res
        for idx, t in enumerate(res["tests"]):
            assert t["success"] is True, f"Keno payload #{idx} failed: {t.get('error')}"
            assert t["rendered"] is True

    def test_render_leader_list_empty_and_null_rows(self):
        script = """
        const results = [];
        const testCases = [
            { kind: "depositors", rows: null },
            { kind: "depositors", rows: [] },
            { kind: "winners", rows: null },
            { kind: "winners", rows: [] },
            {
                kind: "depositors",
                rows: [
                    { player_id: "p1", display_name: "Alice", total_deposited: 5000, deposit_count: 3, telegram_id: 12345 },
                    { player_id: null, display_name: null, total_deposited: null, deposit_count: null, telegram_id: null }
                ]
            },
            {
                kind: "winners",
                rows: [
                    { player_id: "p2", display_name: "Bob", total_won: 8000, win_count: 5, telegram_id: 67890 }
                ]
            }
        ];

        for (const tc of testCases) {
            try {
                sandbox.renderLeaderList(tc.kind, tc.rows);
                const html = elements[`economy-top-${tc.kind}`].innerHTML;
                results.push({ success: true, htmlLength: html.length });
            } catch (e) {
                results.push({ success: false, error: e.message });
            }
        }
        return { tests: results };
        """
        res = run_node_eval(script)
        assert "error" not in res
        for idx, t in enumerate(res["tests"]):
            assert t["success"] is True, f"LeaderList test #{idx} failed: {t.get('error')}"


class TestSvgChartRendererAdversarial:
    """Stress-test SVG chart renderer with missing day fields, empty arrays, and edge cases."""

    def test_chart_empty_and_null_timeseries(self):
        script = """
        const results = [];
        const inputs = [null, undefined, [], false];
        for (const inp of inputs) {
            try {
                sandbox.renderEconomyMoneyFlowChart(inp);
                const html = elements['economy-chart'].innerHTML;
                results.push({ success: true, containsNoDataMsg: html.includes("No transaction data") });
            } catch (e) {
                results.push({ success: false, error: e.message });
            }
        }
        return { tests: results };
        """
        res = run_node_eval(script)
        assert "error" not in res
        for idx, t in enumerate(res["tests"]):
            assert t["success"] is True
            assert t["containsNoDataMsg"] is True

    def test_chart_missing_day_and_malformed_points(self):
        script = """
        const results = [];
        const timeSeriesTests = [
            // Missing day field
            [
                { deposited: 500, stakes: 1000, payouts: 400 },
                { deposited: 300, stakes: 800, payouts: 200 }
            ],
            // Null day, non-string day
            [
                { day: null, deposited: 100, stakes: 200, payouts: 50 },
                { day: 12345, deposited: 0, stakes: 0, payouts: 0 },
                { day: "2026-08-27", deposited: 1000, stakes: 2000, payouts: 500 }
            ],
            // All zeroes
            [
                { day: "2026-08-01", deposited: 0, stakes: 0, payouts: 0 }
            ],
            // Massive values
            [
                { day: "2026-08-01", deposited: 1000000000, stakes: 2000000000, payouts: 1500000000 }
            ],
            // 30 days full history
            Array.from({ length: 30 }, (_, i) => ({
                day: `2026-08-${String(i + 1).padStart(2, '0')}`,
                deposited: (i + 1) * 100,
                stakes: (i + 1) * 200,
                payouts: (i + 1) * 80
            }))
        ];

        for (const ts of timeSeriesTests) {
            try {
                sandbox.renderEconomyMoneyFlowChart(ts);
                const html = elements['economy-chart'].innerHTML;
                const hasSvg = html.includes("<svg") && html.includes("</svg>");
                const hasNaN = html.includes("NaN");
                results.push({ success: true, hasSvg, hasNaN, htmlLen: html.length });
            } catch (e) {
                results.push({ success: false, error: e.message });
            }
        }
        return { tests: results };
        """
        res = run_node_eval(script)
        assert "error" not in res
        for idx, t in enumerate(res["tests"]):
            assert t["success"] is True, f"Chart test #{idx} failed: {t.get('error')}"
            assert t["hasSvg"] is True
            assert t["hasNaN"] is False, f"SVG output contains NaN in test #{idx}"


class TestPaytableAndRtpCalculationsAdversarial:
    """Stress-test paytables, hypergeometric probability calculations, and RTP functions."""

    def test_keno_log_comb_mathematical_properties(self):
        script = """
        const results = [];
        const logComb = sandbox.kenoLogComb;
        
        results.push({ name: "C(0,0)", val: Math.exp(logComb(0, 0)), expected: 1 });
        results.push({ name: "C(5,0)", val: Math.exp(logComb(5, 0)), expected: 1 });
        results.push({ name: "C(5,5)", val: Math.exp(logComb(5, 5)), expected: 1 });
        results.push({ name: "C(5,2)", val: Math.round(Math.exp(logComb(5, 2))), expected: 10 });
        results.push({ name: "C(10,3)", val: Math.round(Math.exp(logComb(10, 3))), expected: 120 });
        results.push({ name: "C(5,-1)", val: logComb(5, -1), expected: -Infinity });
        results.push({ name: "C(5,6)", val: logComb(5, 6), expected: -Infinity });
        results.push({ name: "C(80,20)", isFinite: Number.isFinite(logComb(80, 20)) });

        return { tests: results };
        """
        res = run_node_eval(script)
        assert "error" not in res
        for t in res["tests"]:
            if "expected" in t:
                assert t["val"] == t["expected"], f"Failed for {t['name']}: got {t['val']}, expected {t['expected']}"
            if "isFinite" in t:
                assert t["isFinite"] is True

    def test_keno_hyper_pmf_probability_distribution_integrity(self):
        """Verify that sum(P(hits)) == 1.0 for all pick counts 1 through 10."""
        script = """
        const hyperPmf = sandbox.kenoHyperPmf;
        const total = 80;
        const drawn = 20;
        const sums = [];

        for (let picks = 1; picks <= 10; picks++) {
            let sumP = 0;
            for (let hits = 0; hits <= picks; hits++) {
                const p = hyperPmf(total, drawn, picks, hits);
                if (p < 0 || p > 1) {
                    return { error: `Invalid probability for picks=${picks}, hits=${hits}: ${p}` };
                }
                sumP += p;
            }
            sums.push({ picks, sumP, diff: Math.abs(sumP - 1.0) });
        }

        // Invalid boundaries
        const invalid1 = hyperPmf(80, 20, 5, -1);
        const invalid2 = hyperPmf(80, 20, 5, 6);
        const invalid3 = hyperPmf(80, 20, 5, 25);

        return { sums, invalids: [invalid1, invalid2, invalid3] };
        """
        res = run_node_eval(script)
        assert "error" not in res, f"PMF failed: {res.get('error')}"
        for s in res["sums"]:
            assert s["diff"] < 1e-9, f"Picks {s['picks']} probabilities do not sum to 1.0 (diff={s['diff']})"
        for inv in res["invalids"]:
            assert inv == 0, f"Invalid boundary should be 0, got {inv}"

    def test_keno_exact_rtp_calculations(self):
        script = """
        const exactRtp = sandbox.kenoExactRtp;
        const results = [];

        // 1 pick: 1 hit pays 3.0x -> P(1)=0.25 -> RTP = 0.25 * 3.0 = 75.00%
        const rtp1 = exactRtp({ "1": { "1": 3.0 } }, 1);
        results.push({ name: "1 pick 3x", rtp: rtp1, expected: "75.00" });

        // Null / empty payouts
        const rtpNull = exactRtp(null, 5);
        results.push({ name: "null payouts", rtp: rtpNull, expected: "0.00" });

        const rtpEmpty = exactRtp({}, 5);
        results.push({ name: "empty payouts", rtp: rtpEmpty, expected: "0.00" });

        // 2 picks: 1 hit pays 1x (P=0.3801), 2 hits pays 9x (P=0.0601) -> RTP = 0.3801 + 0.5411 = 92.13%
        const rtp2 = exactRtp({ "2": { "1": 1.0, "2": 9.0 } }, 2);
        results.push({ name: "2 picks standard", rtp: rtp2 });

        return { tests: results };
        """
        res = run_node_eval(script)
        assert "error" not in res
        for t in res["tests"]:
            if "expected" in t:
                assert t["rtp"] == t["expected"], f"Failed for {t['name']}: got {t['rtp']}, expected {t['expected']}"

    def test_keno_average_rtp_edge_cases(self):
        script = """
        const avgRtp = sandbox.kenoAverageRtp;
        const results = [];

        results.push({ name: "null", val: avgRtp(null), expected: "—" });
        results.push({ name: "undefined", val: avgRtp(undefined), expected: "—" });
        results.push({ name: "empty", val: avgRtp({}), expected: "—" });
        results.push({ name: "non_numbers", val: avgRtp({ "1": "str", "2": null }), expected: "—" });
        results.push({ name: "valid", val: avgRtp({ "1": 92.0, "2": 94.0 }), expected: "93.0" });

        return { tests: results };
        """
        res = run_node_eval(script)
        assert "error" not in res
        for t in res["tests"]:
            assert t["val"] == t["expected"], f"Failed for {t['name']}: got {t['val']}, expected {t['expected']}"

    def test_slots_paytable_render_and_read(self):
        script = """
        const results = [];
        
        // Test renderSlotsPaytableEditor with null / empty / standard
        try {
            sandbox.renderSlotsPaytableEditor(null, null);
            const htmlNull = elements['slots-paytable-editor-rows'].innerHTML;
            results.push({ test: "render_null", success: true, hasRows: htmlNull.includes("data-symbol") });
        } catch (e) {
            results.push({ test: "render_null", success: false, error: e.message });
        }

        try {
            sandbox.renderSlotsPaytableEditor(
                { wheel: 5, chest: 10, shell: 20 },
                { wheel: { "3": 100 }, shell: { "1": 2, "2": 5, "3": 25 } }
            );
            const htmlCustom = elements['slots-paytable-editor-rows'].innerHTML;
            results.push({ test: "render_custom", success: true, hasRows: htmlCustom.includes("data-symbol") });
        } catch (e) {
            results.push({ test: "render_custom", success: false, error: e.message });
        }

        // Test updateEstimatedRtp
        try {
            sandbox.updateEstimatedRtp();
            const rtpText = elements['ss-estimated-rtp'].textContent;
            results.push({ test: "update_rtp", success: true, rtpText: rtpText });
        } catch (e) {
            results.push({ test: "update_rtp", success: false, error: e.message });
        }

        return { tests: results };
        """
        res = run_node_eval(script)
        assert "error" not in res
        for t in res["tests"]:
            assert t["success"] is True, f"Failed subtest {t['test']}: {t.get('error')}"

    def test_keno_paytable_tabs_and_rows_render(self):
        script = """
        const results = [];
        try {
            sandbox.renderKenoPaytableTabs();
            const tabsChildren = elements['keno-settings-paytable-tabs'].children.length;
            results.push({ test: "tabs", success: true, tabCount: tabsChildren });
        } catch (e) {
            results.push({ test: "tabs", success: false, error: e.message });
        }

        try {
            sandbox.renderKenoPaytableRows();
            const rowsHtml = elements['keno-paytable-editor-rows'].innerHTML;
            results.push({ test: "rows", success: true, hasRows: rowsHtml.includes("kpe-multiplier") });
        } catch (e) {
            results.push({ test: "rows", success: false, error: e.message });
        }

        return { tests: results };
        """
        res = run_node_eval(script)
        assert "error" not in res
        for t in res["tests"]:
            assert t["success"] is True, f"Failed {t['test']}: {t.get('error')}"
        assert res["tests"][0]["tabCount"] == 10
        assert res["tests"][1]["hasRows"] is True


class TestCacheBustingAndSessionResume:
    """Verify APP_VERSION cache-busting in templates and main.py, and session resume check."""

    def test_app_version_defined_and_bumped(self):
        main_py = MAIN_PY_PATH.read_text(encoding="utf-8")
        import re
        m = re.search(r'APP_VERSION\s*=\s*"(\d+)"', main_py)
        assert m and int(m.group(1)) >= 12, "APP_VERSION should be bumped to at least '12'"

    def test_templates_use_app_version_query_parameter(self):
        admin_html = ADMIN_HTML_PATH.read_text(encoding="utf-8")
        assert 'href="/static/css/admin.css?v={{ APP_VERSION }}"' in admin_html
        assert 'src="/static/js/admin.js?v={{ APP_VERSION }}"' in admin_html

    def test_admin_me_auto_session_resume_logic(self):
        admin_js = ADMIN_JS_PATH.read_text(encoding="utf-8")
        assert "/api/admin/me" in admin_js, "/api/admin/me session check missing in admin.js"
        assert "establishAdminSession" in admin_js
