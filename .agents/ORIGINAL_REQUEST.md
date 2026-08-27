# Original User Request

## 2026-08-27T09:29:47Z

This is a single self-contained fix; keep it small and focused.

Complete the design overhaul, responsiveness hardening, and error remediation for the Safric Admin Panel web application, ensuring a clean Bankio-inspired design on desktop and a polished mobile-native experience in the Telegram Mini App.

Working directory: /home/jonah/Github/bingo
Integrity mode: development

## Requirements

### R1. Responsive Mobile & Desktop Layout Architecture
- Ensure `.command-sidebar` is fixed, solid-backgrounded (`#ffffff`), and cleanly partitioned from `.command-workspace` on desktop (>860px).
- On mobile and tablet screens (<=860px), hide `.command-sidebar` completely from flow and render the topbar and bottom navigation bar (`.bottom-nav`) cleanly.
- Fix the header collision where brand tile "SB" / "Safric Admin" overlaps with "System Settings" / "Live operations" in the topbar.
- Provide fluid, stacked card grids and table wrappers so mobile views in Telegram WebApp appear polished, structured, and never like raw/cluttered unstyled HTML.

### R2. Bankio Color Palette & High-Contrast Typography
- Enforce the Bankio aesthetic:
  - Canvas background: `#f4f6f8`
  - Cards & Surfaces: `#ffffff` with subtle borders (`#e2e8f0`) and soft elevation shadows.
  - Primary Brand: Deep Forest Emerald (`#0f3e36`), Hover (`#0b2e28`), Accent (`#10b981`), Light pill tints (`#e6f4f1`).
  - Text & Headings: High-contrast slate and charcoal (`#0f172a` for titles, `#334155` for body, `#64748b` for secondary labels).
- Ensure all text, table cells, form inputs, and buttons have high contrast and zero illegible white-on-white text.

### R3. Economy Tab Data Loading & Chart Rendering
- Ensure `loadEconomy()` in `src/static/js/admin.js` handles all API responses defensively with complete null safety.
- Gracefully render wallet liabilities, 30-day SVG money flow chart, lifetime transactional metrics, and sub-game breakdowns (Slots, Keno, Aviator) without uncaught `TypeError` or failure toasts.

### R4. Configuration & Settings Tab Error Remediation & Permissions
- Ensure `loadSettings()`, `loadSlotsSettings()`, `loadKenoSettings()`, and `loadAviatorSettings()` load all settings values into form controls defensively.
- Gracefully handle permission checks (Super Admin vs Admin) so unauthorized endpoints don't trigger cascading error toasts or break UI tab switching.
- Verify that paytable editors and sliders sync properly without breaking the DOM.

### R5. Cache-Busting & Automatic Session Resume
- Bump `APP_VERSION` in `src/api/main.py` to force Telegram WebApp and mobile browsers to fetch fresh stylesheets and scripts.
- Check `/api/admin/me` upon page load to automatically resume existing valid admin sessions without forcing redundant TOTP logins.

## Acceptance Criteria

### Verification & Visual Integrity
- [ ] `./.venv/bin/pytest` passes 100% across all 170+ tests.
- [ ] No visual overlap exists between sidebar brand and topbar title across desktop, tablet, and mobile viewports.
- [ ] Economy tab loads all financial cards and charts cleanly with zero console errors or failure toasts.
- [ ] Configuration tab switches views and loads settings smoothly without errors.
- [ ] Mobile viewport (<600px and <860px) renders a clean native mobile UI with sticky bottom navigation and responsive cards.
- [ ] All typography is dark, sharp, and easily readable against canvas and surface backgrounds.
