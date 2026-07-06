1. Update Configuration and Constants
   - Update src/core/config.py with new bonus amount (50 ETB), limits (Deposit 50-70k, Withdrawal 200-10k), and payment info (Telebirr/CBE 0909823587).
   - Remove Awash Bank.
2. Update Models and Schemas
   - Update Player, Wallet, Transaction, and GameRoom schemas in src/models/schemas.py.
   - Add admin roles, withdrawal info, and bonus-tracking fields.
3. Enhance Pattern Verification
   - Update PatternVerifier in src/services/game_service.py to include "four corners".
4. Implement Admin Service & Management
   - Create logic for managing admins and global settings in Firestore.
5. Update Wallet and Transaction Logic
   - Implement withdrawal requests and bonus wagering/locking logic in src/services/wallet_service.py.
6. Rewrite Room and Game Flow
   - Update src/services/room_service.py and src/api/main.py to support real-time cartela picking broadcasts and single-player starts (min_players_to_start = 1).
7. Frontend Overhaul (Mini App)
   - Update src/templates/index.html and src/static/js/app.js.
   - Add real-time balance, 1-100 cartela grid with live updates, Deposit/Withdrawal UI, Auto-Bingo toggle, and Admin panel.
8. Bot Updates
   - Update src/bot/telegram_bot.py to reflect new payment info and admin commands.
9. Complete pre commit steps
   - Complete pre commit steps to make sure proper testing, verifications, reviews and reflections are done.
10. Submit the change.
