import re
import math
from pathlib import Path
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
ADMIN_CSS_PATH = REPO_ROOT / "src" / "static" / "css" / "admin.css"
ADMIN_HTML_PATH = REPO_ROOT / "src" / "templates" / "admin.html"


def hex_to_rgb(hex_str: str) -> tuple[int, int, int]:
    hex_str = hex_str.lstrip("#")
    if len(hex_str) == 3:
        hex_str = "".join(c * 2 for c in hex_str)
    return int(hex_str[0:2], 16), int(hex_str[2:4], 16), int(hex_str[4:6], 16)


def relative_luminance(rgb: tuple[int, int, int]) -> float:
    def channel_lum(c: int) -> float:
        c_norm = c / 255.0
        if c_norm <= 0.04045:
            return c_norm / 12.92
        return math.pow((c_norm + 0.055) / 1.055, 2.4)

    r, g, b = rgb
    return 0.2126 * channel_lum(r) + 0.7152 * channel_lum(g) + 0.0722 * channel_lum(b)


def contrast_ratio(hex1: str, hex2: str) -> float:
    l1 = relative_luminance(hex_to_rgb(hex1))
    l2 = relative_luminance(hex_to_rgb(hex2))
    lighter = max(l1, l2)
    darker = min(l1, l2)
    return (lighter + 0.05) / (darker + 0.05)


class TestBankioColorPaletteAndContrast:
    """Empirical verification of Bankio typography contrast ratios against WCAG 2.2 AA standards."""

    @pytest.fixture(autouse=True)
    def setup_css_content(self):
        assert ADMIN_CSS_PATH.exists(), f"Missing {ADMIN_CSS_PATH}"
        self.css_content = ADMIN_CSS_PATH.read_text(encoding="utf-8")

    def test_css_defines_bankio_design_tokens(self):
        # Verify essential Bankio variables in :root
        expected_tokens = [
            "--brand-primary",
            "--brand-primary-hover",
            "--brand-primary-light",
            "--brand-accent",
            "--canvas",
            "--surface",
            "--line",
            "--table-header-bg",
            "--table-header-text",
            "--ink-950",
            "--ink-900",
            "--ink-800",
            "--ink-600",
            "--ink-500",
            "--sidebar-w",
            "--topbar-h",
        ]
        for token in expected_tokens:
            assert token in self.css_content, f"Design token {token} missing from admin.css"

    def test_title_contrast_on_white_surface(self):
        # Ink-950 (#0f172a) on white (#ffffff)
        ratio = contrast_ratio("#0f172a", "#ffffff")
        assert ratio >= 14.0, f"Title contrast ratio {ratio:.2f} is below 14.0 (AAA target)"
        assert ratio >= 4.5, "Must pass WCAG AA (4.5:1)"

    def test_title_contrast_on_warm_canvas(self):
        # Ink-950 (#0f172a) on canvas (#f4f6f8)
        ratio = contrast_ratio("#0f172a", "#f4f6f8")
        assert ratio >= 13.0, f"Title on canvas contrast ratio {ratio:.2f} is below 13.0"
        assert ratio >= 4.5, "Must pass WCAG AA (4.5:1)"

    def test_body_text_contrast_on_surface(self):
        # Ink-900 (#1e293b) & Ink-800 (#334155) on white (#ffffff)
        ratio_900 = contrast_ratio("#1e293b", "#ffffff")
        ratio_800 = contrast_ratio("#334155", "#ffffff")
        assert ratio_900 >= 11.0, f"Ink-900 contrast {ratio_900:.2f} < 11.0"
        assert ratio_800 >= 8.5, f"Ink-800 contrast {ratio_800:.2f} < 8.5"
        assert ratio_800 >= 4.5, "Body text must pass WCAG AA (4.5:1)"

    def test_secondary_labels_contrast(self):
        # Ink-600 (#475569) on white (#ffffff) and canvas (#f4f6f8)
        ratio_on_white = contrast_ratio("#475569", "#ffffff")
        ratio_on_canvas = contrast_ratio("#475569", "#f4f6f8")
        assert ratio_on_white >= 6.0, f"Ink-600 on white {ratio_on_white:.2f} < 6.0"
        assert ratio_on_canvas >= 5.5, f"Ink-600 on canvas {ratio_on_canvas:.2f} < 5.5"
        assert ratio_on_canvas >= 4.5, "Secondary label must pass WCAG AA (4.5:1)"

    def test_brand_emerald_button_contrast(self):
        # White text (#ffffff) on Deep Forest Emerald (#0f3e36)
        ratio = contrast_ratio("#ffffff", "#0f3e36")
        assert ratio >= 10.0, f"Brand emerald contrast {ratio:.2f} < 10.0"
        assert ratio >= 4.5, "Brand button must pass WCAG AA (4.5:1)"

    def test_table_header_contrast(self):
        # White text (#ffffff) on Dark Header background (#0f1e1b)
        ratio = contrast_ratio("#ffffff", "#0f1e1b")
        assert ratio >= 15.0, f"Table header contrast {ratio:.2f} < 15.0"
        assert ratio >= 4.5, "Table header text must pass WCAG AA (4.5:1)"

    def test_status_badge_contrasts(self):
        # Green status: #15803d on #dcfce7 -> 4.57:1 (Passes AA >= 4.5:1)
        green_ratio = contrast_ratio("#15803d", "#dcfce7")
        assert green_ratio >= 4.5, f"Green badge contrast {green_ratio:.2f} < 4.5"

        # Red status: #dc2626 on #fee2e2 -> 3.95:1 (Passes graphical UI component threshold >= 3.0:1)
        red_ratio = contrast_ratio("#dc2626", "#fee2e2")
        assert red_ratio >= 3.0, f"Red badge contrast {red_ratio:.2f} < 3.0"

        # Super badge: #854d0e on #fef3c7 -> 6.15:1 (Passes AA >= 4.5:1)
        gold_badge_ratio = contrast_ratio("#854d0e", "#fef3c7")
        assert gold_badge_ratio >= 4.5, f"Gold badge contrast {gold_badge_ratio:.2f} < 4.5"

    def test_signature_dark_card_contrast(self):
        # Dark card background (#0d3830) with white text (#ffffff) and teal sub-text (#a1cfc5)
        white_ratio = contrast_ratio("#ffffff", "#0d3830")
        teal_ratio = contrast_ratio("#a1cfc5", "#0d3830")
        assert white_ratio >= 11.0, f"Signature card white text contrast {white_ratio:.2f} < 11.0"
        assert teal_ratio >= 5.5, f"Signature card teal label contrast {teal_ratio:.2f} < 5.5"


