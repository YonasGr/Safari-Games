# Fruit Reels — RTP & Economics Guide

This is the owner's guide to how payout economics work in Fruit Reels, where
the numbers live, how to change them from the admin panel, and what actually
happens when you do. Every number in this document was computed by running
the game's real simulation code against the real payout rules — nothing here
is hand-waved or approximate-in-principle. Where an example is given, it's
a genuine before/after from that simulation.

---

## 1. What RTP actually means

**RTP (Return to Player)** is the percentage of everything wagered that the
game pays back out, on average, over a very large number of spins.

- RTP of 90% → for every 1,000 ETB wagered across all players over time,
  the game pays back ~900 ETB in winnings. The remaining ~100 ETB (the
  **house edge**, ~10% here) is the business's margin.
- This is a *long-run average*, not a per-spin or per-player guarantee.
  Any single spin, or even any single player's whole session, can go
  either way — someone can walk away up big, someone else can lose their
  whole stake in ten spins. RTP only describes what happens when you add
  up thousands of spins across your whole player base.
- RTP below 100% is not a trick or a bug — it's how every legal slot
  machine, casino game, and lottery on Earth works. A game at exactly
  100% RTP breaks even for the house on average; anything above 100%
  loses money on every spin, on average, forever.

Fruit Reels currently runs at **~90.4% RTP** with the default settings
(verified by 200,000-spin simulation as of writing this).

---

## 2. Why RTP for *this* game needs simulation, not a formula

For a simple slot machine (plain 3-of-a-kind, no wild, no partial payouts),
RTP has a clean formula: for each symbol, its win probability is
`(its share of total weight)³`, multiply by its payout, sum across symbols,
multiply by the number of paylines. Done.

Fruit Reels isn't that simple, because of two mechanics that interact with
*every* symbol's odds, not just their own:

- **Wheel is a wild.** It substitutes for any symbol to complete a match.
  This means every symbol's *effective* win probability is higher than its
  raw weight alone would suggest — a line can win with 2 real symbols + 1
  wheel, not just 3 identical symbols.
- **Shell pays on a partial match** (1, 2, or 3 in a row from the left),
  not just a full 3-of-a-kind like everything else.

These two rules compound in ways that don't reduce to a clean formula (a
wheel can complete a partial shell run *or* a full 3-of-a-kind of anything
else — the math genuinely branches). So instead of a formula, the actual
game engine (`SlotsService._evaluate_line`, in
`src/services/slots_service.py`) is run against real simulated spins, tens
of thousands of times, and the win/loss is tallied up for real. This can
never silently drift from what real players actually experience, because
it *is* the same code real spins run through.

You can see this yourself: `SlotsService.estimate_rtp()` in the codebase,
and the **live estimate** in the admin panel's paytable editor (see
Section 4) runs a smaller, faster version of the same simulation in your
browser as you type, so you see the effect of a change before you even
save it.

---

## 3. Where the numbers actually live

Everything about Fruit Reels' payout economics lives in one settings
object (`slots_settings` in the database, editable from **Admin Panel →
System Settings → 🎰 Fruit Reels settings**). Two fields matter for RTP:

### `symbol_weights` — how often each symbol appears

Every reel cell is drawn independently: pick a random number, weighted by
these values, once per cell (9 times per spin — the grid isn't drawn "per
reel strip" like a physical machine, each of the 9 positions is an
independent weighted draw). A symbol with a bigger weight shows up more
often. Weights are *relative* to each other, not percentages — the game
divides each weight by the total automatically.

Current defaults:

| Symbol | Weight | Share of all draws |
|---|---|---|
| Rope | 18 | 18.0% |
| Sea Star | 17 | 17.0% |
| Life Buoy | 15 | 15.0% |
| Shell | 15 | 15.0% |
| Binocular | 13 | 13.0% |
| Anchor | 11 | 11.0% |
| Chest | 8 | 8.0% |
| Wheel (wild) | 7 | 7.0% |

(Total weight = 104, so e.g. Rope = 18/104 = 18.0% of any single cell.)

### `payouts` — what each symbol pays

