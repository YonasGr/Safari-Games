"""
Ethio Bingo Telegram Bot.

Handles the chat commands and hands off actual gameplay to the HTML5 Game
(the FastAPI-served frontend at `/app`), which talks to the same Firestore
data as this bot via `PlayerRepository`.
"""
import asyncio
import logging

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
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

    def _game_url(self, path: str = "/app", **params) -> str:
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

Ethio Bingo is now available as a full Telegram Game!
• Play classic 75-ball or 90-ball Bingo
• Create private rooms with friends
• Join public games
• Win amazing prizes!

Ready to play? Tap the button below!
"""
        keyboard = [
            [InlineKeyboardButton("🎮 Play Ethio Bingo", callback_data="play_now")],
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
• /play - Launch the game
• /create - Create new game room
• /join [code] - Join game with code
• /help - Show this help

*How to Play:*
1. Start the game via /play
2. Join or create a room
3. Get your bingo card(s)
4. Numbers are called automatically
5. Complete the pattern first to win!

Good luck! 🍀
"""
        await update.message.reply_text(help_text, parse_mode="Markdown")

    async def play_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Send the game to the chat."""
        if not settings.telegram_game_short_name:
            await update.message.reply_text("❌ Game not configured. Please set TELEGRAM_GAME_SHORT_NAME.")
            return

        await context.bot.send_game(
            chat_id=update.effective_chat.id,
            game_short_name=settings.telegram_game_short_name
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
            await update.message.reply_text(
                f"🚪 *Joining Room {room_code}*\n\nTap 'Play' on the game below to enter the room:",
                parse_mode="Markdown"
            )
            # Store room code in user_data to pick it up when they launch the game
            context.user_data['launch_params'] = {"room": room_code}
            await self.play_command(update, context)
        else:
            await update.message.reply_text("❌ Please provide a room code.\n\nUsage: /join [room_code]")

    async def button_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        query = update.callback_query

        # Handle Game Launch
        if query.game_short_name:
            if query.game_short_name != settings.telegram_game_short_name:
                await query.answer("Unknown game")
                return

            # Check for pending launch parameters (room join or room creation)
            launch_params = context.user_data.pop('launch_params', {})
            url = self._game_url(**launch_params)

            await query.answer(url=url)
            return

        await query.answer()

        if query.data == "play_now":
            await self.play_command(query, context)
        elif query.data == "create_room":
            await self.create_room_command(query, context)
        elif query.data == "help":
            await self.help_command(query, context)
        elif query.data.startswith("create_"):
            variant = query.data.replace("create_", "")
            await query.message.reply_text(
                f"🏠 *Creating {variant.upper()}-Ball Game*\n\nTap 'Play' on the game below to start:",
                parse_mode="Markdown"
            )
            context.user_data['launch_params'] = {"action": "create", "variant": variant}
            await self.play_command(query, context)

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
