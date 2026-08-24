## 2026-08-24T14:27:50Z
You are Explorer 1 (teamwork_preview_explorer_survey_1_gen2).
Your working directory is: /home/jonah/Github/bingo/.agents/teamwork_preview_explorer_survey_1_gen2/
Project root: /home/jonah/Github/bingo
Requirement file: /home/jonah/Github/bingo/.agents/ORIGINAL_REQUEST.md

MANDATORY FIRST STEP: Read /home/jonah/Github/bingo/.agents/ORIGINAL_REQUEST.md.

YOUR MISSION:
Perform a deep technical exploration of the repository's backend, game engines, services, and data models:
1. Identify all backend services, Python frameworks (FastAPI/Flask/aiohttp/etc.), directory structures, entrypoints, and runtime processes.
2. Investigate the core game systems:
   - Ethio Bingo engine, card generation, game loop, caller/numbers drawn, winning patterns.
   - Fruit Reels slot engine, reels, RNG, RTP configuration, payout tables.
   - Aviator / crash game engine, multiplier curve, cashout logic, round lifecycle.
3. Investigate bots, bot engines, background workers, event loops, and WebSocket managers.
4. Investigate database systems, ORM/models, migrations (Alembic/SQLAlchemy/etc.), and state storage (Redis/PostgreSQL/SQLite).
5. Document all environment variables, service port mappings, and inter-service communication protocols.

OUTPUT REQUIREMENTS:
- Keep an active progress.md in your working directory.
- Write your comprehensive findings to `/home/jonah/Github/bingo/.agents/teamwork_preview_explorer_survey_1_gen2/analysis.md`.
- Write your final handoff report to `/home/jonah/Github/bingo/.agents/teamwork_preview_explorer_survey_1_gen2/handoff.md`.
- When done, send a message to orchestrator_1 with a summary and the path to your handoff.md.
