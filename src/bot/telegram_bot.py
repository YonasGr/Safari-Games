"""
Safric Bingo Telegram Bot.

Handles registration (phone + payment name), the wallet (balance, top-up
with screenshot -> admin approval, one-time free credit), and launching the
live global game (the HTML5 Mini App at `/app`). Gameplay itself happens in
the Mini App, which talks to the same Firestore data via the FastAPI
backend (`src/api/main.py`).
"""
import asyncio
import logging

from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    MenuButtonWebApp,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
    Update,
    WebAppInfo,
)
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from src.core.config import settings
from src.models.schemas import Player
from src.repositories import PlayerRepository
from src.services.admin_service import AdminService
from src.services.wallet_service import InvalidAmountError, TransactionNotFoundError, WalletService

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)


class EthioBingoBot:
    """Main Telegram Bot class."""

    def __init__(self):
        self.app: Application | None = None
        self._players: PlayerRepository | None = None
        self._wallets: WalletService | None = None
        self._admin_service: AdminService | None = None

    @property
    def players(self) -> PlayerRepository:
        # Created lazily so importing this module never requires live
        # Firestore credentials (useful for tests/tooling).
        if self._players is None:
            self._players = PlayerRepository()
        return self._players

    @property
    def wallets(self) -> WalletService:
        if self._wallets is None:
            self._wallets = WalletService()
        return self._wallets

    @property
    def admin_service(self) -> AdminService:
        if self._admin_service is None:
            self._admin_service = AdminService()
        return self._admin_service

    def setup(self):
        """Build the bot application and register handlers."""
        # PTB Updater has compatibility issues on Python 3.14, so we build the
        # Application without an Updater and run a small async polling loop.
        self.app = Application.builder().token(settings.telegram_bot_token).updater(None).build()

        self.app.add_handler(CommandHandler("start", self.start_command))
        self.app.add_handler(CommandHandler("help", self.help_command))
        self.app.add_handler(CommandHandler("play", self.play_command))
        self.app.add_handler(CommandHandler("balance", self.balance_command))
        self.app.add_handler(CommandHandler("topup", self.topup_command))
        self.app.add_handler(CommandHandler("pending", self.pending_command))
        self.app.add_handler(CommandHandler("report", self.report_command))
        self.app.add_handler(CommandHandler("admin", self.admin_command))

        self.app.add_handler(MessageHandler(filters.CONTACT, self.contact_received))
        self.app.add_handler(MessageHandler(filters.PHOTO, self.photo_received))
        self.app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, self.text_received))

        self.app.add_handler(CallbackQueryHandler(self.button_callback))

    def _game_url(self) -> str:
        base = (settings.public_base_url or "").rstrip("/")
        return f"{base}/app"

    def _admin_url(self) -> str:
        base = (settings.public_base_url or "").rstrip("/")
        return f"{base}/admin"

    async def _is_admin(self, user_id: int) -> bool:
        if user_id in settings.admin_ids:
            return True  # legacy env-based admins
        return await self.admin_service.is_admin(str(user_id))

    @staticmethod
    def _user_and_message(update):
        """`update` is a real `Update` when called from a CommandHandler,
        but a `CallbackQuery` when reused from a button tap - normalize
        both to (user, message) so handler bodies don't need to care."""
        if hasattr(update, "effective_user"):
            return update.effective_user, update.message
        return update.from_user, update.message

    # ------------------------------------------------------------------
    # Registration: contact -> payment name -> free credit
    # ------------------------------------------------------------------

    async def start_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        user = update.effective_user
        player = await self.players.get_or_create(
            telegram_id=str(user.id),
            display_name=user.full_name or user.username or f"Player{user.id}",
        )
        await self._continue_registration_or_greet(update, player)

    async def _continue_registration_or_greet(self, update: Update, player: Player):
        if player.registration_state == "pending_contact":
            keyboard = ReplyKeyboardMarkup(
                [[KeyboardButton("📱 Share my contact", request_contact=True)]],
                resize_keyboard=True,
                one_time_keyboard=True,
            )
            await update.message.reply_text(
                "🎉 *Welcome to Safric Bingo!*\n\n"
                "Before you can play, please share your contact info - it's used "
                "to confirm your identity for payments and support.",
                parse_mode="Markdown",
                reply_markup=keyboard,
            )
        elif player.registration_state == "pending_name":
            await update.message.reply_text(
                "✅ Got it. Now, what is your *full name*? This is the name we'll "
                "match against your payment confirmations when you top up.",
                parse_mode="Markdown",
                reply_markup=ReplyKeyboardRemove(),
            )
        else:
            await self._send_main_menu(update, player)

    async def _send_main_menu(self, update: Update, player: Player):
        wallet = await self.wallets.get_or_create_wallet(player.id)
        bonus_line = f"\n🎁 Bonus (playable only): *{wallet.bonus_balance} ETB*" if wallet.bonus_balance else ""
        text = (
            f"👋 Welcome back, *{player.payment_name or player.display_name}*!\n\n"
            f"💰 Balance: *{wallet.balance} ETB*{bonus_line}\n"
            f"🎯 Each round costs *{settings.game_stake_amount} ETB* to join.\n\n"
            "Deposits and withdrawals are handled inside the game (tap Play Now). "
            "Pick an option below:"
        )
        keyboard = [
            [InlineKeyboardButton("🎮 Play Now", callback_data="play_now")],
            [InlineKeyboardButton("💳 Deposit", callback_data="topup"), InlineKeyboardButton("💰 Balance", callback_data="balance")],
            [InlineKeyboardButton("❓ Help", callback_data="help")],
        ]
        await update.message.reply_text(
            text, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(keyboard)
        )

    async def contact_received(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        user = update.effective_user
        contact = update.message.contact
        if not contact or str(contact.user_id) != str(user.id):
            await update.message.reply_text("⚠️ Please share *your own* contact using the button.", parse_mode="Markdown")
            return

        player = await self.players.get_or_create(telegram_id=str(user.id), display_name=user.full_name or f"Player{user.id}")
        await self.players.set_contact(player.id, contact.phone_number)
        await update.message.reply_text(
            "✅ Thanks! Now, what is your *full name*? We'll use this to confirm your "
            "payment screenshots when you top up.",
            parse_mode="Markdown",
            reply_markup=ReplyKeyboardRemove(),
        )

    async def text_received(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Routes free-text input depending on what we're waiting on: the
        player's name during registration, or a custom top-up amount."""
        user = update.effective_user
        player = await self.players.get_by_telegram_id(str(user.id))
        if not player:
            await self.start_command(update, context)
            return

        # Step: waiting for full name to finish registration.
        if player.registration_state == "pending_name":
            name = update.message.text.strip()
            if len(name) < 2:
                await update.message.reply_text("Please send your full name (at least 2 characters).")
                return
            await self.players.set_payment_name(player.id, name)
            grant = await self.wallets.grant_free_credit_if_eligible(player.id)
            msg = f"🎉 All set, *{name}*! You're registered."
            if grant:
                msg += (
                    f"\n\n🎁 We've added a *{grant.amount} ETB* bonus to your wallet so you can try the game - "
                    f"good for {grant.amount // settings.game_stake_amount} round(s). Bonus funds are playable "
                    "but not withdrawable; deposit real funds to unlock withdrawals."
                )
            await update.message.reply_text(msg, parse_mode="Markdown")
            player = await self.players.get_by_id(player.id)
            await self._send_main_menu(update, player)
            return

        # Step: waiting for a top-up amount (free text - no fixed buttons,
        # so players can deposit any amount within the allowed range).
        if context.user_data.get("topup_state") == "awaiting_amount":
            try:
                amount = int(update.message.text.strip())
                if amount <= 0:
                    raise ValueError
            except ValueError:
                await update.message.reply_text("Please send a valid positive number (ETB).")
                return
            s = await self.admin_service.get_settings()
            if amount < s.min_deposit or amount > s.max_deposit:
                await update.message.reply_text(
                    f"⚠️ Amount must be between {s.min_deposit} and {s.max_deposit} ETB. Please try again."
                )
                return
            context.user_data["topup_amount"] = amount
            context.user_data["topup_state"] = "awaiting_screenshot"
            await update.message.reply_text(
                f"📸 Got it - {amount} ETB via {context.user_data.get('topup_method')}.\n\n"
                "Now send a *screenshot* of your payment confirmation.",
                parse_mode="Markdown",
            )
            return

        # Not expecting text right now.
        if player.registration_state == "complete":
            await self._send_main_menu(update, player)

    # ------------------------------------------------------------------
    # Wallet / top-up
    # ------------------------------------------------------------------

    async def balance_command(self, update, context: ContextTypes.DEFAULT_TYPE):
        user, message = self._user_and_message(update)
        player = await self.players.get_by_telegram_id(str(user.id))
        if not player or player.registration_state != "complete":
            await message.reply_text("Please /start first to register.")
            return
        wallet = await self.wallets.get_or_create_wallet(player.id)
        text = f"💰 Real balance (withdrawable): *{wallet.balance} ETB*"
        if wallet.bonus_balance:
            text += f"\n🎁 Bonus balance (playable only): *{wallet.bonus_balance} ETB*"
        await message.reply_text(text, parse_mode="Markdown")

    async def topup_command(self, update, context: ContextTypes.DEFAULT_TYPE):
        user, message = self._user_and_message(update)
        player = await self.players.get_by_telegram_id(str(user.id))
        if not player or player.registration_state != "complete":
            await message.reply_text("Please /start first to register.")
            return

        methods = await self.admin_service.list_payment_methods(active_only=True)
        methods = [m for m in methods if m.supports_deposit] or None
        if methods:
            keyboard = [[InlineKeyboardButton(m.name, callback_data=f"topup_method_{m.key}")] for m in methods]
        else:
            keyboard = [[InlineKeyboardButton(m, callback_data=f"topup_method_{m}")] for m in settings.payment_method_list]
        s = await self.admin_service.get_settings()
        await message.reply_text(
            f"💳 *Deposit Funds*\n\nMinimum {s.min_deposit} ETB, maximum {s.max_deposit} ETB per deposit.\n\n"
            "Choose a payment method:",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup(keyboard),
        )

    async def photo_received(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if context.user_data.get("topup_state") != "awaiting_screenshot":
            return  # not currently doing a top-up; ignore stray photos

        user = update.effective_user
        player = await self.players.get_by_telegram_id(str(user.id))
        if not player:
            return

        amount = context.user_data.get("topup_amount")
        method = context.user_data.get("topup_method")
        photo = update.message.photo[-1]  # largest size

        try:
            txn = await self.wallets.request_deposit(player.id, amount, method, photo.file_id)
        except InvalidAmountError as e:
            await update.message.reply_text(f"⚠️ {e}")
            return
        context.user_data.pop("topup_state", None)
        context.user_data.pop("topup_amount", None)
        context.user_data.pop("topup_method", None)

        await update.message.reply_text(
            "✅ Your top-up request has been submitted for admin review. "
            "You'll be notified as soon as it's approved."
        )
        # Admin notification is now sent centrally from
        # WalletService.request_deposit (see src/services/notifications.py)
        # - this is the SAME pipeline Mini-App-submitted deposits use, so
        # there's only ever one place that decides how/who gets notified.

    async def _handle_topup_decision(self, query, context, approve: bool):
        admin_user = query.from_user
        if not await self._is_admin(admin_user.id):
            await query.answer("You're not authorized to do this.", show_alert=True)
            return

        txn_id = query.data.split("_", 2)[-1]
        try:
            if approve:
                txn = await self.wallets.approve_topup(txn_id, str(admin_user.id))
                result_text = f"✅ Approved by {admin_user.first_name} - {txn.amount} ETB credited."
            else:
                txn = await self.wallets.reject_topup(txn_id, str(admin_user.id))
                result_text = f"❌ Rejected by {admin_user.first_name}."
        except TransactionNotFoundError:
            await query.answer("Transaction not found.", show_alert=True)
            return

        await query.answer("Done")
        try:
            await query.edit_message_caption(caption=f"{query.message.caption}\n\n{result_text}")
        except Exception:  # noqa: BLE001
            pass

        player = await self.players.get_by_id(txn.player_id)
        if player:
            try:
                if approve:
                    wallet = await self.wallets.get_or_create_wallet(player.id)
                    await context.bot.send_message(
                        chat_id=int(player.telegram_id),
                        text=f"✅ Your top-up of {txn.amount} ETB was approved!\n💰 New balance: {wallet.balance} ETB",
                    )
                else:
                    await context.bot.send_message(
                        chat_id=int(player.telegram_id),
                        text="❌ Your top-up request was rejected. Please contact support or try again with a clear screenshot.",
                    )
            except Exception:  # noqa: BLE001
                logger.exception("Failed to notify player %s of top-up decision", player.telegram_id)

    async def _handle_withdrawal_decision(self, query, context, approve: bool):
        admin_user = query.from_user
        if not await self._is_admin(admin_user.id):
            await query.answer("You're not authorized to do this.", show_alert=True)
            return

        txn_id = query.data.split("_", 2)[-1]
        try:
            if approve:
                txn = await self.wallets.approve_withdrawal(txn_id, str(admin_user.id))
                result_text = f"✅ Marked paid by {admin_user.first_name} - {abs(txn.amount)} ETB sent."
            else:
                txn = await self.wallets.reject_withdrawal(txn_id, str(admin_user.id))
                result_text = f"❌ Rejected & refunded by {admin_user.first_name}."
        except TransactionNotFoundError:
            await query.answer("Transaction not found.", show_alert=True)
            return

        await query.answer("Done")
        try:
            await query.edit_message_text(text=f"{query.message.text}\n\n{result_text}", parse_mode="Markdown")
        except Exception:  # noqa: BLE001
            pass

        player = await self.players.get_by_id(txn.player_id)
        if player:
            try:
                if approve:
                    await context.bot.send_message(
                        chat_id=int(player.telegram_id),
                        text=f"✅ Your withdrawal of {abs(txn.amount)} ETB has been sent to {txn.withdrawal_address}!",
                    )
                else:
                    wallet = await self.wallets.get_or_create_wallet(player.id)
                    await context.bot.send_message(
                        chat_id=int(player.telegram_id),
                        text=(
                            f"❌ Your withdrawal request was rejected and the {abs(txn.amount)} ETB has been "
                            f"refunded.\n💰 Withdrawable balance: {wallet.won_balance} ETB"
                        ),
                    )
            except Exception:  # noqa: BLE001
                logger.exception("Failed to notify player %s of withdrawal decision", player.telegram_id)

    # ------------------------------------------------------------------
    # Play / help
    # ------------------------------------------------------------------

    async def play_command(self, update, context: ContextTypes.DEFAULT_TYPE):
        user, message = self._user_and_message(update)
        player = await self.players.get_by_telegram_id(str(user.id))
        if not player or player.registration_state != "complete":
            await message.reply_text("Please /start first to register.")
            return

        wallet = await self.wallets.get_or_create_wallet(player.id)
        total = wallet.balance + wallet.bonus_balance
        if total < settings.game_stake_amount:
            await message.reply_text(
                f"⚠️ You need at least {settings.game_stake_amount} ETB to join a round "
                f"(your balance: {total} ETB). Use /topup to deposit funds.",
            )
            return

        keyboard = InlineKeyboardMarkup([[
            InlineKeyboardButton("🎮 Open Safric Bingo", web_app=WebAppInfo(url=self._game_url()))
        ]])
        await message.reply_text(
            "🎮 Tap below to open the game. If a round is already running, you'll see it live and can "
            "join the next one; otherwise pick your cartela number to join now!",
            reply_markup=keyboard,
        )

    async def help_command(self, update, context: ContextTypes.DEFAULT_TYPE):
        _, message = self._user_and_message(update)
        help_text = f"""
📖 *Safric Bingo - How to Play*

This is a *live global game* - everyone online plays the same round together.

*Commands:*
• /start - Register / main menu
• /play - Open the game
• /balance - Check your wallet balance
• /topup - Deposit funds (or use the Deposit button in-game)
• /help - Show this help

*How a round works:*
1. Open the game and pick your *cartela number* (1-100) - reserving it is free.
2. A 30-second countdown starts the moment anyone picks a cartela. You don't need to wait for other players - even a single player can start a round, just like a real hall with one caller and any number of cards.
3. When the countdown ends, everyone who reserved a cartela is charged {settings.game_stake_amount} ETB and the round starts.
4. Numbers are called out one by one.
5. *You* mark the numbers on your card yourself - turn on Auto-Bingo in the game to claim automatically the instant you complete a valid pattern, or tap 🎉 BINGO manually.
6. Bingo is any full row, full column, either diagonal through the center, OR all four corners.
7. If your claim is valid, the prize pool is paid to your wallet automatically. Deposits and withdrawals are both available from inside the game.

Good luck! 🍀
"""
        await message.reply_text(help_text, parse_mode="Markdown")

    # ------------------------------------------------------------------
    # Admin
    # ------------------------------------------------------------------

    async def pending_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        user = update.effective_user
        if not await self._is_admin(user.id):
            return
        pending_deposits = await self.wallets.list_pending_topups()
        pending_withdrawals = await self.wallets.list_pending_withdrawals()
        if not pending_deposits and not pending_withdrawals:
            await update.message.reply_text("No pending deposits or withdrawals. ✅")
            return
        for txn in pending_deposits:
            player = await self.players.get_by_id(txn.player_id)
            caption = (
                f"💳 {player.payment_name if player else txn.player_id} - {txn.amount} ETB via {txn.payment_method}\n"
                f"Transaction: `{txn.id}`"
            )
            keyboard = InlineKeyboardMarkup([[
                InlineKeyboardButton("✅ Approve", callback_data=f"topup_approve_{txn.id}"),
                InlineKeyboardButton("❌ Reject", callback_data=f"topup_reject_{txn.id}"),
            ]])
            if txn.screenshot_file_id:
                await update.message.reply_photo(txn.screenshot_file_id, caption=caption, parse_mode="Markdown", reply_markup=keyboard)
            else:
                await update.message.reply_text(caption, parse_mode="Markdown", reply_markup=keyboard)
        for txn in pending_withdrawals:
            player = await self.players.get_by_id(txn.player_id)
            caption = (
                f"🏧 {player.payment_name if player else txn.player_id} - {abs(txn.amount)} ETB via {txn.payment_method}\n"
                f"Legal name: {txn.legal_name}\nSend to: {txn.withdrawal_address}\n"
                f"Transaction: `{txn.id}`"
            )
            keyboard = InlineKeyboardMarkup([[
                InlineKeyboardButton("✅ Mark Paid", callback_data=f"withdrawal_approve_{txn.id}"),
                InlineKeyboardButton("❌ Reject & Refund", callback_data=f"withdrawal_reject_{txn.id}"),
            ]])
            await update.message.reply_text(caption, parse_mode="Markdown", reply_markup=keyboard)

    async def report_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        user = update.effective_user
        if not await self._is_admin(user.id):
            return
        from src.services.room_service import RoomService

        room = await RoomService().get_or_create_waiting_session()
        pending_deposits = await self.wallets.list_pending_topups()
        pending_withdrawals = await self.wallets.list_pending_withdrawals()
        await update.message.reply_text(
            f"📊 *Current session*\n"
            f"State: {room.state}\n"
            f"Players: {len(room.taken_cartelas)}\n"
            f"Prize pool: {room.prize_pool} ETB\n"
            f"Called numbers: {len(room.called_numbers)}\n\n"
            f"⏳ Pending deposits: {len(pending_deposits)}\n"
            f"⏳ Pending withdrawals: {len(pending_withdrawals)}\n"
            f"(use /pending to review)",
            parse_mode="Markdown",
        )

    async def admin_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        user = update.effective_user
        if not await self._is_admin(user.id):
            await update.message.reply_text("You're not authorized to use this.")
            return
        if not settings.public_base_url:
            await update.message.reply_text(
                "⚠️ PUBLIC_BASE_URL isn't configured on the server, so the admin panel link can't be built."
            )
            return
        # IMPORTANT: this must be a `web_app` button (WebAppInfo), not a
        # plain URL/link button - only WebApp buttons get Telegram's
        # signed initData populated, which is what /admin uses to verify
        # who you are. Tapping a plain link opens it in Telegram's in-app
        # browser with no signature at all, and you'd be denied access.
        keyboard = InlineKeyboardMarkup([[
            InlineKeyboardButton("🛠️ Open Admin Panel", web_app=WebAppInfo(url=self._admin_url()))
        ]])
        await update.message.reply_text("Tap below to open the admin panel:", reply_markup=keyboard)

    # ------------------------------------------------------------------
    # Callback routing
    # ------------------------------------------------------------------

    async def button_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        query = update.callback_query
        data = query.data or ""

        if data.startswith("topup_approve_") or data.startswith("topup_reject_"):
            await self._handle_topup_decision(query, context, approve=data.startswith("topup_approve_"))
            return

        if data.startswith("withdrawal_approve_") or data.startswith("withdrawal_reject_"):
            await self._handle_withdrawal_decision(query, context, approve=data.startswith("withdrawal_approve_"))
            return

        await query.answer()

        if data == "play_now":
            await self.play_command(query, context)
        elif data == "balance":
            await self.balance_command(query, context)
        elif data == "help":
            await self.help_command(query, context)
        elif data == "topup":
            await self.topup_command(query, context)
        elif data.startswith("topup_method_"):
            method_key = data.replace("topup_method_", "")
            context.user_data["topup_method"] = method_key
            context.user_data["topup_state"] = "awaiting_amount"

            methods = await self.admin_service.list_payment_methods(active_only=True)
            method = next((m for m in methods if m.key == method_key), None)
            s = await self.admin_service.get_settings()

            if method:
                details = f"Name: {method.account_holder or 'Yonas Girma'}\nP.number: {method.account_info}"
                if method.instructions:
                    details += f"\n{method.instructions}"
            else:
                details = method_key  # legacy fallback name only

            await query.message.reply_text(
                f"💳 *{method.name if method else method_key}*\n\n{details}\n\n"
                f"Send the payment above, then type *how many ETB* you sent "
                f"(minimum {s.min_deposit}, maximum {s.max_deposit}):",
                parse_mode="Markdown",
            )

    def run(self):
        """Run the bot with long-polling."""
        logger.info("Starting Safric Bingo Bot...")
        asyncio.run(self._run_polling_without_updater())

    async def _run_polling_without_updater(self):
        if self.app is None:
            raise RuntimeError("Bot app is not initialized. Call setup() first.")

        await self.app.initialize()
        await self.app.start()
        offset = None

        try:
            # Make the persistent Menu Button (bottom-left icon) open the
            # real Mini App WebView too, not just the /play button.
            if settings.public_base_url:
                try:
                    await self.app.bot.set_chat_menu_button(
                        menu_button=MenuButtonWebApp(text="Play", web_app=WebAppInfo(url=self._game_url()))
                    )
                except Exception:  # noqa: BLE001
                    logger.exception("Failed to set chat menu button")

            # Ensure getUpdates can be used even if a webhook was configured before.
            await self.app.bot.delete_webhook(drop_pending_updates=False)

            while True:
                updates = await self.app.bot.get_updates(
                    offset=offset,
                    timeout=30,
                    allowed_updates=Update.ALL_TYPES,
                )
                for update in updates:
                    offset = update.update_id + 1
                    await self.app.update_queue.put(update)
        finally:
            await self.app.stop()
            await self.app.shutdown()


bot = EthioBingoBot()
