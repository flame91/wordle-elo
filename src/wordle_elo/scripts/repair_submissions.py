"""Bring the `submissions` log in line with the channel history:

- renumber puzzles stored under the post date when the image says otherwise
- insert results that were dropped: a second message on the same day, or a user
  rendered as plain text (@name) instead of a real mention (<@id>)
- mark those puzzles processed, so catch-up won't score them again
- store every grid the images show

Unlike `backfill`, this does NOT skip already-processed puzzles and does NOT
recompute ELO. Run the season-aware `recompute_elo` afterwards to rebuild ELO +
season archives from the now-complete log. Idempotent. Stop the bot first.

Defaults to a preview; pass --apply to actually write.

Run with:
    docker compose run --rm bot python -m wordle_elo.scripts.repair_submissions \
        [--channel-id <id>] [--apply]
    docker compose run --rm bot python -m wordle_elo.scripts.recompute_elo   # then this
"""

from __future__ import annotations

import argparse
import asyncio
import logging
from datetime import datetime, timezone

import discord
from sqlalchemy import delete, select

from ..config import bootstrap
from ..db import init_db, make_engine, make_sessionmaker
from ..elo import INITIAL as ELO_INITIAL
from ..models import Player, ProcessedPuzzle, Submission, SubmissionGrid
from ..parser import parse_message
from ..resolve import resolve_message

log = logging.getLogger(__name__)


