"""Postgres storage for the winner queue and the deposit bonus."""
import uuid
from typing import Optional

from src.repositories.base import BaseRepository
from src.services.promo_rules import (
    DEFAULT_BONUS_TEMPLATE,
    DEFAULT_WINNER_TEMPLATE,
    Winner,
    bonus_amount,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS promo_settings (
    id TEXT PRIMARY KEY,
    winner_interval_minutes INTEGER NOT NULL DEFAULT 10,
    winner_paused BOOLEAN NOT NULL DEFAULT FALSE,
    winner_template TEXT NOT NULL DEFAULT '',
    last_winner_post_at TIMESTAMPTZ,
    bonus_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    bonus_min_deposit INTEGER NOT NULL DEFAULT 100,
    bonus_type TEXT NOT NULL DEFAULT 'fixed',
    bonus_value INTEGER NOT NULL DEFAULT 0,
    bonus_cap INTEGER NOT NULL DEFAULT 0,
    bonus_wallet TEXT NOT NULL DEFAULT 'bonus',
    bonus_once_per_player BOOLEAN NOT NULL DEFAULT FALSE,
    bonus_template TEXT NOT NULL DEFAULT '',
    bonus_custom_message TEXT NOT NULL DEFAULT '',
    -- The offer players were actually told about (set by "Post").
    live_campaign_id TEXT,
    live_since TIMESTAMPTZ,
    live_min_deposit INTEGER,
    live_type TEXT,
    live_value INTEGER,
    live_cap INTEGER,
    live_wallet TEXT,
    live_once_per_player BOOLEAN
);
INSERT INTO promo_settings (id) VALUES ('global') ON CONFLICT (id) DO NOTHING;
CREATE TABLE IF NOT EXISTS winner_queue (
    seq BIGSERIAL PRIMARY KEY,
    winner_name TEXT NOT NULL,
    amount INTEGER NOT NULL,
    phone_masked TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    created_by TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    posted_at TIMESTAMPTZ,
    delivered INTEGER NOT NULL DEFAULT 0,
    failed INTEGER NOT NULL DEFAULT 0,
    error TEXT
);
CREATE INDEX IF NOT EXISTS winner_queue_status_idx ON winner_queue (status, seq);
CREATE TABLE IF NOT EXISTS deposit_bonuses (
    deposit_id TEXT PRIMARY KEY,
    campaign_id TEXT NOT NULL,
    player_id TEXT NOT NULL,
    amount INTEGER NOT NULL,
    wallet TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS deposit_bonuses_campaign_idx ON deposit_bonuses (campaign_id, player_id);
"""

_EDITABLE = {
    "winner_interval_minutes", "winner_paused", "winner_template",
    "bonus_enabled", "bonus_min_deposit", "bonus_type", "bonus_value", "bonus_cap",
    "bonus_wallet", "bonus_once_per_player", "bonus_template", "bonus_custom_message",
}
_WALLET_COLUMNS = {"bonus": "bonus_balance", "main": "balance"}


class PromoRepository(BaseRepository):
    async def ensure_schema(self) -> None:
        pool = await self._pool()
        async with pool.acquire() as conn, conn.transaction():
            # API and bot can boot together; serialize the DDL between them.
            await conn.execute("SELECT pg_advisory_xact_lock(hashtext('promo:schema'))")
            await conn.execute(SCHEMA)

    async def get_settings(self) -> dict:
        row = await self._fetchrow("SELECT * FROM promo_settings WHERE id = 'global'")
        row["winner_template"] = row["winner_template"] or DEFAULT_WINNER_TEMPLATE
        row["bonus_template"] = row["bonus_template"] or DEFAULT_BONUS_TEMPLATE
        return row

    async def update_settings(self, fields: dict) -> dict:
        fields = {k: v for k, v in fields.items() if k in _EDITABLE}
        await self._update_fields("promo_settings", "id", "global", fields)
        if fields.get("bonus_enabled") is False:
            await self._execute(
                "UPDATE promo_settings SET live_campaign_id = NULL, live_since = NULL WHERE id = 'global'"
            )
        return await self.get_settings()

    async def activate_offer(self) -> None:
        """Snapshot the saved offer as the live one. Re-posting a live offer
        keeps its campaign id, so once-per-player still holds."""
        await self._execute(
            """
            UPDATE promo_settings SET
                live_campaign_id = COALESCE(live_campaign_id, $1),
                live_since = COALESCE(live_since, now()),
                live_min_deposit = bonus_min_deposit, live_type = bonus_type,
                live_value = bonus_value, live_cap = bonus_cap,
                live_wallet = bonus_wallet, live_once_per_player = bonus_once_per_player
            WHERE id = 'global' AND bonus_enabled
            """,
            uuid.uuid4().hex,
        )

    # -- winner queue -------------------------------------------------
    async def enqueue(self, winners: list[Winner], admin_id: str) -> tuple[int, int]:
        """Queues the list atomically; skips entries already waiting."""
        pool = await self._pool()
        added = 0
        async with pool.acquire() as conn, conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock(hashtext('promo:enqueue'))")
            for w in winners:
                result = await conn.execute(
                    """
                    INSERT INTO winner_queue (winner_name, amount, phone_masked, created_by)
                    SELECT $1::text, $2::int, $3::text, $4::text WHERE NOT EXISTS (
                        SELECT 1 FROM winner_queue WHERE status IN ('queued', 'sending')
                          AND winner_name = $1::text AND amount = $2::int AND phone_masked = $3::text)
                    """,
                    w.name, w.amount, w.phone, admin_id,
                )
                added += int(result.split()[-1])
        return added, len(winners) - added

    async def list_queue(self) -> list[dict]:
        return await self._fetch(
            """
            (SELECT * FROM winner_queue WHERE status IN ('sending', 'queued') ORDER BY seq LIMIT 200)
            UNION ALL
            (SELECT * FROM winner_queue WHERE status NOT IN ('sending', 'queued') ORDER BY seq DESC LIMIT 30)
            """
        )

    async def queued_count(self) -> int:
        return await self._fetchval("SELECT COUNT(*) FROM winner_queue WHERE status = 'queued'")

    async def cancel_queued(self, seq: Optional[int] = None) -> int:
        result = await self._execute(
            "UPDATE winner_queue SET status = 'cancelled' WHERE status = 'queued' "
            "AND ($1::bigint IS NULL OR seq = $1)",
            seq,
        )
        return int(result.split()[-1])

    async def claim_broadcast_slot(self) -> bool:
        """Only one broadcast may run at a time. A 'running' row that has not
        moved for 10 minutes belongs to a dead process."""
        return bool(await self._fetchval(
            """
            UPDATE broadcast_progress SET status = 'running', updated_at = now()
            WHERE id = 'active' AND (status NOT IN ('running', 'cancelling')
                  OR updated_at < now() - interval '10 minutes')
            RETURNING TRUE
            """
        ))

    async def release_broadcast_slot(self, status: str = "failed") -> None:
        await self._execute(
            "UPDATE broadcast_progress SET status = $1, updated_at = now() "
            "WHERE id = 'active' AND status = 'running'",
            status,
        )

    async def next_due_winner(self) -> Optional[dict]:
        """The oldest queued winner, only if posting is on and the interval
        since the previous post has passed."""
        return await self._fetchrow(
            """
            SELECT q.* FROM winner_queue q, promo_settings s
            WHERE s.id = 'global' AND NOT s.winner_paused AND q.status = 'queued'
              AND (s.last_winner_post_at IS NULL OR
                   s.last_winner_post_at <= now() - make_interval(mins => s.winner_interval_minutes))
            ORDER BY q.seq LIMIT 1
            """
        )

    async def mark_sending(self, seq: int) -> bool:
        claimed = await self._fetchval(
            "UPDATE winner_queue SET status = 'sending' WHERE seq = $1 AND status = 'queued' RETURNING TRUE",
            seq,
        )
        if claimed:
            await self._execute("UPDATE promo_settings SET last_winner_post_at = now() WHERE id = 'global'")
        return bool(claimed)

    async def finish_winner(self, seq: int, status: str, delivered: int = 0, failed: int = 0, error: str = None) -> None:
        await self._execute(
            "UPDATE winner_queue SET status = $2, delivered = $3, failed = $4, error = $5, "
            "posted_at = now() WHERE seq = $1",
            seq, status, delivered, failed, error,
        )

    async def fail_interrupted(self) -> None:
        """A post cut off by a restart is not resent: some players already got it."""
        await self._execute(
            "UPDATE winner_queue SET status = 'failed', "
            "error = 'Interrupted by a restart; not resent' WHERE status = 'sending'"
        )

    # -- deposit bonus ------------------------------------------------
    async def grant_bonus(self, deposit_id: str, player_id: str, deposit: int) -> Optional[dict]:
        """Credits the live offer for one approved deposit, at most once, in a
        single DB transaction."""
        pool = await self._pool()
        async with pool.acquire() as conn, conn.transaction():
            s = await conn.fetchrow("SELECT * FROM promo_settings WHERE id = 'global' FOR SHARE")
            if not s or not s["bonus_enabled"] or not s["live_campaign_id"]:
                return None
            amount = bonus_amount(deposit, s["live_min_deposit"], s["live_type"], s["live_value"], s["live_cap"])
            if amount <= 0:
                return None
            # Locks this player's wallet so two approvals can't both pass the check below.
            if not await conn.fetchval("SELECT 1 FROM wallets WHERE player_id = $1 FOR UPDATE", player_id):
                return None
            if s["live_once_per_player"] and await conn.fetchval(
                "SELECT 1 FROM deposit_bonuses WHERE campaign_id = $1 AND player_id = $2",
                s["live_campaign_id"], player_id,
            ):
                return None
            wallet = s["live_wallet"]
            inserted = await conn.fetchval(
                "INSERT INTO deposit_bonuses (deposit_id, campaign_id, player_id, amount, wallet) "
                "VALUES ($1, $2, $3, $4, $5) ON CONFLICT (deposit_id) DO NOTHING RETURNING TRUE",
                deposit_id, s["live_campaign_id"], player_id, amount, wallet,
            )
            if not inserted:
                return None
            column = _WALLET_COLUMNS[wallet]
            new_balance = await conn.fetchval(
                f"UPDATE wallets SET {column} = {column} + $2, updated_at = now() "
                f"WHERE player_id = $1 RETURNING {column}",
                player_id, amount,
            )
            await conn.execute(
                "INSERT INTO transactions (id, player_id, type, amount, balance_after, status, note) "
                "VALUES ($1, $2, 'deposit_bonus', $3, $4, 'completed', $5)",
                uuid.uuid4().hex, player_id, amount, new_balance, f"Bonus for deposit {deposit_id}",
            )
        return {"player_id": player_id, "deposit": deposit, "amount": amount,
                "wallet": wallet, "new_balance": new_balance}

    async def bonus_totals(self) -> dict:
        return await self._fetchrow(
            "SELECT COUNT(*) AS count, COALESCE(SUM(b.amount), 0) AS total FROM deposit_bonuses b, "
            "promo_settings s WHERE s.id = 'global' AND b.campaign_id = s.live_campaign_id"
        )
