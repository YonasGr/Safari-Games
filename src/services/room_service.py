"""
Room service - the business logic for the live global Bingo session:
finding/creating the single active round, letting players pick a cartela
number (which both charges their stake and generates their card), drawing
numbers, and verifying claims. Kept separate from the FastAPI routes so it
can be unit-tested and reused (e.g. from the Telegram bot) without needing
an HTTP request.

Only ONE round is ever active at a time (state "waiting" or "running").
Anyone who wants to join while a round is running has to wait for it to
finish; `get_or_create_waiting_session` is how callers always find "the"
current global game.
"""
import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional, Tuple

from src.core.config import settings
from src.models.schemas import Card, Claim, GameRoom
from src.repositories import CardRepository, ClaimRepository, DrawLogRepository, RoomRepository
from src.repositories.settings_repository import SettingsRepository
from src.services.game_service import CardGenerator, DrawEngine, PatternVerifier
from src.services.wallet_service import InsufficientBalanceError, WalletService


@dataclass
class ClaimOutcome:
    is_valid: bool
    message: str
    won_lock: bool
    card: Optional[Card]


class RoomNotFoundError(Exception):
    pass


class InvalidStateError(Exception):
    pass


class CartelaTakenError(Exception):
    pass


class TooManyCartelasError(Exception):
    pass