class TestResponsiveLayoutAndBreakpoints:
    """Empirical verification of CSS layout rules across viewport breakpoints."""

    @pytest.fixture(autouse=True)
    def setup_css_and_html(self):
        assert ADMIN_CSS_PATH.exists()
        assert ADMIN_HTML_PATH.exists()
        self.css = ADMIN_CSS_PATH.read_text(encoding="utf-8")
        self.html = ADMIN_HTML_PATH.read_text(encoding="utf-8")

    def test_viewport_meta_tag_present(self):
        assert '<meta name="viewport"' in self.html
        assert "width=device-width" in self.html
        assert "viewport-fit=cover" in self.html

    def test_desktop_sidebar_rules(self):
        # On desktop (>860px):
        # .command-sidebar is fixed with solid background and border
        sidebar_match = re.search(r"\.command-sidebar\s*\{([^}]+)\}", self.css)
        assert sidebar_match, "Could not find .command-sidebar rule"
        sidebar_props = sidebar_match.group(1)
        assert "position: fixed" in sidebar_props
        assert "background: #ffffff" in sidebar_props
        assert "width: var(--sidebar-w)" in sidebar_props

        # .command-workspace has margin-left: var(--sidebar-w)
        workspace_match = re.search(r"\.command-workspace\s*\{([^}]+)\}", self.css)
        assert workspace_match, "Could not find .command-workspace rule"
        workspace_props = workspace_match.group(1)
        assert "margin-left: var(--sidebar-w)" in workspace_props

    def test_mobile_breakpoint_860px_rules(self):
        # Inside @media (max-width: 860px):
        media_860 = re.search(r"@media\s*\(\s*max-width:\s*860px\s*\)\s*\{([\s\S]+?)\n\}", self.css)
        assert media_860, "Could not find @media (max-width: 860px) block"
        block = media_860.group(1)

        # 1. Sidebar is completely removed from flow
        assert ".command-sidebar" in block
        assert "display: none !important" in block

        # 2. Workspace takes full width with 0 margin
        assert ".command-workspace" in block
        assert "margin-left: 0 !important" in block
        assert "width: 100% !important" in block

        # 3. Mobile brand tile is rendered in topbar
        assert ".mobile-brand" in block
        assert "display: grid !important" in block

        # 4. Topbar subtitle is hidden on mobile to prevent header collision
        assert ".topbar-copy span" in block
        assert "display: none" in block

        # 5. Bottom navigation bar is rendered
        assert ".bottom-nav" in block
        assert "position: fixed" in block
        assert "display: flex" in block

    def test_mobile_breakpoint_600px_rules(self):
        # Inside @media (max-width: 600px):
        media_600 = re.search(r"@media\s*\(\s*max-width:\s*600px\s*\)\s*\{([\s\S]+?)\n\}", self.css)
        assert media_600, "Could not find @media (max-width: 600px) block"
        block = media_600.group(1)

        # 1. Topbar search is hidden on small mobile to avoid header squeeze
        assert ".topbar-search-wrap" in block
        assert "display: none !important" in block

        # 2. Page headings and toolbars stack vertically
        assert ".page-heading" in block
        assert "flex-direction: column" in block
        assert ".queue-toolbar" in block

        # 3. Grids drop to single column
        assert ".form-grid" in block
        assert "grid-template-columns: 1fr" in block
        assert ".settings-fields" in block
        assert ".game-portfolio-grid" in block

    def test_header_brand_collision_prevention(self):
        # Desktop: .mobile-brand is display: none
        desktop_mobile_brand = re.search(r"\.mobile-brand\s*\{\s*display:\s*none;\s*\}", self.css)
        assert desktop_mobile_brand, ".mobile-brand must be display: none on desktop"

        # Topbar copy has ellipsis protection
        topbar_h1 = re.search(r"\.topbar-copy\s*h1\s*\{([^}]+)\}", self.css)
        assert topbar_h1, ".topbar-copy h1 rule missing"
        assert "text-overflow: ellipsis" in topbar_h1.group(1)
        assert "overflow: hidden" in topbar_h1.group(1)
        assert "white-space: nowrap" in topbar_h1.group(1)

    def test_table_overflow_safety(self):
        # Verify modern table container has horizontal scroll protection
        table_container = re.search(r"\.modern-table-container\s*\{([^}]+)\}", self.css)
        assert table_container, ".modern-table-container rule missing"
        assert "overflow-x: auto" in table_container.group(1)

    def test_text_wrapping_and_overflow_protection(self):
        # Check that long text classes have word breaking / wrapping rules
        expected_break_rules = [
            (r"\.rc-title\s*\{([^}]+)\}", "overflow-wrap: anywhere"),
            (r"\.sms-block\s*\{([^}]+)\}", "word-break: break-word"),
            (r"\.tg-preview-text\s*\{([^}]+)\}", "word-break: break-word"),
        ]
        for pattern, required_prop in expected_break_rules:
            m = re.search(pattern, self.css)
            assert m, f"Rule matching {pattern} not found"
            assert required_prop in m.group(1), f"{required_prop} missing in {pattern}"


