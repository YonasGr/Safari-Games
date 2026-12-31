"""Admin "cheat sheet" commands. Each one calls the same function the web
dashboard uses, so validation and side effects cannot drift apart.

Deliberately dashboard-only (the dashboard has 2FA, a Telegram chat does
not): balance edits, payment account numbers and admin management."""
import io
import logging
import secrets

from fastapi import HTTPException
from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import CallbackQueryHandler, CommandHandler, MessageHandler, filters

from src.api.routers import admin as api
from src.services.promo_service import PromoService

logger = logging.getLogger(__name__)

CHEATSHEET = """📒 Admin cheat sheet  (★ = super admin only)

OVERVIEW
/stats  /economy  /referrals
/pending - approve or reject deposits and withdrawals
/games - recent rounds
/find <name or phone>

MONEY IN
/deposits on|off
/payments   /payon <key>   /payoff <key>

PLAYERS AND GAMES
/ban <player_id> <reason> ★   /unban <player_id> ★
/terminate <room_id> <reason> ★
/bots <real_10|real_50|bonus> on|off ★

SETTINGS
/settings
/set <setting> <value> ★
/game <slots|keno|aviator>
/gameset <game> <setting> <value> ★
/preset <game> <name> ★

BROADCASTS
/broadcast <text>   /broadcaststatus   /stopbroadcast

WINNERS
/addwinnerlist   /winnerqueue   /clearwinners
/pausewinners   /resumewinners
/winnerinterval <minutes>

DEPOSIT BONUS
/bonus   /bonus on|off ★   /bonus set min=100 value=50 ★
/bonus message <text> ★   /bonus post ★

REFERRAL PROMOTION
/refpromo   /refpromo on|off ★   /refpromo set amount=50 ★
/refpromo message <text> ★   /refpromo post ★
/refimage (as a photo caption) ★   /refimage default ★

Full guide: docs/ADMIN_COMMANDS.md"""

BONUS_KEYS = {"min": "bonus_min_deposit", "value": "bonus_value", "type": "bonus_type",
              "cap": "bonus_cap", "wallet": "bonus_wallet", "once": "bonus_once_per_player"}
REF_KEYS = {"amount": "ref_amount", "deposit": "ref_min_deposit", "cap": "ref_cap",
            "budget": "ref_budget", "wallet": "ref_wallet"}


def parse_value(raw: str, current):
    """Converts typed text to the type the setting already has."""
    if isinstance(current, bool):
        if raw.lower() not in ("on", "off"):
            raise ValueError("use on or off")
        return raw.lower() == "on"
    if isinstance(current, (int, float)):
        number = type(current)(raw)
        if not 0 <= number <= 1_000_000_000:
            raise ValueError("number is out of range")
        return number
    if isinstance(current, str):
        return raw
    raise ValueError("this setting can only be changed in the dashboard")


def parse_pairs(args: list, keys: dict) -> dict:
    fields = {}
    for arg in args:
        name, sep, value = arg.partition("=")
        if not sep or name not in keys:
            raise ValueError(f"use name=value with: {', '.join(keys)}")
        fields[keys[name]] = value.lower() == "on" if name == "once" else value
    if not fields:
        raise ValueError(f"nothing to set. Names: {', '.join(keys)}")
    return fields


