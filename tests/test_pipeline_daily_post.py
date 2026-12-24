"""The daily auto-post should attach the full /leaderboard standings (active
players) as a second embed, not just today's submitters."""

from dataclasses import dataclass, field
from datetime import datetime, timezone

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from wordle_elo import pipeline
from wordle_elo.models import Base, ProcessedPuzzle, SubmissionGrid
from wordle_elo.pipeline import process_message

from .preview_image import FakeAttachment, draw_preview


@pytest.fixture
async def sessionmaker():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@dataclass
class _FakeChannel:
    id: int = 1


@dataclass
class _FakeReply:
    id: int
    embeds: list


@dataclass
class _FakeMessage:
    id: int
    content: str
    created_at: datetime
    channel: _FakeChannel = field(default_factory=_FakeChannel)
    embeds: list = field(default_factory=list)
    attachments: list = field(default_factory=list)
    captured: list = field(default_factory=list)

    async def reply(self, embeds=None, embed=None, mention_author=False):
        sent = embeds if embeds is not None else [embed]
        self.captured = sent
        return _FakeReply(id=self.id + 1, embeds=sent)


@dataclass
class _Cfg:
    discord_guild_id: int = 7
    wordle_channel_id: int = 1
    wordle_app_id: int = 42


@dataclass
class _FakeBot:
    sessionmaker: object
    cfg: _Cfg = field(default_factory=_Cfg)

    def get_guild(self, _gid):
        return None

    def get_user(self, _uid):
        return None

    async def fetch_user(self, _uid):
        return None


def _daily_msg(puzzle_no: int) -> _FakeMessage:
    return _FakeMessage(
        id=500,
        content=(
            f"Wordle No. {puzzle_no}\nHere are yesterday's results:\n"
            "3/6: <@1>\n5/6: <@2>\nX/6: <@3>\n"
        ),
        created_at=datetime.now(timezone.utc),
    )


async def test_daily_post_attaches_full_leaderboard_embed(sessionmaker):
    bot = _FakeBot(sessionmaker=sessionmaker)
    msg = _daily_msg(1795)
    await process_message(bot, msg)

    # Two embeds: [0] daily summary, [1] full standings
    assert len(msg.captured) == 2
    daily, board = msg.captured
    assert "Wordle No. 1795" in (daily.title or "")
    assert "Leaderboard" in (board.title or "")
    # The standings embed lists all active players (3 submitters today)
    desc = board.description or ""
    assert desc.count("`#") == 3  # ranks #1..#3 rendered


async def test_silent_processing_posts_nothing(sessionmaker):
    bot = _FakeBot(sessionmaker=sessionmaker)
    msg = _daily_msg(1795)
    await process_message(bot, msg, silent=True)
    assert msg.captured == []


def _yellow_msg(puzzle_no: int, message_id: int) -> _FakeMessage:
    return _FakeMessage(
        id=message_id,
        content="2/6: <@1>",
        created_at=datetime.now(timezone.utc),
        attachments=[FakeAttachment(draw_preview(puzzle_no, ["yyyyy ggggg"]))],
    )


async def test_new_badge_is_congratulated_once(sessionmaker):
    bot = _FakeBot(sessionmaker=sessionmaker)
    first, second = _yellow_msg(1795, 500), _yellow_msg(1796, 600)
    await process_message(bot, first)
    await process_message(bot, second)

    async with sessionmaker() as session:
        assert (await session.get(SubmissionGrid, (1795, 1))).grid == "yyyyy ggggg"
    text = first.captured[1].description
    assert "<@1>" in text and "**Mellow Yellow** (Gold)" in text
    assert len(second.captured) == 2  # no congratulations section


async def test_badge_failure_still_posts_the_leaderboard(sessionmaker, monkeypatch):
    async def boom(_session):
        raise RuntimeError

    monkeypatch.setattr(pipeline, "load_badges", boom)
    msg = _yellow_msg(1795, 500)
    await process_message(_FakeBot(sessionmaker=sessionmaker), msg)
    assert len(msg.captured) == 2


async def test_message_stored_under_its_old_number_is_not_scored_again(sessionmaker):
    async with sessionmaker() as session:
        session.add(
            ProcessedPuzzle(
                puzzle_no=1796, source_message_id=500, processed_at=datetime.now(timezone.utc)
            )
        )
        await session.commit()
    assert await process_message(_FakeBot(sessionmaker=sessionmaker), _yellow_msg(1795, 500)) is None
