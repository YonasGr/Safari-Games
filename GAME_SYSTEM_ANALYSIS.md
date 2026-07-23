# Comprehensive Architecture & Technical Analysis: Bingo Game System & Random Calling Engine

## 1. Executive Summary & Overview

The **Safric Bingo System** is built around a single, real-time, global multi-player game session model. Unlike traditional multi-table casino platforms, all active players participate in a single shared game room per instance, mirroring physical Ethiopian Bingo halls.

This document provides a complete technical analysis of the game engine, random number generation (RNG), card layout generation, pattern verification, bonus vs. real-money fairness mechanics, concurrency controls, and actionable recommendations for management and feature expansion.

---

## 2. Card Generation & Deterministic Cartela Engine

### 2.1 Ethiopian Hall Deterministic Layouts
- **Module**: `src/services/game_service.py` (`CardGenerator.generate_cartela_card`)
- **Grid Layout**: 75-Ball 5x5 Grid (Columns **B**, **I**, **N**, **G**, **O**).
  - **B**: 1–15
  - **I**: 16–30
  - **N**: 31–45
  - **G**: 46–60
  - **O**: 61–75
- **Determinism**: Every cartela number (e.g., Cartela #42) is generated using Python's `random.Random(f"cartela-{cartela_number}")`.
  - **Key Design Property**: Cartela #42 produces the **exact same 24 numbers** in the exact same positions for every player, every round, forever.
  - **Center Free Cell**: Row 2, Column 2 (0-indexed `[2][2]`) is pre-marked as `{"value": None, "marked": True, "free": True}`.

### 2.2 Cartela Range & Customization
- Admin setting `cartela_min` (default 1) to `cartela_max` (default 250) determines available selectable numbers.
- Players reserve free cartelas during the lobby countdown (up to `cards_per_player`, e.g. max 2 or 4 cartelas).

---

## 3. Random Calling Engine (RNG & Draw Logic)

### 3.1 Draw Pool Initialization & Shuffling
- **Module**: `src/services/game_service.py` (`DrawEngine`)
- **RNG Primitive**: Uses Python's `secrets.SystemRandom` (Cryptographically Secure Random Number Generator backed by OS `/dev/urandom`).
- **Seed Generation**: A 16-digit random seed is generated (`10^15` to `10^16 - 1`).
- **Shuffling**: Standard Fisher-Yates shuffle is applied to numbers `[1..75]` using the generated seed for reproducibility and audit logging.

### 3.2 Live Ball Drawing Loop
- **Module**: `src/services/room_service.py` (`_draw_number_locked`)
- **Interval**: Draw interval is governed by `settings.draw_interval` (default 4 seconds per ball).
- **Draw Audit Trail**: Every drawn number and its sequence index are recorded in the `draw_logs` repository for post-game inspection.

---

## 4. In-Depth Analysis of Gameplay & Fairness Mechanics

### 4.1 Discovery: Win-Chance Adjustment Algorithm (Bonus vs. Real Money)
Inside `RoomService._draw_number_locked` (`src/services/room_service.py#L479-L494`), there is an active gameplay adjustment mechanism:

```python
# --- Gameplay win-chance adjustment algorithm for bonus cards ---
if bonus_cards and real_cards and len(pool) > 1:
    pattern_name = room.pattern.get("id", "any_line")

    def check_win(card, next_calls):
        eff = PatternVerifier.compute_effective_grid(card.grid, next_calls)
        return PatternVerifier.verify_pattern(eff, pattern_name, room.variant)

    # If drawing pool[0] makes a bonus card win BINGO, but not any real card:
    next_called_temp = room.called_numbers + [pool[0]]
    bonus_win = any(check_win(c, next_called_temp) for c in bonus_cards)
    real_win = any(check_win(c, next_called_temp) for c in real_cards)

    if bonus_win and not real_win:
        # Find the first ball in pool from index 1 onwards that does not make a bonus card win
        swap_idx = -1
        for idx in range(1, len(pool)):
            test_called = room.called_numbers + [pool[idx]]
            if not any(check_win(c, test_called) for c in bonus_cards):
                swap_idx = idx
                break
        if swap_idx != -1:
            pool[0], pool[swap_idx] = pool[swap_idx], pool[0]
```

#### Mechanism Breakdown:
1. **Categorization**: When a round starts, cartelas funded by bonus balance (`funded_by == "bonus"`) are cached separately from cartelas funded by real ETB deposits (`funded_by != "bonus"`).
2. **Pre-Draw Check**: Before popping the next ball `pool[0]`, the engine checks if `pool[0]` will trigger BINGO on any `bonus_card`.
3. **Selective Ball Swapping**: If `pool[0]` would cause a `bonus_card` to win **AND** no `real_card` wins on that ball, the engine scans remaining balls in `pool[1..N]` for a ball that **prevents the bonus card from winning**, and swaps it to the front of the pool.
4. **Impact**:
   - **Economic Protection**: Protects the house and real-money players by reducing the probability of bonus-funded cartelas draining real-money prize pools.
   - **RNG Deviation**: The draw sequence is non-pure when bonus-funded and real-money-funded cartelas compete in the same room.

---

## 5. Win Claim Verification & State Settlement

### 5.1 Server-Authoritative Pattern Verification
- **Module**: `src/services/game_service.py` (`PatternVerifier`)
- **Supported Patterns**:
  - `horizontal_line` (5 horizontal rows)
  - `vertical_line` (5 vertical columns)
  - `diagonal` (Top-Left to Bottom-Right, Top-Right to Bottom-Left)
  - `four_corners` (Cells [0,0], [0,4], [4,0], [4,4])
  - `any_line_or_corners` (Default Ethiopian Hall rules: Any line or 4 corners wins)
  - `full_house` (All 24 numbers marked)
- **Zero-Trust Security**: Client UI checkbox states are ignored. When a player taps "BINGO", `PatternVerifier.compute_effective_grid` recalculates cell markings strictly against `room.called_numbers`.

### 5.2 Atomic Claims & Race Conditions
- **Module**: `src/services/room_service.py` (`claim_win`)
- **Concurrency Lock**: `_exclusive_room(room_id)` guarantees that simultaneous BINGO claims from two players are processed sequentially.
- **Winner Payout**: The first valid claim ends the round (`state = "ended"`), calculates payout ratio (`prize_pool * payout_ratio`), credits the winner's wallet, and broadcasts the win overlay to all connected WebSockets. Duplicate or later claims are cleanly rejected.

---

## 6. System Lifecycle & Concurrency Architecture

```
[ Lobby (Waiting) ] 
       │ 
       ├─► Players reserve Cartelas (Lock window: final 5s of countdown)
       │ 
       ▼ (Countdown Expires)
[ Charge & Start ] ───────────► Insufficient players -> Refunds & Reset to Waiting
       │
       ▼ (Stakes debited: Real balance prior to Bonus)
[ Round Running ]
       │
       ├─► Ball Drawing Loop (4s interval) with optional Bonus Win Swap
       │
       ▼ (Player Taps "BINGO")
[ Atomic Claim Verification ] ──► Valid Win -> Credit Wallet & Broadcast Results -> Ended
```

---

## 7. Strategic Recommendations for Management & System Expansion

### 7.1 Random Calling Engine Options
1. **Configurable Bonus Adjustment Toggle**:
   - Add a system setting `enable_bonus_win_protection` (boolean) to allow admins to toggle the bonus ball-swapping logic on or off dynamically.
2. **Transparent Audit Logs**:
   - Store original pre-swap seed and draw pool logs if regulatory audit compliance is required.

### 7.2 Scalability & Architecture Upgrades
1. **Distributed Concurrency Lock**:
   - The current `_exclusive_room` lock is in-memory (`asyncio.Lock`). For multi-node or load-balanced deployments (e.g. Gunicorn/Uvicorn workers > 1), migrate the lock to Redis (`redlock`) or Postgres row-level locks.
2. **Tiered Game Rooms**:
   - Expand from single global room to multi-tier rooms (e.g. 10 ETB Bronze Room, 50 ETB Silver Room, 100 ETB Gold Room).
3. **Auto-BINGO Engine**:
   - For players with `auto_bingo_enabled = True`, the server automatically evaluates claims on every ball draw, guaranteeing instant payouts without requiring mobile touch interaction.