class RoomService:
    def __init__(
        self,
        room_repo: Optional[RoomRepository] = None,
        card_repo: Optional[CardRepository] = None,
        claim_repo: Optional[ClaimRepository] = None,
        draw_log_repo: Optional[DrawLogRepository] = None,
        wallet_service: Optional[WalletService] = None,
        settings_repo: Optional[SettingsRepository] = None,
    ):
        self.rooms = room_repo or RoomRepository()
        self.cards = card_repo or CardRepository()
        self.claims = claim_repo or ClaimRepository()
        self.draw_logs = draw_log_repo or DrawLogRepository()
        self.wallets = wallet_service or WalletService()
        self.settings_repo = settings_repo or SettingsRepository()
        # In-process locks serializing the "who wins the round" race in
        # attempt_claim. Fine under the existing single-process assumption
        # this codebase already makes elsewhere (see _active_draw_loops in
        # api/main.py).
        self._room_locks: dict = {}
        # Per-player locks preventing the double-select race when someone
        # taps a cartela button faster than the DB round-trip.
        self._player_locks: dict = {}

    async def _payout_ratio(self) -> float:
        s = await self.settings_repo.get_or_create()
        return s.payout_ratio

    # ------------------------------------------------------------------
    # Global session lookup / creation
    # ------------------------------------------------------------------

    async def _new_waiting_room(self) -> GameRoom:
        s = await self.settings_repo.get_or_create()
        draw_interval = s.draw_interval
        stake_amount = s.stake_amount
        countdown_seconds = s.lobby_countdown_seconds
        cards_per_player = s.cards_per_player
        min_players = s.min_players_to_start
        cartela_min = s.cartela_min
        cartela_max = s.cartela_max

        # Draw pool is always based on the 75-ball bingo algorithm (1-75), NOT cartela range!
        draw_pool, seed = DrawEngine.initialize_draw_pool(1, 75)

        room = GameRoom(
            host_id=None,
            variant="75",
            number_range_min=1,
            number_range_max=75,
            cards_per_player=cards_per_player,
            pattern={"id": "any_line", "variant": "75"},
            state="waiting",
            called_numbers=[],
            draw_pool=draw_pool,
            winners=[],
            draw_interval=draw_interval,
            auto_draw=True,
            stake_amount=stake_amount,
            prize_pool=0,
            taken_cartelas=[],
            min_players_to_start=min_players,
            countdown_seconds=countdown_seconds,
            cartela_min=cartela_min,
            cartela_max=cartela_max,
        )
        await self.rooms.create(room)
        await self.draw_logs.create_for_room(room.id, seed)
        return room

    async def get_or_create_waiting_session(self) -> GameRoom:
        """Return the current global session players should see: the
        active round if one is waiting/running/celebrating a just-won
        round, otherwise a brand new waiting round. "finishing" (the 2s
        winner-celebration window) must count as in-progress here, or a
        poll/reload landing mid-celebration would spawn a fresh empty
        room and orphan the celebration for everyone else."""
        latest = await self.rooms.get_latest()
        if latest and latest.state in ("waiting", "running", "finishing"):
            return latest
        return await self._new_waiting_room()

    async def get_room(self, room_id: str) -> GameRoom:
        room = await self.rooms.get(room_id)
        if not room:
            raise RoomNotFoundError(room_id)
        return room

    # ------------------------------------------------------------------
    # Joining - picking a cartela number just RESERVES it. No money moves
    # yet; everyone gets charged together the instant the lobby countdown
    # ends and the round actually starts (see `charge_and_start`). This is
    # what lets the live cartela board update in real time for free: a
    # player can look, pick, and even change their mind (by not being
    # charged) right up until the round locks in.
    # ------------------------------------------------------------------

    async def select_cartela(self, room_id: str, player_id: str, cartela_number: int) -> Tuple[GameRoom, Card]:
        # ── Critical section: per-player lock ──────────────────────────
        # Prevents double-spend race when a player taps rapidly. Each
        # player gets their own lock so they never block each other.
        lock = self._get_player_lock(player_id)
        async with lock:
            # Re-fetch under lock — another fast request may have already
            # reserved a cartela for this player.
            room = await self.get_room(room_id)
            if room.state != "waiting":
                raise InvalidStateError("Round has already started")

            if cartela_number in room.taken_cartelas:
                raise CartelaTakenError(f"Cartela {cartela_number} is already taken")

            existing = await self.cards.list_by_room_and_owner(room_id, player_id)
            if len(existing) >= room.cards_per_player:
                raise TooManyCartelasError(
                    f"You can play with at most {room.cards_per_player} cartela(s) per round"
                )

            # Soft balance check so players can't reserve a card they clearly
            # can't afford - the real charge still happens at round start.
            # Each extra cartela costs its own stake, so a player about to hold
            # N cartelas needs N stakes covered in total.
            wallet = await self.wallets.get_or_create_wallet(player_id)
            required = room.stake_amount * (len(existing) + 1)
            if wallet.balance + wallet.bonus_balance < required:
                raise InsufficientBalanceError(
                    f"Player {player_id} has {wallet.balance + wallet.bonus_balance}, needs {required}"
                )

            grid = CardGenerator.generate_card(room.variant, cartela_number=cartela_number, cartela_min=room.cartela_min, cartela_max=room.cartela_max)
            card = Card(
                room_id=room_id,
                owner_id=player_id,
                variant=room.variant,
                cartela_number=cartela_number,
                grid=grid,
            )
            await self.cards.create(card)

            taken = room.taken_cartelas + [cartela_number]
            fields = {"taken_cartelas": taken}
            if not room.taken_cartelas:
                # First reservation of the round - the 30s clock starts now.
                room.countdown_started_at = datetime.now(timezone.utc)
                fields["countdown_started_at"] = room.countdown_started_at
            await self.rooms.update(room_id, fields)
            room.taken_cartelas = taken

        return room, card

    async def release_cartela(self, room_id: str, player_id: str, card_id: Optional[str] = None) -> GameRoom:
        """Lets a player change their mind before the round starts - drops
        their reservation(s) with no financial consequence since nothing
        was ever charged. If `card_id` is given, only that one cartela is
        released (useful when a player holds 2 and wants to swap just
        one); otherwise every cartela they hold this round is released."""
        room = await self.get_room(room_id)
        if room.state != "waiting":
            raise InvalidStateError("Round already started")
        cards = await self.cards.list_by_room_and_owner(room_id, player_id)
        if card_id:
            cards = [c for c in cards if c.id == card_id]
        for card in cards:
            await self.cards.delete(card.id)
            if card.cartela_number in room.taken_cartelas:
                room.taken_cartelas.remove(card.cartela_number)
        fields = {"taken_cartelas": room.taken_cartelas}
        if not room.taken_cartelas:
            fields["countdown_started_at"] = None
        await self.rooms.update(room_id, fields)
        return room

    async def cancel_round(self, room_id: str) -> GameRoom:
        """Nobody could actually be charged at round start (e.g. everyone's
        balance changed) - reset back to `waiting` with an empty board. No
        refunds needed since nothing was ever charged during selection."""
        await self.rooms.update(
            room_id,
            {"taken_cartelas": [], "prize_pool": 0, "state": "waiting", "countdown_started_at": None},
        )
        room = await self.get_room(room_id)
        cards = await self.cards.list_by_room(room_id)
        for card in cards:
            await self.cards.delete(card.id)
        return room

    # ------------------------------------------------------------------
    # Running the round
    # ------------------------------------------------------------------

    async def charge_and_start(self, room_id: str) -> Tuple[Optional[GameRoom], list]:
        """Called once the lobby countdown ends. Charges every reserved
        cartela's stake in one pass; anyone who can no longer afford it
        (balance changed mid-countdown) is dropped from the round instead
        of blocking everyone else. Returns (room, dropped_player_ids) - room
        is None if literally nobody could be charged (round is cancelled).
        """
        room = await self.get_room(room_id)
        if room.state != "waiting":
            raise InvalidStateError("Game already started")

        cards = await self.cards.list_by_room(room_id)
        unique_players = len(set(c.owner_id for c in cards))
        s = await self.settings_repo.get_or_create()
        if unique_players < s.min_players_to_start:
            cancelled_reason = (
                f"Need {s.min_players_to_start} player(s) to start, only {unique_players} joined"
            )
            await self.rooms.update(room_id, {"state": "cancelled", "winners": []})
            return None, [cancelled_reason]
        charged_cartelas: list[int] = []
        dropped: list[str] = []
        for card in cards:
            try:
                _, funded_by = await self.wallets.debit_for_stake(card.owner_id, room.stake_amount, room_id)
                await self.cards.update(card.id, {"funded_by": funded_by})
                charged_cartelas.append(card.cartela_number)
            except InsufficientBalanceError:
                await self.cards.delete(card.id)
                dropped.append(card.owner_id)

        if not charged_cartelas:
            await self.cancel_round(room_id)
            return None, dropped

        prize_pool = room.stake_amount * len(charged_cartelas)
        await self.rooms.update(
            room_id,
            {"taken_cartelas": charged_cartelas, "prize_pool": prize_pool, "state": "running"},
        )
        room.taken_cartelas = charged_cartelas
        room.prize_pool = prize_pool
        room.state = "running"
        return room, dropped

    async def draw_number(self, room_id: str) -> Tuple[Optional[int], int]:
        """Draw the next number for a room. Returns (number, sequence)."""
        room = await self.get_room(room_id)
        if room.state != "running":
            raise InvalidStateError("Game not running")

        pool = room.draw_pool

        # --- Gameplay win-chance adjustment algorithm for bonus cards ---
        cards = await self.cards.list_by_room(room_id)
        bonus_cards = [c for c in cards if getattr(c, "funded_by", "real") == "bonus"]
        real_cards = [c for c in cards if getattr(c, "funded_by", "real") != "bonus"]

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

        number = DrawEngine.draw_number(pool)
        if number is None:
            return None, len(room.called_numbers)

        called_numbers = room.called_numbers + [number]
        await self.rooms.update(room_id, {"called_numbers": called_numbers, "draw_pool": pool})

        draw_log = await self.draw_logs.get_by_room(room_id)
        if draw_log:
            await self.draw_logs.append_draw(draw_log.id, len(called_numbers), number)

        return number, len(called_numbers)

    async def attempt_claim(self, room_id: str, player_id: str, card_id: str) -> "ClaimOutcome":
        """Step 1 of claiming: verify the pattern and, if valid, atomically
        win the "who gets to be the winner" race by flipping the room from
        "running" to "finishing". This is deliberately fast and holds no
        sleep - the caller (the API layer) calls `finalize_win` immediately
        afterwards to credit the payout, THEN broadcasts the win and only
        AFTER that waits out the celebration window before `close_round`.

        Returns a ClaimOutcome:
        - not is_valid: the pattern genuinely isn't complete yet.
        - is_valid and not won_lock: pattern is complete, but someone else
          (or this same player, on a double-tap/duplicate auto-claim)
          already won this round first.
        - is_valid and won_lock: this call locked in the win - the caller
          MUST eventually call finalize_win (and later close_round) for
          this room.
        """
        room = await self.get_room(room_id)
        card = await self.cards.get(card_id)
        if not card:
            raise RoomNotFoundError(f"Card {card_id} not found")

        pattern_name = room.pattern.get("id", "any_line")
        is_valid, message = PatternVerifier.verify_claim(
            card.grid, room.called_numbers, pattern_name, room.variant
        )
        if not is_valid:
            return ClaimOutcome(False, message, False, card)

        # Attach the authoritatively-marked grid (not the stored, mostly-
        # unmarked one) so whoever broadcasts this card to the room shows
        # the actual winning hits, not a blank template.
        card.grid = PatternVerifier.compute_effective_grid(card.grid, room.called_numbers)

        lock = self._get_room_lock(room_id)
        async with lock:
            # Re-fetch under the lock - another request may have already
            # flipped the state since we read `room` above.
            fresh_room = await self.get_room(room_id)
            if fresh_room.state != "running":
                same_winner = (
                    fresh_room.pending_winner
                    and fresh_room.pending_winner.get("player_id") == player_id
                    and fresh_room.pending_winner.get("card_id") == card_id
                )
                msg = (
                    "Your win is already being confirmed..."
                    if same_winner
                    else "Another player already won this round."
                )
                return ClaimOutcome(True, msg, False, card)

            pending = {"player_id": player_id, "card_id": card_id, "cartela_number": card.cartela_number}
            await self.rooms.update(room_id, {"state": "finishing", "pending_winner": pending})

        return ClaimOutcome(True, message, True, card)

    async def finalize_win(self, room_id: str, player_id: str, card_id: str) -> int:
        """Step 2, called by the API layer immediately after a claim wins
        the settlement race (NOT delayed) - credits the payout to the
        winner's wallet right away and records the winner, so the money is
        in their account the instant they win, transparently and without
        any waiting period. The round is deliberately left in the
        "finishing" state (not "finished") so it keeps being treated as
        the active session (see `get_or_create_waiting_session`) while the
        celebration screen is still on everyone's device; `close_round`
        below is what later flips it to "finished" and allows the next
        round to start. Must only ever be called once per round -
        guaranteed by `attempt_claim`'s locking, since only the request
        that won the race gets told to call this."""
        room = await self.get_room(room_id)
        card = await self.cards.get(card_id)
        if not card:
            raise RoomNotFoundError(f"Card {card_id} not found")

        pattern_name = room.pattern.get("id", "any_line")
        ratio = await self._payout_ratio()
        payout = round(room.prize_pool * ratio)
        winners = room.winners + [
            {
                "player_id": player_id,
                "card_id": card_id,
                "cartela_number": card.cartela_number,
                "payout": payout,
                "prize_pool": room.prize_pool,
                "payout_ratio": ratio,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        ]
        # Credit the wallet FIRST so the balance is correct the moment this
        # call returns - the winner's account reflects the win immediately,
        # not after any celebration delay.
        await self.wallets.credit_payout(player_id, payout, room_id, funded_by=getattr(card, "funded_by", "real"))
        await self.rooms.update(room_id, {"winners": winners, "pending_winner": None})

        claim = Claim(
            room_id=room_id,
            player_id=player_id,
            card_id=card_id,
            claimed_pattern=pattern_name,
            status="accepted",
            verification_message="Bingo! Valid winning pattern.",
            verified_at=datetime.now(timezone.utc),
        )
        await self.claims.create(claim)

        draw_log = await self.draw_logs.get_by_room(room_id)
        if draw_log:
            await self.draw_logs.finalize(draw_log.id)

        return payout

    async def close_round(self, room_id: str) -> GameRoom:
        """Step 3, called by the API layer after the celebration window has
        elapsed (or immediately, e.g. when resuming after a restart).
        Simply flips the already-paid-out round from "finishing" to
        "finished" so `get_or_create_waiting_session` starts a fresh round
        for the next players. Does NOT touch money - `finalize_win` already
        did that. Safe to call more than once (idempotent)."""
        room = await self.get_room(room_id)
        if room.state != "finished":
            await self.rooms.update(room_id, {"state": "finished"})
            room.state = "finished"
        return room

    def _get_player_lock(self, player_id: str) -> "asyncio.Lock":
        lock = self._player_locks.get(player_id)
        if lock is None:
            lock = asyncio.Lock()
            self._player_locks[player_id] = lock
        return lock

    def _get_room_lock(self, room_id: str) -> "asyncio.Lock":
        lock = self._room_locks.get(room_id)
        if lock is None:
            lock = asyncio.Lock()
            self._room_locks[room_id] = lock
        return lock
