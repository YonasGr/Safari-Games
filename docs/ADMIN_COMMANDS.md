# Admin bot commands

Send these to the bot in a **private chat**. `/cheatsheet` shows the short list inside Telegram.
★ = super admin only. Anything marked "asks to confirm" does nothing until you tap ✅.

## Daily routine

| Command | What it does | Use it when |
|---|---|---|
| `/pending` | Lists waiting deposits and withdrawals with Approve/Reject buttons | Processing money requests |
| `/stats` | Rooms, players in round, pending work | Morning check |
| `/economy` | Deposits, withdrawals, margin, wallet totals | Daily or weekly review |
| `/referrals` | Top 10 inviters | Checking a referral push |
| `/games` | Last 8 rounds with their room ids | Before terminating a round |
| `/find Abebe` or `/find 0911223344` | Player ids, phone and balances | A player asks for help |

## Deposits and payment methods

| Command | Use it when |
|---|---|
| `/deposits off` / `/deposits on` | The payment account has a problem / is fixed |
| `/payments` | See each method, its key and account |
| `/payoff <key>` / `/payon <key>` | One method is down / back |

## Players and games

| Command | Example | Use it when |
|---|---|---|
| `/ban` ★ (confirm) | `/ban tg_123 fake receipts` | Fraud or abuse |
| `/unban` ★ | `/unban tg_123` | The issue is resolved |
| `/terminate` ★ (confirm) | `/terminate <room_id> stuck round` | A round is stuck. Stakes are refunded. Players' screens may need a reload |
| `/bots` ★ | `/bots real_10 off` | Turn house bots on or off for a room |

## Settings

| Command | Example | Use it when |
|---|---|---|
| `/settings` | | See every setting name and value |
| `/set` ★ (confirm) | `/set min_deposit 100` | Change limits, stakes, timers, support contact |
| `/game` | `/game keno` | See settings for slots, keno or aviator |
| `/gameset` ★ (confirm) | `/gameset aviator max_bet 500` | Change one game setting |
| `/preset` ★ (confirm) | `/preset slots <name>` | Apply a preset (names as shown in the dashboard) |

## Broadcasts

| Command | Use it when |
|---|---|
| `/broadcast News \| Play \| https://…` | A one-off announcement, optionally with up to 3 buttons. Reply to a photo to attach it |
| `/broadcaststatus` | See progress |
| `/stopbroadcast` | Something is wrong with the message being sent |

Only one broadcast sends at a time.

## Winner announcements

```
/addwinnerlist
Yonas Girma 5000 ETB +2519******89
Sara Bekele 1200 ETB 0912345678
```

Full phone numbers are masked automatically. If one line is wrong, nothing is queued. Duplicates already waiting are skipped.

| Command | Use it when |
|---|---|
| `/winnerqueue` | See who is waiting |
| `/winnerinterval 15` | Post more or less often |
| `/pausewinners` / `/resumewinners` | Hold the queue during an important announcement |
| `/clearwinners` | The list was wrong. Removes everyone still waiting |

## Deposit bonus

Turning it on is not enough: the bonus starts when you **post** it.

```
/bonus on                                        ★
/bonus set min=200 value=10 type=percent cap=500 ★
/bonus message ዛሬ ብቻ!                            ★
/bonus                  (check status and preview)
/bonus post             (confirm)                ★
/bonus off              (stops immediately)      ★
```

`set` names: `min`, `value`, `type` (fixed/percent), `cap` (0 = none), `wallet` (main/bonus), `once` (on/off).
Changes to a live bonus apply only after you post again. `/bonus message clear` removes your own message.

## Referral promotion

While live it **replaces** the normal referral bonus and its per-player limit. Only friends who join after you post count.

```
/refpromo on                                             ★
/refpromo set amount=50 deposit=100 cap=10 budget=5000   ★
/refpromo message እስከ እሁድ ብቻ!                              ★
/refpromo               (picture, status and preview)
/refpromo post          (confirm)                        ★
/refpromo off                                            ★
```

| Name | Meaning |
|---|---|
| `amount` | ETB the inviter gets per friend |
| `deposit` | Friend must deposit at least this first (0 = registering is enough) |
| `cap` | Most friends paid per inviter (0 = no limit) |
| `budget` | Total the promotion may pay out (0 = no limit) |
| `wallet` | `main` (real-money rooms) or `bonus` (bonus room) |

**Picture:** send a photo with the caption `/refimage`, or reply to a photo with `/refimage`. `/refimage default` restores the built-in one.

Fake-account protection: with real money, set `deposit` above 0 and set a `budget`. When the cap or budget is used up, new registrations get the normal referral bonus. If `deposit` is set and the promotion ends before the friend deposits, nothing is paid.

## Dashboard only

These stay in the dashboard because it has two-factor login: editing balances, changing payment account numbers, and adding, removing or promoting admins.
