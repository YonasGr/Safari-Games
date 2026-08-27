# DISPATCH - 2026-08-27T09:37:53Z

Worker: worker_m1
Role: Implementer (Milestone M1: Layout & Bankio Styling Overhaul - R1 & R2)
Exclusively owned files:
- src/static/css/admin.css
- src/templates/admin.html

Reference files:
- /home/jonah/Github/bingo/.agents/ORIGINAL_REQUEST.md
- /home/jonah/Github/bingo/.agents/teamwork_preview_explorer_survey_1/handoff.md

Tasks:
1. In `src/static/css/admin.css`:
   - Add semantic color aliases and variables to `:root` (`--pos`, `--pos-bg`, `--neg`, `--neg-bg`, `--warn`, `--warn-bg`, `--info`, `--info-bg`, `--gold`, `--accent`, `--text`, `--text-dim`, `--text-faint`, `--border`, `--border-strong`, `--bg-elevated`, `--surface-2`).
   - Fix topbar collisions: add text clipping (`white-space: nowrap; overflow: hidden; text-overflow: ellipsis;`) on `.topbar-copy h1` and `.topbar-copy span`, ensure `.topbar-left` and `.topbar-copy` have `min-width: 0`, hide `.topbar-search-wrap` on `@media (max-width: 600px)`, optimize brand tile on mobile.
   - Add complete Bankio surface primitives: `.record-list`, `.record-card`, `.rc-top`, `.rc-title`, `.rc-amount`, `.rc-meta`, `.rc-actions`, `.rc-detail-grid`, `.tg-copy`, `.sms-block`, `.winner-line`, `.decided-note`, `.empty-state`, `.es-icon`, `.stat-card`, `.stat-label`, `.stat-value`, `.btn-approve`, `.btn-reject`, `.btn-delete`, `.btn-ghost`, `.super-admin-card`, `.ledger-row`, `.referral-sub-list`.
   - Add modern MFA login styles: `.mfa-quick-actions`, `.paste-code-btn`, `.auto-pasted-pill`, `.otp-inputs`, `.otp-box`, `.otp-submit-btn`, `.error-text`, `@keyframes shake`.
   - Ensure high contrast typography: canvas `#f4f6f8`, cards `#ffffff` with `#e2e8f0` border, primary titles `#0f172a`, secondary `#334155` / `#64748b`.
2. In `src/templates/admin.html`:
   - Align `#receipt-lightbox-modal` element IDs (`receipt-modal-player`, `receipt-modal-amount`, `receipt-modal-method`, `receipt-modal-date`, `receipt-modal-sms`, `receipt-modal-close`, `receipt-approve-btn`, `receipt-reject-btn`) to match frontend JS expectations.
3. Run pytest / verify changes.