class RepairClient(discord.Client):
    def __init__(self, cfg, channel_id: int, apply: bool):
        intents = discord.Intents.default()
        intents.message_content = True
        intents.members = True  # preload guild members for plain-text name resolution
        super().__init__(intents=intents)
        self.cfg = cfg
        self.channel_id = channel_id
        self.apply = apply
        self.engine = make_engine(cfg.db_path)
        self.sessionmaker = make_sessionmaker(self.engine)

    async def on_ready(self):
        try:
            await init_db(self.engine)
            channel = self.get_channel(self.channel_id) or await self.fetch_channel(
                self.channel_id
            )
            guild = self.get_guild(self.cfg.discord_guild_id)
            mode = "APPLY" if self.apply else "PREVIEW"
            print(
                f"# Repair submissions from #{channel.name} [{mode}] — "
                f"guild={getattr(guild, 'name', None)} "
                f"({len(guild.members) if guild else 0} members cached)",
                flush=True,
            )

            # Everything already stored, loaded once.
            async with self.sessionmaker() as session:
                stored = (
                    await session.execute(
                        select(
                            Submission.puzzle_no,
                            Submission.user_id,
                            Submission.source_message_id,
                        )
                    )
                ).all()
                processed = {
                    message_id: puzzle_no
                    for puzzle_no, message_id in await session.execute(
                        select(ProcessedPuzzle.puzzle_no, ProcessedPuzzle.source_message_id)
                    )
                }
                known_players = {
                    r for (r,) in await session.execute(select(Player.user_id))
                }

            stored_no = {mid: puzzle_no for puzzle_no, _, mid in stored} | processed
            messages: list[tuple] = []  # (puzzle_no, submissions, msg)
            renumber: dict[int, int] = {}  # message id -> puzzle_no from the image
            to_insert: list[tuple] = []  # (puzzle_no, user_id, guesses, hard, msg)
            grids: list[tuple] = []  # (puzzle_no, user_id, grid)
            new_players: dict[int, object] = {}  # user_id -> earliest msg
            skipped_total = 0

            async for msg in channel.history(limit=None, oldest_first=True):
                if msg.author.id != self.cfg.wordle_app_id:
                    continue
                parsed = await parse_message(msg)
                if parsed is None:
                    continue
                old_no = stored_no.get(msg.id)
                puzzle_no = parsed.puzzle_no
                if parsed.from_date:
                    # The date alone may name the wrong puzzle: keep what is stored.
                    print(
                        f"  ! message {msg.id}: puzzle number unreadable, "
                        f"{'skipped' if old_no is None else f'kept as {old_no}'}",
                        flush=True,
                    )
                    if old_no is None:
                        continue
                    puzzle_no = old_no
                elif old_no not in (None, puzzle_no):
                    renumber[msg.id] = puzzle_no
                    print(f"  ~ message {msg.id}: puzzle {old_no} -> {puzzle_no}", flush=True)
                async with self.sessionmaker() as session:
                    submissions, skipped = await resolve_message(parsed, guild, session)
                for outcome in skipped:
                    skipped_total += 1
                    print(
                        f"  ! puzzle {puzzle_no}: unresolved @{outcome.name} "
                        f"({outcome.source}, candidates={outcome.candidates})",
                        flush=True,
                    )
                messages.append((puzzle_no, submissions, msg))

            existing_pairs = {(renumber.get(mid, no), uid) for no, uid, mid in stored}
            processed_nos = {renumber.get(mid, no) for mid, no in processed.items()}
            unmarked: dict[int, int] = {}  # puzzle_no -> message id
            for puzzle_no, submissions, msg in messages:
                if puzzle_no not in processed_nos:
                    unmarked.setdefault(puzzle_no, msg.id)
                for s in submissions:
                    if s.grid:
                        grids.append((puzzle_no, s.user_id, s.grid))
                    if (puzzle_no, s.user_id) in existing_pairs:
                        continue
                    existing_pairs.add((puzzle_no, s.user_id))
                    to_insert.append((puzzle_no, s.user_id, s.guesses, s.hard_mode, msg))
                    if s.user_id not in known_players and s.user_id not in new_players:
                        new_players[s.user_id] = msg

            print(
                f"\n# Messages to renumber: {len(renumber)}, "
                f"puzzles to mark processed: {len(unmarked)}, grids: {len(grids)}\n"
                f"# Missing submissions to insert: {len(to_insert)} "
                f"(new players: {len(new_players)}, unresolved skipped: {skipped_total})",
                flush=True,
            )
            for puzzle_no, user_id, guesses, hard, _ in to_insert:
                print(f"  + puzzle {puzzle_no}: user {user_id} guesses={guesses} hard={hard}")

            if not self.apply:
                print("\n# PREVIEW only — re-run with --apply to write, then recompute_elo.")
                return

            async with self.sessionmaker() as session:
                rows = [
                    row
                    for model in (Submission, ProcessedPuzzle)
                    for row in await session.scalars(
                        select(model).where(model.source_message_id.in_(renumber))
                    )
                ]
                await session.execute(
                    delete(SubmissionGrid).where(
                        SubmissionGrid.puzzle_no.in_({row.puzzle_no for row in rows})
                    )
                )
                # Via negative numbers: a target may still be held by a row that
                # is itself about to move.
                for row in rows:
                    row.puzzle_no = -row.puzzle_no
                await session.flush()
                for row in rows:
                    row.puzzle_no = renumber[row.source_message_id]
                await session.flush()

                for puzzle_no, message_id in unmarked.items():
                    session.add(
                        ProcessedPuzzle(
                            puzzle_no=puzzle_no,
                            source_message_id=message_id,
                            processed_at=datetime.now(timezone.utc),
                        )
                    )
                for puzzle_no, user_id, grid in grids:
                    await session.merge(
                        SubmissionGrid(puzzle_no=puzzle_no, user_id=user_id, grid=grid)
                    )
                for uid, msg in new_players.items():
                    if await session.get(Player, uid) is None:
                        session.add(
                            Player(user_id=uid, elo=ELO_INITIAL, first_seen_at=msg.created_at)
                        )
                for puzzle_no, user_id, guesses, hard, msg in to_insert:
                    session.add(
                        Submission(
                            puzzle_no=puzzle_no,
                            user_id=user_id,
                            guesses=guesses,
                            hard_mode=int(hard),
                            source_message_id=msg.id,
                            submitted_at=msg.created_at,
                        )
                    )
                await session.commit()

            print(
                f"\n# Done. Inserted {len(to_insert)} submissions, "
                f"created {len(new_players)} players."
            )
            print("# Next: python -m wordle_elo.scripts.recompute_elo")
        finally:
            await self.close()


def main():
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    p = argparse.ArgumentParser()
    p.add_argument("--channel-id", type=int)
    p.add_argument("--apply", action="store_true", help="Write to the DB (default: preview)")
    args = p.parse_args()

    cfg = bootstrap()
    channel_id = args.channel_id or cfg.wordle_channel_id
    client = RepairClient(cfg, channel_id, args.apply)
    asyncio.run(client.start(cfg.discord_bot_token))


if __name__ == "__main__":
    main()