class AdminCommands:
    def __init__(self, is_admin, admin_service):
        self._is_admin = is_admin
        self.admins = admin_service
        self.promos = PromoService()

    def register(self, app) -> None:
        """Must run before the bot's catch-all photo and button handlers."""
        for name in ("cheatsheet", "stats", "economy", "referrals", "games", "find", "deposits",
                     "payments", "payon", "payoff", "ban", "unban", "terminate", "bots", "settings",
                     "set", "game", "gameset", "preset", "broadcaststatus", "stopbroadcast",
                     "winnerinterval", "bonus", "refpromo", "refimage"):
            app.add_handler(CommandHandler(name, self._guard(getattr(self, f"cmd_{name}"))))
        app.add_handler(MessageHandler(
            filters.PHOTO & filters.CaptionRegex(r"^/refimage"), self._guard(self.cmd_refimage)))
        app.add_handler(CallbackQueryHandler(self.on_confirm, pattern=r"^adm:"))

    def _guard(self, handler):
        async def run(update, context):
            message, user = update.effective_message, update.effective_user
            if not user or not await self._is_admin(user.id):
                await message.reply_text("⛔ This command is only available to admins.")
                return
            if update.effective_chat.type != "private":
                await message.reply_text("🔒 Send admin commands to me in a private chat.")
                return
            parts = (message.text or message.caption or "").split()
            try:
                await handler(update, context, str(user.id), parts[1:])
            except HTTPException as exc:
                await message.reply_text(f"⚠️ {exc.detail}")
            except ValueError as exc:
                await message.reply_text(f"⚠️ {exc}")
            except Exception:  # noqa: BLE001
                logger.exception("Admin command failed: %s", message.text)
                await message.reply_text("❌ Something went wrong. Check the logs or the dashboard.")
        return run

    async def _super(self, admin_id: str) -> None:
        if not await self.admins.is_super_admin(admin_id):
            raise ValueError("Only a super admin can do this.")

    async def _confirm(self, update, context, admin_id, question, action):
        """Asks for a button tap before anything hard to undo."""
        token = secrets.token_hex(8)
        context.user_data["adm"] = (token, question, action)
        await update.effective_message.reply_text(question, reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ Confirm", callback_data=f"adm:{token}"),
            InlineKeyboardButton("✖️ Cancel", callback_data="adm:no"),
        ]]))

    async def on_confirm(self, update, context):
        query = update.callback_query
        await query.answer()
        pending = context.user_data.pop("adm", None)
        if query.data == "adm:no":
            await query.edit_message_text("Cancelled.")
            return
        if not pending or query.data != f"adm:{pending[0]}" or not await self._is_admin(query.from_user.id):
            await query.edit_message_text("That request expired. Send the command again.")
            return
        _, question, action = pending
        try:
            result = await action()
            logger.warning("Admin %s confirmed: %s", query.from_user.id, question)
            await query.edit_message_text(f"✅ {result}")
        except HTTPException as exc:
            await query.edit_message_text(f"⚠️ {exc.detail}")
        except ValueError as exc:
            await query.edit_message_text(f"⚠️ {exc}")
        except Exception:  # noqa: BLE001
            logger.exception("Confirmed admin action failed")
            await query.edit_message_text("❌ Something went wrong. Check the logs.")

    @staticmethod
    async def _reply(update, lines):
        await update.effective_message.reply_text("\n".join(lines)[:4000] or "Nothing to show.")

    # -- overview -----------------------------------------------------
    async def cmd_cheatsheet(self, update, context, admin_id, args):
        await update.effective_message.reply_text(CHEATSHEET)

    async def cmd_stats(self, update, context, admin_id, args):
        report = await api.admin_report(admin_id=admin_id)
        lines = ["📊 Stats"]
        for key, value in report.items():
            if isinstance(value, (int, float, str)):
                lines.append(f"{key.replace('_', ' ')}: {value}")
            elif key == "tracks":
                lines += [f"{t}: {v['room_state']}, {v['players_in_round']} players, pool {v['prize_pool']}"
                          for t, v in value.items()]
        await self._reply(update, lines)

    async def cmd_economy(self, update, context, admin_id, args):
        summary = (await api.admin_economy_summary(admin_id=admin_id))["summary"]
        await self._reply(update, ["💰 Economy"] + [f"{k.replace('_', ' ')}: {v:,}" for k, v in summary.items()])

    async def cmd_referrals(self, update, context, admin_id, args):
        data = await api.admin_list_referrals(admin_id=admin_id)
        top = sorted(data["referrals"], key=lambda r: len(r["referred_users"]), reverse=True)[:10]
        await self._reply(update, [f"🤝 {data['total_referrers']} referrers, {data['total_referred_users']} invited"]
                          + [f"{r['referrer_name']}: {len(r['referred_users'])}" for r in top])

    async def cmd_games(self, update, context, admin_id, args):
        games = (await api.admin_list_games(limit=8, state=None, admin_id=admin_id))["games"]
        await self._reply(update, [f"{g['state']} | {g['variant']} | {g['players_count']} players | "
                                   f"pool {g['prize_pool']}\n{g['id']}" for g in games])

    async def cmd_find(self, update, context, admin_id, args):
        if not args:
            raise ValueError("Usage: /find <name or phone>")
        users = (await api.admin_list_users(limit=10, search=" ".join(args), admin_id=admin_id))["users"][:8]
        await self._reply(update, [
            f"{u['display_name']} {'🚫' if u['is_banned'] else ''}\n{u['id']} | {u['phone_number'] or 'no phone'}\n"
            f"main {u['balance']:,} (won {u['won_balance']:,}) | bonus {u['bonus_balance']:,}" for u in users
        ] or ["No player found."])

    # -- money in -----------------------------------------------------
    async def cmd_deposits(self, update, context, admin_id, args):
        if args not in (["on"], ["off"]):
            raise ValueError("Usage: /deposits on|off")
        result = await api.admin_toggle_deposits(payload={"enabled": args == ["on"]}, requester=admin_id)
        logger.warning("Admin %s set deposits %s", admin_id, args[0])
        await self._reply(update, [f"Deposits are now {'ON' if result['deposits_enabled'] else 'OFF'}."])

    async def cmd_payments(self, update, context, admin_id, args):
        methods = await self.admins.list_payment_methods()
        await self._reply(update, [f"{'🟢' if m.active else '🔴'} {m.key}: {m.name}, {m.account_info}" for m in methods])

    async def cmd_payon(self, update, context, admin_id, args):
        await self._set_payment(update, admin_id, args, True)

    async def cmd_payoff(self, update, context, admin_id, args):
        await self._set_payment(update, admin_id, args, False)

    async def _set_payment(self, update, admin_id, args, active):
        method = await self.admins.payments.get_by_key(args[0]) if args else None
        if not method:
            raise ValueError("Unknown key. See /payments")
        await self.admins.payments.update(method.id, {"active": active})
        logger.warning("Admin %s set payment method %s active=%s", admin_id, method.key, active)
        await self._reply(update, [f"{method.name} is now {'ON' if active else 'OFF'}."])

    # -- players and games --------------------------------------------
    async def cmd_ban(self, update, context, admin_id, args):
        await self._super(admin_id)
        if not args:
            raise ValueError("Usage: /ban <player_id> <reason>")
        player_id, reason = args[0], " ".join(args[1:])

        async def run():
            await api.admin_ban_user(player_id, payload={"reason": reason}, requester=admin_id)
            return f"Banned {player_id}."
        await self._confirm(update, context, admin_id, f"Ban {player_id}?", run)

    async def cmd_unban(self, update, context, admin_id, args):
        await self._super(admin_id)
        if not args:
            raise ValueError("Usage: /unban <player_id>")
        await api.admin_unban_user(args[0], requester=admin_id)
        await self._reply(update, [f"Unbanned {args[0]}."])

    async def cmd_terminate(self, update, context, admin_id, args):
        await self._super(admin_id)
        if not args:
            raise ValueError("Usage: /terminate <room_id> <reason>")
        room_id, reason = args[0], " ".join(args[1:])

        async def run():
            await api.admin_terminate_game(room_id, payload={"reason": reason}, requester=admin_id)
            return "Round ended and stakes refunded."
        await self._confirm(update, context, admin_id, f"End round {room_id} and refund stakes?", run)

    async def cmd_bots(self, update, context, admin_id, args):
        await self._super(admin_id)
        if len(args) != 2 or args[1] not in ("on", "off"):
            raise ValueError("Usage: /bots <real_10|real_50|bonus> on|off")
        await api.admin_toggle_bot_system(payload={"track": args[0], "enabled": args[1] == "on"}, requester=admin_id)
        logger.warning("Admin %s set bots %s %s", admin_id, args[0], args[1])
        await self._reply(update, [f"Bots for {args[0]}: {args[1].upper()}."])

    # -- settings -----------------------------------------------------
    async def cmd_settings(self, update, context, admin_id, args):
        data = await api.admin_get_settings(admin_id=admin_id)
        await self._reply(update, ["⚙️ Settings"] + [f"{k}: {v}" for k, v in data.items() if k not in ("id", "updated_at")])

    async def cmd_set(self, update, context, admin_id, args):
        await self._super(admin_id)
        current = await api.admin_get_settings(admin_id=admin_id)
        if len(args) < 2 or args[0] not in current:
            raise ValueError("Usage: /set <setting> <value>. Names are listed by /settings")
        key, value = args[0], parse_value(" ".join(args[1:]), current[args[0]])

        async def run():
            updated = await api.admin_update_settings(payload={key: value}, requester=admin_id)
            if updated[key] != value:
                raise ValueError(f"{key} cannot be changed here.")
            return f"{key} = {updated[key]}"
        await self._confirm(update, context, admin_id, f"Change {key}: {current[key]} → {value}?", run)

    @staticmethod
    def _game(args):
        if not args or args[0] not in ("slots", "keno", "aviator"):
            raise ValueError("Choose a game: slots, keno or aviator")
        return args[0]

    async def cmd_game(self, update, context, admin_id, args):
        game = self._game(args)
        data = await getattr(api, f"admin_get_{game}_settings")(admin_id=admin_id)
        await self._reply(update, [f"🎮 {game}"] + [
            f"{k}: {v}" for k, v in data.items() if isinstance(v, (bool, int, float, str)) and k not in ("id", "updated_at")])

    async def cmd_gameset(self, update, context, admin_id, args):
        await self._super(admin_id)
        game = self._game(args)
        current = await getattr(api, f"admin_get_{game}_settings")(admin_id=admin_id)
        if len(args) != 3 or args[1] not in current:
            raise ValueError(f"Usage: /gameset {game} <setting> <value>. Names are listed by /game {game}")
        key, value = args[1], parse_value(args[2], current[args[1]])

        async def run():
            updated = await getattr(api, f"admin_update_{game}_settings")(payload={key: value}, requester=admin_id)
            return f"{game} {key} = {updated.get(key, value)}"
        await self._confirm(update, context, admin_id, f"Change {game} {key}: {current[key]} → {value}?", run)

    async def cmd_preset(self, update, context, admin_id, args):
        await self._super(admin_id)
        game = self._game(args)
        if len(args) != 2:
            raise ValueError(f"Usage: /preset {game} <name>")

        async def run():
            await getattr(api, f"admin_apply_{game}_preset")(payload={"preset": args[1]}, requester=admin_id)
            return f"{game} preset '{args[1]}' applied."
        await self._confirm(update, context, admin_id, f"Apply the '{args[1]}' preset to {game}?", run)

    # -- broadcasts and winners ---------------------------------------
    async def cmd_broadcaststatus(self, update, context, admin_id, args):
        status = await api.admin_broadcast_status(admin_id=admin_id)
        await self._reply(update, [f"{k.replace('_', ' ')}: {v}" for k, v in status.items()])

    async def cmd_stopbroadcast(self, update, context, admin_id, args):
        await api.admin_cancel_broadcast(admin_id=admin_id)
        logger.warning("Admin %s stopped the broadcast", admin_id)
        await self._reply(update, ["Stop requested."])

    async def cmd_winnerinterval(self, update, context, admin_id, args):
        if len(args) != 1:
            raise ValueError("Usage: /winnerinterval <minutes>")
        s = await self.promos.update_settings({"winner_interval_minutes": args[0]})
        await self._reply(update, [f"Winners now post every {s['winner_interval_minutes']} minute(s)."])

    # -- promotions ---------------------------------------------------
    async def cmd_bonus(self, update, context, admin_id, args):
        await self._promotion(update, context, admin_id, args, "bonus", BONUS_KEYS)

    async def cmd_refpromo(self, update, context, admin_id, args):
        await self._promotion(update, context, admin_id, args, "ref", REF_KEYS)

    async def _promotion(self, update, context, admin_id, args, prefix, keys):
        message = update.effective_message
        action = args[0].lower() if args else "status"
        if action != "status":
            await self._super(admin_id)
        if action in ("on", "off"):
            await self.promos.update_settings({f"{prefix}_enabled": action == "on"})
        elif action == "set":
            await self.promos.update_settings(parse_pairs(args[1:], keys))
        elif action == "message":
            # Keep the admin's line breaks; "clear" removes the message.
            words = message.text.split(maxsplit=2)
            text = words[2] if len(words) > 2 else ""
            if not text:
                raise ValueError("Write the message after the command, or 'clear'")
            await self.promos.update_settings({f"{prefix}_custom_message": "" if text == "clear" else text})
        elif action not in ("status", "post"):
            raise ValueError("Use: on, off, set, message or post")
        logger.warning("Admin %s ran %s %s", admin_id, prefix, args)

        s = await self.promos.repo.get_settings()
        live = s["bonus_enabled" if prefix == "bonus" else "ref_enabled"] and s[
            "live_campaign_id" if prefix == "bonus" else "ref_campaign_id"]
        state = "LIVE" if live else ("on, not posted yet" if s[f"{prefix}_enabled"] else "off")
        preview = self.promos.announcement(s) if prefix == "bonus" else self.promos.referral_announcement(s)
        values = " ".join(f"{name}={s[key]}" for name, key in keys.items())
        summary = f"Status: {state}\n{values}\n\n— Saved announcement —\n{preview}"

        if action == "post":
            async def run():
                if prefix == "bonus":
                    payload = (await self.promos.prepare_offer_post(), None)
                else:
                    payload = await self.promos.prepare_referral_post()
                context.application.create_task(self.promos.send_announcement(*payload))
                return "Live, and being sent to all players."
            await self._confirm(update, context, admin_id, f"Send this to ALL players?\n{values}\n\n{preview}", run)
            return
        if prefix == "ref" and action == "status":
            photo = await self.promos.referral_photo()
            await message.reply_photo(io.BytesIO(photo.content))
        await message.reply_text(summary[:4000])

    async def cmd_refimage(self, update, context, admin_id, args):
        await self._super(admin_id)
        message = update.effective_message
        if args == ["default"]:
            await self.promos.repo.reset_image()
            await self._reply(update, ["Default picture restored."])
            return
        source = message.photo or (message.reply_to_message and message.reply_to_message.photo)
        if not source:
            raise ValueError("Send a photo with the caption /refimage, or reply to a photo with /refimage")
        file = await source[-1].get_file()
        await self.promos.set_referral_image(bytes(await file.download_as_bytearray()))
        await self._reply(update, ["Picture saved. Check it with /refpromo, then /refpromo post."])