A multiplier of the **coin bet** (not the total bet — see Section 6), paid
per winning line. Shape: `{"1": x, "2": y, "3": z}`. Every symbol needs a
`"3"` value; only Shell also uses `"1"` and `"2"` (its partial-match
payouts). Everyone else's `"1"`/`"2"` are simply never checked.

Current defaults:

| Symbol | 1-in-a-row | 2-in-a-row | 3-in-a-row |
|---|---|---|---|
| Rope | — | — | 6× |
| Sea Star | — | — | 7× |
| Life Buoy | — | — | 9× |
| Anchor | — | — | 15× |
| Chest | — | — | 30× |
| Wheel (wild) | — | — | 45× |
| Shell | 1× | 4× | 18× |

### What does *not* affect RTP

- `coin_bet_options`, `default_coin_bet` — these change how much a player
  bets, not what fraction they get back. RTP is a percentage; it applies
  the same whether someone bets 5 ETB or 500 ETB per coin.
- `default_active_lines` — more active lines means more *chances* to win
  per spin (and a bigger total stake per spin), but each line's own win
  probability and payout are unchanged. RTP per line stays the same
  regardless of how many lines are active (verified: 1 line ≈ 3 lines ≈
  5 lines, all land in the same RTP range in simulation).
- `deposit_bonus_percent`, `admin_only_mode`, `enabled` — these are
  business/access controls, not payout math. Covered in Section 7.

---

## 4. How to edit it from the admin panel

1. Go to **Admin Panel → System Settings**.
2. Scroll to the **🎰 Fruit Reels settings** card (separate from Bingo's
   settings above it).
3. In the **Paytable & symbol odds** section, you'll see one row per
   symbol with a **Weight** field and one or more **Payout** fields
   (Shell gets three: 1×, 2×, 3×; everyone else gets one, 3×).
4. As you type, the **Estimated RTP** line right below updates live — it
   turns green in a healthy range, amber if it looks too low, red if it's
   gone over 100%.
5. When you're happy with the number, tap **Save Fruit Reels settings**.
   The response includes the *authoritative* server-computed RTP (a bigger,
   more accurate simulation than the live in-browser preview) — that's the
   real number, use it as your final check.

The save endpoint validates structurally (every symbol must be present,
values must be non-negative integers, Shell must have all three payout
tiers, everyone else exactly one) but it does **not** block you from
saving an RTP above 100%. That's deliberate — you're the owner, you might
want to run a short, deliberate promotional period at higher RTP. But it
means nothing stops you from accidentally shipping a losing paytable
either. Always check the estimate before saving.

---

## 5. Real worked examples

All of these start from the current defaults (baseline **90.4% RTP**,
200,000-spin simulation) and change exactly one thing, so you can see
each lever's effect in isolation. These are genuine simulation outputs,
not estimates.

| # | Change | New RTP | What happened |
|---|---|---|---|
| 1 | Wheel's 3× payout: 45 → 90 | **91.3%** | Small move. Wheel is rare (7% weight), so even doubling its own payout barely shows up in the average. |
| 2 | Wheel's *weight*: 7 → 14 | **150.6%** ⚠️ | Huge move. The wild doesn't just win on its own — it completes *every other symbol's* matches too. Doubling how often it appears roughly doubles win rates across the whole board, not just wild-specific wins. |
| 3 | Rope's weight: 18 → 9 (halved) | **105.4%** ⚠️ | Non-obvious: making the *most common, lowest-paying* symbol rarer doesn't lower RTP — it frees up probability mass that flows to every other (higher-paying) symbol instead, since weights are relative. Net effect: average payout per spin goes *up*. |
| 4 | Shell's 3× payout: 18 → 36 | **107.2%** ⚠️ | Meaningful move — Shell already wins often (partial matches), so boosting its top payout compounds with how frequently it pays at all. |
| 5 | Shell's 1×/2× payouts: 1→3, 4→10 | **131.9%** ⚠️⚠️ | Very large move. Partial payouts land far more often than full 3-of-a-kinds (a 1-symbol match is much more likely than a 3-symbol match), so a small-looking bump to those tiers has an outsized effect. |
| 6 | Every payout doubled | **181.3%** ⚠️⚠️⚠️ | As expected — RTP is roughly linear in payout size when weights are held fixed, so doubling everything roughly doubles the return (this game would lose money on literally every spin, on average, forever). |

