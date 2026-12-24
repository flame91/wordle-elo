"""Repairing rows stored under the post date instead of the image's number."""

from datetime import datetime, timezone
from types import SimpleNamespace

from sqlalchemy import select

from wordle_elo.db import init_db, make_engine, make_sessionmaker
from wordle_elo.models import Player, ProcessedPuzzle, Submission, SubmissionGrid
from wordle_elo.scripts.repair_submissions import RepairClient

from .preview_image import FakeAttachment, draw_preview

NOW = datetime(2026, 12, 21, 3, tzinfo=timezone.utc)  # the date says puzzle 2010


def _msg(message_id, user_id, image):
    return SimpleNamespace(
        id=message_id, content=f"2/6: <@{user_id}>", embeds=[], created_at=NOW,
        author=SimpleNamespace(id=42), attachments=[FakeAttachment(image)],
    )


async def _run(db_path, messages, apply):
    engine = make_engine(db_path)

    async def history(**_):
        for m in messages:
            yield m

    async def close():
        await engine.dispose()

    await RepairClient.on_ready(
        SimpleNamespace(
            cfg=SimpleNamespace(discord_guild_id=7, wordle_app_id=42),
            channel_id=1, apply=apply, engine=engine,
            sessionmaker=make_sessionmaker(engine), close=close,
            get_channel=lambda _: SimpleNamespace(name="wordle", history=history),
            get_guild=lambda _: None,
        )
    )


async def _state(db_path):
    engine = make_engine(db_path)
    async with make_sessionmaker(engine)() as session:
        subs = {(s.puzzle_no, s.user_id, s.source_message_id)
                for s in await session.scalars(select(Submission))}
        processed = {(p.puzzle_no, p.source_message_id)
                     for p in await session.scalars(select(ProcessedPuzzle))}
        grids = {(g.puzzle_no, g.user_id) for g in await session.scalars(select(SubmissionGrid))}
    await engine.dispose()
    return subs, processed, grids


async def test_renumbers_inserts_lost_results_and_grids(tmp_path):
    db_path = tmp_path / "wordle.db"
    engine = make_engine(db_path)
    await init_db(engine)
    async with make_sessionmaker(engine)() as session:
        session.add(Player(user_id=1, elo=1000, first_seen_at=NOW))
        session.add(Submission(puzzle_no=2010, user_id=1, guesses=2, source_message_id=100,
                               submitted_at=NOW))
        session.add(ProcessedPuzzle(puzzle_no=2010, source_message_id=100, processed_at=NOW))
        await session.commit()
    await engine.dispose()

    # Both posted on one day: 100 took 2010 from the date, 200 was discarded.
    grid = ["..y.. ggggg"]
    messages = [
        _msg(100, 1, draw_preview(2009, grid)),
        _msg(200, 1, draw_preview(2010, grid)),
        _msg(300, 2, None),  # never stored and unreadable: must not join 2010
    ]
    before = await _state(db_path)
    await _run(db_path, messages, apply=False)
    assert await _state(db_path) == before

    repaired = (
        {(2009, 1, 100), (2010, 1, 200)},
        {(2009, 100), (2010, 200)},
        {(2009, 1), (2010, 1)},
    )
    await _run(db_path, messages, apply=True)
    assert await _state(db_path) == repaired

    # A later run that can't download the images must not undo it.
    await _run(db_path, [_msg(100, 1, None), _msg(200, 1, None)], apply=True)
    assert await _state(db_path) == repaired
