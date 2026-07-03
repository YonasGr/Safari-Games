"""
Ethio Bingo Telegram Bot.

Handles the chat commands and hands off actual gameplay to the Mini App
(the FastAPI-served frontend at `/app`), which talks to the same Firestore
data as this bot via `PlayerRepository`.
"""
import asyncio
import logging

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update, WebAppInfo
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes

from src.core.config import settings
from src.repositories import PlayerRepository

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

    @property
    def players(self) -> PlayerRepository:
        # Created lazily so importing this module never requires live
        # Firestore credentials (useful for tests/tooling).
        if self._players is None:
            self._players = PlayerRepository()
        return self._players

    def setup(self):
        """Build the bot application and register handlers."""
        # PTB Updater has compatibility issues on Python 3.14, so we build the
        # Application without an Updater and run a small async polling loop.
        self.app = Application.builder().token(settings.telegram_bot_token).updater(None).build()

        self.app.add_handler(CommandHandler("start", self.start_command))
        self.app.add_handler(CommandHandler("help", self.help_command))
        self.app.add_handler(CommandHandler("play", self.play_command))
        self.app.add_handler(CommandHandler("create", self.create_room_command))
        self.app.add_handler(CommandHandler("join", self.join_room_command))
        self.app.add_handler(CallbackQueryHandler(self.button_callback))

    def _web_app_url(self, path: str = "/app", **params) -> str:
        base = (settings.public_base_url or "").rstrip("/")
        url = f"{base}{path}"
        if params:
            query = "&".join(f"{k}={v}" for k, v in params.items())
            url = f"{url}?{query}"
        return url

    async def start_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /start - registers the player in Firestore if new."""
        user = update.effective_user

        await self.players.get_or_create(
            telegram_id=str(user.id),
            display_name=user.full_name or user.username or f"Player{user.id}",
        )

        welcome_text = f"""
🎉 *Welcome to Ethio Bingo!* 🎉

Hello {user.first_name}!

Ethio Bingo is an exciting multiplayer Bingo game where you can:
• Play classic 75-ball or 90-ball Bingo
• Create private rooms with friends
• Join public games
• Win amazing prizes!

*Quick Start:*
• /play - Start playing now
• /create - Create a new game room
• /join [code] - Join a game with room code
• /help - Get help and instructions

Ready to play? Tap the button below!
"""
        keyboard = [
            [InlineKeyboardButton("🎮 Play Now", callback_data="play_now")],
            [InlineKeyboardButton("🏠 Create Room", callback_data="create_room")],
            [InlineKeyboardButton("❓ Help", callback_data="help")],
        ]
        await update.message.reply_text(
            welcome_text, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(keyboard)
        )

    async def help_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        help_text = """
📖 *Ethio Bingo - How to Play*

*Game Variants:*
• *75-Ball Bingo*: 5×5 grid with numbers 1-75
• *90-Ball Bingo*: 3×9 grid with numbers 1-90

*Commands:*
• /start - Start the bot
• /play - Quick play
• /create - Create new game room
• /join [code] - Join game with code
• /help - Show this help

*How to Play:*
1. Join or create a room
2. Get your bingo card(s)
3. Numbers are called automatically
4. Mark numbers on your card
5. Complete the pattern first to win!

*Winning Patterns:*
• Line (horizontal, vertical, diagonal)
• Four Corners
• Full House (complete card)

Good luck! 🍀
"""
        await update.message.reply_text(help_text, parse_mode="Markdown")

    async def play_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Open the Mini App."""
        keyboard = [[InlineKeyboardButton("🎮 Open Ethio Bingo", web_app=WebAppInfo(url=self._web_app_url()))]]
        await update.message.reply_text(
            "🎮 *Ready to Play!*\n\nTap the button below to open Ethio Bingo game:",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup(keyboard),
        )

    async def create_room_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        keyboard = [
            [InlineKeyboardButton("75-Ball Game", callback_data="create_75")],
            [InlineKeyboardButton("90-Ball Game", callback_data="create_90")],
        ]
        await update.message.reply_text(
            "🏠 *Create New Game Room*\n\nSelect game type:",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup(keyboard),
        )

    async def join_room_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if context.args:
            room_code = context.args[0]
            keyboard = [[InlineKeyboardButton(
                f"🚪 Join Room {room_code}",
                web_app=WebAppInfo(url=self._web_app_url(room=room_code)),
            )]]
            await update.message.reply_text(
                f"🚪 *Join Game Room*\n\nRoom Code: `{room_code}`\n\nTap to join:",
                parse_mode="Markdown",
                reply_markup=InlineKeyboardMarkup(keyboard),
            )
        else:
            await update.message.reply_text("❌ Please provide a room code.\n\nUsage: /join [room_code]")

    async def button_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        query = update.callback_query
        await query.answer()

        if query.data == "play_now":
            await self.play_command(query, context)
        elif query.data == "create_room":
            await self.create_room_command(query, context)
        elif query.data == "help":
            await self.help_command(query, context)
        elif query.data.startswith("create_"):
            variant = query.data.replace("create_", "")
            keyboard = [[InlineKeyboardButton(
                f"🎮 Create {variant.upper()}-Ball Room",
                web_app=WebAppInfo(url=self._web_app_url(action="create", variant=variant)),
            )]]
            await query.message.reply_text(
                f"🏠 *Creating {variant.upper()}-Ball Game*\n\nTap to configure and start:",
                parse_mode="Markdown",
                reply_markup=InlineKeyboardMarkup(keyboard),
            )

    def run(self):
        """Run the bot with long-polling."""
        logger.info("Starting Ethio Bingo Bot...")
        asyncio.run(self._run_polling_without_updater())

    async def _run_polling_without_updater(self):
        if self.app is None:
            raise RuntimeError("Bot app is not initialized. Call setup() first.")

        await self.app.initialize()
        await self.app.start()
        offset = None

        try:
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