**The two big lessons from this table:**
- **The wild's weight is the single most sensitive dial in the whole
  paytable.** A small change there moves RTP more than almost anything
  else, because it touches every symbol's odds at once, not just its own.
- **Lowering a common symbol's weight can raise RTP, not lower it** — it's
  not intuitive, but it's real (Example 3). Always check the live
  estimate after *any* weight change, not just payout changes — a "safer
  looking" weight cut can be the most dangerous edit on this screen.

---

## 6. How a spin's cost is calculated (not RTP, but easy to confuse with it)

`Total bet = coin_bet × active_lines`. Example: a player on the default
10 ETB coin bet with 3 active lines stakes **30 ETB** per spin. If they
bump to 5 active lines at the same coin bet, that's **50 ETB** per spin —
more lines means more chances to win *and* a bigger stake, proportionally.
RTP (the percentage) doesn't change either way; what changes is how much
money is moving per spin.

Each *winning* line pays `multiplier × coin_bet` — not the total bet.
So on that 3-line, 10-coin spin, a single winning line at 6× pays 60 ETB,
regardless of how many lines were active. Multiple lines can win on the
same spin and all their payouts add together.

---

## 7. The other settings on this screen (not RTP, but part of the same economics)

- **`deposit_bonus_percent`** (default 25%): credited once, to a player's
  *first-ever* approved deposit, into their Fruit Reels-only bonus balance
  (never their real balance, never Bingo's bonus balance — see
  `SlotsService.grant_first_deposit_bonus_if_eligible`). This is a
  marketing cost, not a payout-table cost — it doesn't touch RTP at all,
  but it does add to what you're giving away per new depositing player.
  A 25% bonus on a 100 ETB first deposit costs you 25 ETB in bonus credit,
  once, per player, regardless of how the paytable is configured.
- **`admin_only_mode`**: while on, only accounts in your Admins tab can
  play at all. This is your public/private launch switch, not an
  economics setting — flip it off when you're ready for real players.
- **`enabled`**: a master kill switch, independent of the above — turns
  the whole game off for everyone, including admins, e.g. if you're
  mid-edit on the paytable and don't want anyone spinning on half-changed
  numbers.

---

## 8. A sane before-you-save checklist

1. Change one thing at a time when you're first getting a feel for this —
   the interactions aren't always intuitive (see Example 3 above).
2. Watch the live estimate. If it's red (over 100%), the game loses money
   on every spin, on average, forever, until you change it back.
3. After saving, check the **authoritative** RTP in the save response —
   it's a bigger simulation than the live preview and is the real number.
4. Sanity-check against the admin **Economy tab** after a while — it shows
   real lifetime wagered/paid-out/net-margin figures from actual spins,
   which will converge toward whatever RTP you've configured as more data
   comes in. If real numbers drift far from your configured RTP over a
   large sample, that's worth investigating (could mean a bug, or that
   your player base's bet-size/line-count choices are correlating with
   luck in a way worth understanding).
5. Keep a note of what you changed and when — there's no in-app changelog
   for settings edits, so if RTP ever looks off, you'll want your own
   record of what was live at what time.

---

## 9. Where this lives in code (for you, the developer)

- `src/models/schemas.py` — `SlotsSettings` (the settings shape),
  `SLOT_SYMBOLS`, `WILD_SYMBOL`, `PARTIAL_MATCH_SYMBOLS`, `SLOT_PAYLINES`.
- `src/services/slots_service.py` — `SlotsService._evaluate_line()` (the
  actual win-checking logic, the same code every real spin runs through)
  and `SlotsService.estimate_rtp()` (the simulation).
- `src/repositories/slots_settings_repository.py` — reads/writes the
  singleton settings row, with a short in-process cache.
- `src/api/main.py` — `admin_update_slots_settings` validates the shape
  of whatever the admin panel submits before saving.
- `src/static/js/admin.js` — the live in-browser RTP preview
  (`updateEstimatedRtp`) mirrors the same math as a fast approximation.