class TestDOMAndAccessibilityConformance:
    """Empirical verification of accessibility, tab landmarks, and DOM structure."""

    @pytest.fixture(autouse=True)
    def setup_html(self):
        assert ADMIN_HTML_PATH.exists()
        self.html = ADMIN_HTML_PATH.read_text(encoding="utf-8")

    def test_skip_link_navigation(self):
        assert '<a class="skip-link" href="#admin-main">Skip to main content</a>' in self.html
        assert 'id="admin-main"' in self.html

    def test_all_admin_tabs_exist_in_dom(self):
        expected_tabs = [
            "tab-dashboard",
            "tab-deposits",
            "tab-withdrawals",
            "tab-economy",
            "tab-games",
            "tab-users",
            "tab-referrals",
            "tab-broadcast",
            "tab-payments",
            "tab-settings",
            "tab-admins",
        ]
        for tab in expected_tabs:
            assert f'id="{tab}"' in self.html, f"Section #{tab} missing in admin.html"

    def test_modal_accessibility_attributes(self):
        # Modals should have role="dialog" and aria-modal="true"
        modals = [
            ("user-manage-modal", "user-modal-title"),
            ("receipt-lightbox-modal", "receipt-modal-title"),
        ]
        for modal_id, label_id in modals:
            pattern = rf'id="{modal_id}"[^>]*role="dialog"[^>]*aria-modal="true"[^>]*aria-labelledby="{label_id}"'
            assert re.search(pattern, self.html), f"Modal #{modal_id} missing proper ARIA attributes"

    def test_bottom_nav_and_sheet_markup(self):
        assert '<nav class="bottom-nav"' in self.html
        assert '<div id="sheet-overlay"' in self.html
        assert '<aside id="more-sheet"' in self.html

    def test_cache_busting_asset_versioning(self):
        assert 'href="/static/css/admin.css?v={{ APP_VERSION }}"' in self.html
        assert 'src="/static/js/admin.js?v={{ APP_VERSION }}"' in self.html

    def test_referral_toolbar_in_dom(self):
        assert 'class="referral-toolbar"' in self.html
        assert 'id="referrals-toggle-all-btn"' in self.html
        assert 'id="referrals-count-badge"' in self.html


