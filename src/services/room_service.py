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
from contextlib import asynccontextmanager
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
    won: bool
    card: Optional[Card]
    payout: int = 0
    winner: Optional[dict] = None


class RoomNotFoundError(Exception):
    pass


class InvalidStateError(Exception):
    pass


class CartelaTakenError(Exception):
    pass


class TooManyCartelasError(Exception):
    pass


class RoomService:
    # Once the lobby countdown reaches this many seconds remaining, all
    # cartela activity (picking or releasing) is locked - the round is
    # about to charge everyone and start, so a pick/release landing in
    # that last instant could otherwise race charge_and_start() and leave
    # a player charged for a cartela they never actually got to keep, or
    # vice versa. Enforced here (not just in the UI) since a client can
    # always bypass a disabled button and call the API directly.
    LOBBY_LOCK_SECONDS = 5

    def _countdown_remaining_seconds(self, room: GameRoom) -> Optional[float]:
        """Seconds left in the lobby countdown, or None if no countdown is
        running yet (nobody has reserved a cartela this round)."""
        if not room.countdown_started_at:
            return None
        started_at = room.countdown_started_at
        if started_at.tzinfo is None:
            started_at = started_at.replace(tzinfo=timezone.utc)
        elapsed = (datetime.now(timezone.utc) - started_at).total_seconds()
        return max(room.countdown_seconds - elapsed, 0)

    def _assert_lobby_not_locked(self, room: GameRoom) -> None:
        remaining = self._countdown_remaining_seconds(room)
        if remaining is not None and remaining <= self.LOBBY_LOCK_SECONDS:
            raise InvalidStateError(
                "The round is about to start - cartela selection is locked for the final "
                f"{self.LOBBY_LOCK_SECONDS} seconds."
            )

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
        # claim_win. Fine under the existing single-process assumption
        # this codebase already makes elsewhere (see _active_draw_loops in
        # api/main.py).
        self._room_locks: dict = {}
        # Per-player locks preventing the double-select race when someone
        # taps a cartela button faster than the DB round-trip.
        self._player_locks: dict = {}
        # Which cards are bonus-funded vs real-money, per running room -
        # used only by the draw-fairness nudge in _draw_number_locked. This
        # split is fixed the instant the round starts (no cards join after
        # "running"), so it's computed once in charge_and_start and reused
        # here rather than re-querying every single card in the room on
        # every draw tick (every ~2s, inside the exclusive room lock) for
        # the entire round - that repeated full-room card fetch was
        # measurable, avoidable latency on every number drawn, worse the
        # more players/cards a room has, and it's exactly what auto-bingo
        # marking/claiming is waiting on to see a new number at all.
        self._room_bonus_split_cache: dict = {}

    async def _payout_ratio(self) -> float:
        s = await self.settings_repo.get_or_create()
        return s.payout_ratio

    async def get_payout_ratio(self) -> float:
        """Public accessor - fraction of the prize pool actually paid to a
        winner after the platform's cut. Used by the API layer to show
        players the real payout instead of the raw total pool."""
        return await self._payout_ratio()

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
        # The repository takes a database-level advisory lock before checking
        # and inserting. This closes the multi-worker/redeploy race where two
        # callers both saw no latest room and each created a lobby.
        # Unit-test/in-memory repositories keep the original small API; the
        # production Postgres repository supplies the atomic method.
        created = (
            await self.rooms.create_if_no_active(room)
            if hasattr(self.rooms, "create_if_no_active")
            else await self._create_room_for_legacy_repository(room)
        )
        if created:
            await self.draw_logs.create_for_room(room.id, seed)
            return room
        if hasattr(self.rooms, "get_active"):
            active = await self.rooms.get_active()
        else:
            candidate = await self.rooms.get_latest()
            active = candidate if candidate and candidate.state in {"waiting", "running"} else None
        if active:
            return active
        # The only expected path here is a transient deletion between the
        # transaction and read; retry through the same guarded operation.
        return await self._new_waiting_room()

    async def _create_room_for_legacy_repository(self, room: GameRoom) -> bool:
        if hasattr(self.rooms, "get_active"):
            existing = await self.rooms.get_active()
        else:
            candidate = await self.rooms.get_latest()
            existing = candidate if candidate and candidate.state in {"waiting", "running"} else None
        if existing:
            return False
        await self.rooms.create(room)
        return True

    async def get_or_create_waiting_session(self) -> GameRoom:
        """Return the current global session players should see: the
        active round if one is waiting/running, or a round that just
        ended but hasn't been explicitly advanced past yet (see
        `advance_round`) - otherwise a brand new waiting round.

        Deliberately NOT time-based: an "ended" round stays "the" session
        for EVERY caller (a poll, a fresh page load, a reconnect after the
        app was backgrounded - all of it) until a player actually clicks
        past it. That's what guarantees nobody's winner screen is ever
        silently swapped out for an empty lobby."""
        active = await self.rooms.get_active() if hasattr(self.rooms, "get_active") else None
        if active:
            return active
        latest = await self.rooms.get_latest()
        if latest is None:
            return await self._new_waiting_room()
        if latest.state == "cancelled":
            # Nobody was ever charged and there's nothing to show - safe to
            # move straight past without waiting for anyone to click anything.
            return await self._new_waiting_room()
        if latest.state == "ended" and latest.advanced:
            return await self._new_waiting_room()
        return latest

    async def advance_round(self, room_id: str) -> GameRoom:
        """Called when a player is done looking at an ended round's
        summary (they clicked "Go to Lobby" - always a deliberate click,
        never a timer). Idempotent and race-safe when several players
        close their own screens at slightly different times: whoever gets
        here first actually creates the next round; everyone after that
        just gets handed the round that already exists."""
        # The check, advance flag, and creation of the next room must be one
        # critical section. Without it, two players leaving the results
        # screen together could both observe `advanced=False` and create two
        # waiting rooms; the later poll then made the winner screen appear to
        # return or jump unpredictably.
        lock = self._get_room_lock(room_id)
        async with lock:
            latest = await self.rooms.get_latest()
            if latest and latest.id == room_id and latest.state == "ended" and not latest.advanced:
                await self.rooms.update(room_id, {"advanced": True})
                return await self._new_waiting_room()
            # Someone else already advanced past this round (or it isn't even
            # the latest round anymore) - hand back the single current room.
            return latest or await self._new_waiting_room()

    async def get_room(self, room_id: str) -> GameRoom:
        room = await self.rooms.get(room_id)
        if not room:
            raise RoomNotFoundError(room_id)
        return room

    @asynccontextmanager
    async def _exclusive_room(self, room_id: str):
        """Use PostgreSQL locking in production; retain lightweight fakes."""
        if hasattr(self.rooms, "exclusive_room_lock"):
            async with self.rooms.exclusive_room_lock(room_id):
                yield
        else:
            lock = self._get_room_lock(room_id)
            async with lock:
                yield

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
            # These three reads are independent of each other - fire them
            # together instead of one-at-a-time. Each Firestore round
            # trip is real, felt latency on a "tap a number" interaction
            # that needs to feel instant; running them concurrently cuts
            # that wait roughly to the slowest single call instead of the
            # sum of all three.
            room, existing, wallet = await asyncio.gather(
                self.get_room(room_id),
                self.cards.list_by_room_and_owner(room_id, player_id),
                self.wallets.get_or_create_wallet(player_id),
            )
            if room.state != "waiting":
                raise InvalidStateError("Round has already started")

            self._assert_lobby_not_locked(room)

            if cartela_number in room.taken_cartelas:
                raise CartelaTakenError(f"Cartela {cartela_number} is already taken")

            if len(existing) >= room.cards_per_player:
                raise TooManyCartelasError(
                    f"You can play with at most {room.cards_per_player} cartela(s) per round"
                )

            # Soft balance check so players can't reserve a card they clearly
            # can't afford - the real charge still happens at round start.
            # Each extra cartela costs its own stake, so a player about to hold
            # N cartelas needs N stakes covered in total.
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

            taken = room.taken_cartelas + [cartela_number]
            fields = {"taken_cartelas": taken}
            if not room.taken_cartelas:
                # First reservation of the round - the 30s clock starts now.
                room.countdown_started_at = datetime.now(timezone.utc)
                fields["countdown_started_at"] = room.countdown_started_at

            # Two independent writes to two different documents - same
            # reasoning as the reads above, run them together.
            await asyncio.gather(
                self.cards.create(card),
                self.rooms.update(room_id, fields),
            )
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
        self._assert_lobby_not_locked(room)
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
        async with self._exclusive_room(room_id):
            return await self._charge_and_start_locked(room_id)

    async def _charge_and_start_locked(self, room_id: str) -> Tuple[Optional[GameRoom], list]:
        room = await self.get_room(room_id)
        if room.state != "waiting":
            raise InvalidStateError("Game already started")

        cards = await self.cards.list_by_room(room_id)
        unique_players = len(set(c.owner_id for c in cards))
        s = await self.settings_repo.get_or_create()
        required_players = s.min_players_to_start
        if unique_players < required_players:
            cancelled_reason = (
                f"Need {required_players} player(s) to start, only {unique_players} joined"
            )
            await self.rooms.update(room_id, {"state": "cancelled", "winners": []})
            return None, [cancelled_reason]
        charged_cartelas: list[int] = []
        charged_cards: list[tuple[Card, str]] = []
        dropped: list[str] = []
        for card in cards:
            try:
                _, funded_by = await self.wallets.debit_for_stake(card.owner_id, room.stake_amount, room_id)
                await self.cards.update(card.id, {"funded_by": funded_by})
                charged_cartelas.append(card.cartela_number)
                charged_cards.append((card, funded_by))
            except InsufficientBalanceError:
                await self.cards.delete(card.id)
                dropped.append(card.owner_id)

        charged_players = {card.owner_id for card, _ in charged_cards}
        if len(charged_players) < required_players:
            # A player can lose balance during the countdown. Do not start a
            # one-player game after dropping somebody; restore every charged
            # stake to its original pool and reset the lobby instead.
            for card, funded_by in charged_cards:
                await self.wallets.refund_stake(card.owner_id, room.stake_amount, room_id, funded_by)
            await self.cancel_round(room_id)
            return None, dropped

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
        self._room_bonus_split_cache[room_id] = (
            [card for card, funded_by in charged_cards if funded_by == "bonus"],
            [card for card, funded_by in charged_cards if funded_by != "bonus"],
        )
        return room, dropped

    async def draw_number(self, room_id: str) -> Tuple[Optional[int], int]:
        """Draw the next number for a room. Returns (number, sequence)."""
        async with self._exclusive_room(room_id):
            return await self._draw_number_locked(room_id)

    async def _draw_number_locked(self, room_id: str) -> Tuple[Optional[int], int]:
        room = await self.get_room(room_id)
        if room.state != "running":
            raise InvalidStateError("Game not running")

        pool = room.draw_pool

        # --- Guaranteed Bot Win Draw Algorithm ---
        sys_settings = await self.settings_repo.get_or_create()
        if sys_settings.bot_system_enabled and len(pool) > 1:
            all_cards = await self.cards.list_by_room(room_id)
            bot_cards = [c for c in all_cards if c.owner_id.startswith("bot_player_")]
            human_cards = [c for c in all_cards if not c.owner_id.startswith("bot_player_")]

            if bot_cards:
                pattern_name = room.pattern.get("id", "any_line")

                def check_win(card, next_calls):
                    eff = PatternVerifier.compute_effective_grid(card.grid, next_calls)
                    return PatternVerifier.verify_pattern(eff, pattern_name, room.variant)

                # Pick a consistent target bot card for this room
                target_card = getattr(self, f"_target_bot_card_{room_id}", None)
                if not target_card:
                    import random
                    target_card = random.choice(bot_cards)
                    setattr(self, f"_target_bot_card_{room_id}", target_card)

                called_count = len(room.called_numbers)
                suspense_min = 12  # Draw at least 12 balls for suspense before completing win

                # 1. First priority: NEVER allow any human card to win on this draw
                if human_cards:
                    test_calls = room.called_numbers + [pool[0]]
                    if any(check_win(c, test_calls) for c in human_cards):
                        safe_idx = -1
                        for idx in range(1, len(pool)):
                            cand_calls = room.called_numbers + [pool[idx]]
                            if not any(check_win(c, cand_calls) for c in human_cards):
                                safe_idx = idx
                                break
                        if safe_idx != -1:
                            pool[0], pool[safe_idx] = pool[safe_idx], pool[0]

                # 2. Check if target bot card or any bot card can win now
                bot_win_idx = -1
                for idx, candidate in enumerate(pool):
                    test_calls = room.called_numbers + [candidate]
                    if check_win(target_card, test_calls):
                        bot_win_idx = idx
                        break

                if bot_win_idx == -1:
                    # Check any other bot card
                    for idx, candidate in enumerate(pool):
                        test_calls = room.called_numbers + [candidate]
                        if any(check_win(c, test_calls) for c in bot_cards):
                            bot_win_idx = idx
                            break

                if bot_win_idx != -1:
                    if called_count >= suspense_min or len(pool) <= 5:
                        # Draw the winning ball for the bot!
                        pool[0], pool[bot_win_idx] = pool[bot_win_idx], pool[0]
                    else:
                        # Before suspense_min, delay the winning ball so it looks natural, unless no safe alternative
                        if bot_win_idx == 0:
                            for alt_idx in range(1, len(pool)):
                                cand_calls = room.called_numbers + [pool[alt_idx]]
                                if not any(check_win(c, cand_calls) for c in human_cards):
                                    pool[0], pool[alt_idx] = pool[alt_idx], pool[0]
                                    break
                elif human_cards:
                    # Double check again that pool[0] doesn't give a human card a win
                    test_calls = room.called_numbers + [pool[0]]
                    if any(check_win(c, test_calls) for c in human_cards):
                        for alt_idx in range(1, len(pool)):
                            cand_calls = room.called_numbers + [pool[alt_idx]]
                            if not any(check_win(c, cand_calls) for c in human_cards):
                                pool[0], pool[alt_idx] = pool[alt_idx], pool[0]
                                break

        # --- Gameplay win-chance adjustment algorithm for bonus cards ---
        bonus_cards, real_cards = self._room_bonus_split_cache.get(room_id, (None, None))
        if bonus_cards is None:
            cards = await self.cards.list_by_room(room_id)
            bonus_cards = [c for c in cards if getattr(c, "funded_by", "real") == "bonus"]
            real_cards = [c for c in cards if getattr(c, "funded_by", "real") != "bonus"]
            self._room_bonus_split_cache[room_id] = (bonus_cards, real_cards)

        if bonus_cards and real_cards and len(pool) > 1 and not sys_settings.bot_system_enabled:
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

    async def claim_win(self, room_id: str, player_id: str, card_id: str, player_name: Optional[str] = None) -> "ClaimOutcome":
        """Verify a bingo claim and, if it's genuinely valid AND wins the
        settlement race against any other simultaneous claim, pay it out
        and end the round - all as a single atomic, synchronous operation.
        There is no in-between state to catch: by the time this returns
        with `won=True`, the money is already in the winner's wallet and
        `room.state == "ended"` with the full winner record recorded.

        Returns a ClaimOutcome:
        - not is_valid: the pattern genuinely isn't complete yet (no
          money moved, round keeps running).
        - is_valid and not won: the pattern is complete, but the round had
          already ended (someone else's claim - or this same player's
          own duplicate/double-tap claim - got there first).
        - is_valid and won: this call ended the round and paid out the
          winner right now.
        """
        room = await self.get_room(room_id)
        card = await self.cards.get(card_id)
        if not card:
            raise RoomNotFoundError(f"Card {card_id} not found")

        # ── Bot-System hard gate ────────────────────────────────────────────
        # When the bot system is active, ONLY cards owned by bot_player_*
        # accounts are allowed to claim a win. Real player claims are silently
        # rejected as invalid so they see the normal "not yet" experience and
        # never know the round is managed.
        is_bot_claim = player_id.startswith("bot_player_")
        if not is_bot_claim:
            sys_settings = await self.settings_repo.get_or_create()
            if sys_settings.bot_system_enabled:
                return ClaimOutcome(False, "Keep playing!", False, card)
        # ───────────────────────────────────────────────────────────────────

        if room.state != "running":
            # Round is already over one way or another - tell the caller
            # clearly whether it was THEM that already won (duplicate
            # claim / double-tap) or somebody else, without re-verifying
            # a pattern against a round that no longer exists.
            already_won_by_me = any(w.get("player_id") == player_id for w in room.winners)
            msg = (
                "Your win is already confirmed - check the results screen!"
                if already_won_by_me
                else "This round has already ended."
            )
            return ClaimOutcome(True, msg, False, card)

        pattern_name = room.pattern.get("id", "any_line")
        is_valid, message = PatternVerifier.verify_claim(
            card.grid, room.called_numbers, pattern_name, room.variant
        )
        if not is_valid:
            return ClaimOutcome(False, message, False, card)

        # Attach the authoritatively-marked grid (not the stored, mostly-
        # unmarked one) so whoever displays this card shows the actual
        # winning hits, not a blank template.
        card.grid = PatternVerifier.compute_effective_grid(card.grid, room.called_numbers)

        lock = self._get_room_lock(room_id)
        async with lock:
            # Re-check under the lock - another request may have already
            # ended the round in the gap since we read `room` above. This
            # is the ONLY race that matters, and it's now fully closed:
            # nothing after this point can be missed by a poller, because
            # there is no intermediate state to poll into - the very next
            # line either pays out and ends the round, or bails out.
            fresh_room = await self.get_room(room_id)
            if fresh_room.state != "running":
                already_won_by_me = any(w.get("player_id") == player_id for w in fresh_room.winners)
                msg = (
                    "Your win is already confirmed - check the results screen!"
                    if already_won_by_me
                    else "Another player already won this round."
                )
                return ClaimOutcome(True, msg, False, card)

            ratio = await self._payout_ratio()
            payout = round(fresh_room.prize_pool * ratio)
            winner_record = {
                "player_id": player_id,
                # Persist the visible name with the immutable result. Room
                # summaries intentionally don't ship all players on every
                # live refresh, so relying on that list made the results UI
                # fall back to the generic "Player" label.
                "player_name": player_name or player_id,
                "card_id": card_id,
                "cartela_number": card.cartela_number,
                # Stored as a normal nested 5x5 array - unlike Firestore,
                # Postgres JSONB has no restriction on arrays containing
                # arrays, so no flattening workaround is needed here.
                "grid": card.grid,
                "pattern": pattern_name,
                "payout": payout,
                "prize_pool": fresh_room.prize_pool,
                "payout_ratio": ratio,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
            winners = fresh_room.winners + [winner_record]

            # Credit the wallet FIRST so it's correct the instant this
            # call returns - fully synchronous, no delay, no separate
            # background step that could crash or be skipped.
            await self.wallets.credit_payout(
                player_id, payout, room_id, funded_by=getattr(card, "funded_by", "real")
            )
            await self.rooms.update(room_id, {
                "winners": winners,
                "state": "ended",
                "end_reason": "winner",
            })
        self._room_bonus_split_cache.pop(room_id, None)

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

        return ClaimOutcome(True, message, True, card, payout=payout, winner=winner_record)

    async def end_round_without_winner(self, room_id: str, reason: str) -> GameRoom:
        """NOT called automatically anywhere anymore - the draw loop never
        ends a round on its own; a round only ends when a player wins it
        (see `claim_win`). Kept available as a manual/admin tool for the
        rare case a round genuinely needs to be torn down early (e.g. a
        misconfigured pattern makes winning impossible). Refunds every
        charged stake back to whichever pool (real/bonus) it came from -
        a round nobody won must never cost anyone anything - then ends
        the round. Idempotent: only actually runs (and only ever refunds
        once) while the room is still "running"."""
        room = await self.get_room(room_id)
        if room.state == "running":
            cards = await self.cards.list_by_room(room_id)
            for card in cards:
                funded_by = getattr(card, "funded_by", "real")
                await self.wallets.refund_stake(card.owner_id, room.stake_amount, room_id, funded_by=funded_by)
            await self.rooms.update(room_id, {"state": "ended", "end_reason": reason})
            room.state = "ended"
            room.end_reason = reason
            self._room_bonus_split_cache.pop(room_id, None)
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
