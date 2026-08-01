# Fruit Reels — Cleaning Up Test Play Before Launch

You tested Fruit Reels with your real admin account before opening it to
players. That test activity is currently sitting in your database as if
it were real play: real `wallets.balance` was actually debited/credited,
and rows exist in `slot_spins` and `transactions`. This doc walks through
exactly what to check and clean up before you flip `admin_only_mode` off.

**Important timing note:** as long as Fruit Reels is still in
`admin_only_mode = true` (the default, and presumably still true right
now), *nothing* in `slot_spins` or the `slots_*` transaction types can
possibly belong to a real player — access is blocked for everyone except
accounts in your Admins tab. That means it's currently safe to wipe this
data wholesale without needing to distinguish "test" rows from "real"
rows — there's no such thing as a real row yet. Do this cleanup **before**
you make the game public, not after.

---

## Step 1 — Look before you touch anything

Run this first. It's 100% read-only and shows you exactly what's there:

```sql
-- Every slots-related transaction, grouped by player
SELECT player_id, type, COUNT(*) AS count, SUM(amount) AS total_amount
FROM transactions
WHERE type IN ('slots_stake', 'slots_payout', 'slots_first_deposit_bonus')
GROUP BY player_id, type
ORDER BY player_id, type;

-- Every spin ever logged
SELECT COUNT(*) AS total_spins, SUM(bet_amount) AS total_wagered, SUM(payout_amount) AS total_paid_out
FROM slot_spins;

-- Current wallet state for anyone who has slots activity
SELECT w.player_id, w.balance, w.won_balance, w.lifetime_deposited,
       sw.bonus_balance AS slots_bonus_balance
FROM wallets w
LEFT JOIN slots_wallets sw ON sw.player_id = w.player_id
WHERE w.player_id IN (
    SELECT DISTINCT player_id FROM transactions
    WHERE type IN ('slots_stake', 'slots_payout', 'slots_first_deposit_bonus')
);
```

This tells you exactly who (which admin account(s)) tested, how many ETB
moved, and what their wallet currently shows. Sanity-check the numbers
match what you remember before moving on.

---

## Step 2 — Reset the affected wallet(s)

The `slots_stake`/`slots_payout` transactions already changed
`wallets.balance` and `wallets.won_balance` for real. The net effect
should cancel out to zero if you never actually deposited (spent your
existing balance, some came back as payouts, some didn't) — but the only
way to be sure your wallet is back to a clean state is to explicitly set
it back to what it should be, not assume the net-sum is zero.

```sql
-- Replace 'tg_XXXXXXXXX' with your actual player_id from Step 1,
-- and 0 with whatever your balance genuinely should be right now
-- (probably 0, if you never made a real deposit before testing).
UPDATE wallets
SET balance = 0, won_balance = 0
WHERE player_id = 'tg_XXXXXXXXX';

-- Clear out any Fruit Reels bonus balance too - the first-deposit bonus
-- should not have fired from test play, but check Step 1's output to
-- confirm, and zero it out either way before launch.
UPDATE slots_wallets
SET bonus_balance = 0, lifetime_bonus_granted = 0
WHERE player_id = 'tg_XXXXXXXXX';
```

If more than one admin account tested, repeat for each `player_id` Step 1
showed you.

---

## Step 3 — Wipe the test audit trail

Once wallets are reset, delete the test data itself so your "lifetime"
stats (admin dashboard, Economy tab) start from a genuine zero when real
players begin:

```sql
-- Every spin ever logged - safe to wipe entirely pre-launch (see note above)
DELETE FROM slot_spins;

-- The corresponding transaction ledger entries
DELETE FROM transactions
WHERE type IN ('slots_stake', 'slots_payout', 'slots_first_deposit_bonus');
```

`slot_spins` is purely an audit/history table — nothing else in the game
reads from it to make decisions (wins/payouts are already resolved and
paid the instant a spin happens; this table only feeds history views and
dashboard stats). Wiping it is safe and has zero effect on how the game
behaves going forward.

---

## Step 4 — Verify

Re-run Step 1's three queries. You should see:
- Zero rows for the transactions query
- `total_spins = 0` for the spins summary
- Your wallet's `balance`/`won_balance`/`slots_bonus_balance` all showing
  whatever clean values you set in Step 2

Then check the admin panel itself — Dashboard's Fruit Reels card and the
Economy tab's Fruit Reels section should both show all-zero lifetime
figures, ready for real data.

---

## Why this doesn't affect RTP

Worth being explicit about this, since it's the thing you were actually
worried about: **RTP is a property of the paytable configuration
(`symbol_weights` + `payouts`), not of accumulated play history.** Your
test spins didn't change the odds or payout table at all — they're
completely independent settings. Wiping `slot_spins` doesn't "fix" RTP
because RTP was never affected by that data in the first place; it just
resets your *lifetime stats display* (Economy tab, Dashboard) back to a
clean slate, so those numbers reflect real players from day one instead
of being permanently skewed by a handful of admin test spins mixed in
with real ones. The one thing that genuinely could have been affected is
your **real wallet balance** (actual money moved) and your **bonus
balance** (Step 2 above) — that's the part that needed a real fix, not
just a display reset.