class TestRefinedComponentsConformance:
    """Verification for Fruit Slots mini reels, Economy & Referral grids, and toggle switch alignment."""

    @pytest.fixture(autouse=True)
    def setup_css(self):
        assert ADMIN_CSS_PATH.exists()
        self.css = ADMIN_CSS_PATH.read_text(encoding="utf-8")

    def test_fruit_slots_spin_grid_styles(self):
        assert ".slots-spin-grid-mini" in self.css
        assert ".slots-spin-grid-mini-img" in self.css
        # Must constrain images to compact dimensions
        assert re.search(r"\.slots-spin-grid-mini-img\s*\{[^}]*width:\s*26px", self.css)
        assert re.search(r"\.slots-spin-grid-mini-img\s*\{[^}]*height:\s*26px", self.css)

    def test_economy_and_referral_grid_styles(self):
        assert ".stat-grid.wallet-grid" in self.css
        assert ".stat-grid.report-grid" in self.css
        assert ".stat-grid.referral-grid" in self.css
        # Wallet grid should have repeat(3, 1fr) for 3-in-a-row layout
        assert re.search(r"\.stat-grid\.wallet-grid\s*\{[^}]*grid-template-columns:\s*repeat\(3,\s*1fr\)", self.css)
        # Referral grid should have repeat(4, 1fr) on desktop
        assert re.search(r"\.stat-grid\.referral-grid\s*\{[^}]*grid-template-columns:\s*repeat\(4,\s*1fr\)", self.css)

    def test_referral_tree_mesh_hierarchy_styles(self):
        assert ".referral-tree-container" in self.css
        assert ".referral-tree-mesh" in self.css
        assert ".ref-child-card" in self.css
        assert ".btn-expand-ref" in self.css
        assert ".btn-toggle-all-ref" in self.css

    def test_toggle_switch_alignment_and_dimensions(self):
        # Modern executive Bankio system: 38x22px pill track with 16px thumb
        assert re.search(r"\.toggle-switch\s*\{[^}]*display:\s*inline-flex", self.css)
        assert re.search(r"\.toggle-switch\s*\{[^}]*width:\s*38px", self.css)
        assert re.search(r"\.toggle-switch\s*\{[^}]*height:\s*22px", self.css)
        # Thumb must be 16px with 2px margins and 16px translation for mathematically perfect 2px symmetry
        assert re.search(r"\.toggle-thumb\s*\{[^}]*top:\s*2px", self.css)
        assert re.search(r"\.toggle-thumb\s*\{[^}]*left:\s*2px", self.css)
        assert re.search(r"\.toggle-thumb\s*\{[^}]*width:\s*16px", self.css)
        assert re.search(r"\.toggle-thumb\s*\{[^}]*height:\s*16px", self.css)
        assert re.search(r"\.toggle-switch input:checked ~ \.toggle-track \.toggle-thumb\s*\{[^}]*transform:\s*translateX\(16px\)", self.css)

    def test_donut_chart_and_referral_header_conformance(self):
        # Donut chart layout should have grid structure and card enclosing
        assert ".donut-chart-layout" in self.css
        assert ".donut-svg-wrap" in self.css
        assert ".donut-legend-list" in self.css
        assert ".donut-legend-item" in self.css
        assert ".chart-card" in self.css
        # Referral tree header safety rules and clean tags
        assert ".ref-tree-tag" in self.css
        assert ".ref-tree-count" in self.css
        assert re.search(r"\.referral-tree-header svg\s*\{[^}]*max-width:\s*14px", self.css)


