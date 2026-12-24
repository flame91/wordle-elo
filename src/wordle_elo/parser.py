"""Parser for Discord Wordle Activity 'yesterday's results' messages.

Target message shape (sample):

    Your group is on a 151 day streak! 🔥🔥🔥 Here are yesterday's results:
    👑 3/6: <@111> <@222> <@333>
    4/6: <@444>
    5/6: <@555>

The puzzle number ("Wordle No. 1783") is usually only drawn in the attached
preview.png, so it comes from the first of: message/embed text, that image, the
post date.

The bot only feeds messages from WORDLE_APP_ID through this parser, so we don't
guard against false matches from human chat.
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from .preview import read_preview

log = logging.getLogger(__name__)

# Capture everything after the colon to end of line, then pull out both real
# mentions (<@id>) and plain-text @names. Wordle Activity renders some users as
# plain text instead of a mention, and mixed lines like "JohnDoe <@333>" used to
# fail to match at all under the old mentions-only pattern.
LINE_RE = re.compile(
    r"(?P<guesses>[1-6X])/6(?P<hard>\*?)\s*:\s*(?P<users>.+)",
    re.MULTILINE,
)
USER_RE = re.compile(r"<@!?(\d+)>")
# A mention, or failing that a plain-text @name.
ENTRY_RE = re.compile(USER_RE.pattern + r"|@([^\s<@>]+)")
PUZZLE_RE = re.compile(r"Wordle\s*(?:No\.?|#)\s*([\d,]+)", re.IGNORECASE)

X_FAIL_GUESSES = 7  # internal representation for X/6 (failed)

# Date-based puzzle-number fallback for messages whose image can't be read.
# Overridden at startup via `configure()`.
EPOCH_DATE = date(2021, 6, 19)
TZ = ZoneInfo("Asia/Seoul")


def configure(*, epoch_date: date | None = None, tz_name: str | None = None) -> None:
    """Override module-level date-fallback knobs. Called from `config.bootstrap()`."""
    global EPOCH_DATE, TZ
    if epoch_date is not None:
        EPOCH_DATE = epoch_date
    if tz_name is not None:
        TZ = ZoneInfo(tz_name)


def _puzzle_no_from_created_at(created_at: datetime) -> int:
    """Wordle Activity usually posts the day after the puzzle, so the puzzle date
    is taken as (message's local calendar date) - 1 day. Off by one when the
    results are posted late or before midnight.
    """
    local_date = created_at.astimezone(TZ).date()
    return (local_date - timedelta(days=1) - EPOCH_DATE).days


@dataclass(frozen=True)
class ParsedSubmission:
    user_id: int
    guesses: int  # 1..6 = solved in N, 7 = failed (X/6)
    hard_mode: bool
    grid: str | None = None  # see preview.read_preview

    @property
    def won(self) -> bool:
        return self.guesses <= 6


@dataclass(frozen=True)
class UnresolvedSubmission:
    """A result-line entry that gave us a plain-text @name but no snowflake.
    The name still needs to be resolved to a user_id (see `resolve.py`)."""

    name: str
    guesses: int  # 1..6 = solved in N, 7 = failed (X/6)
    hard_mode: bool
    grid: str | None = None


@dataclass(frozen=True)
class ParsedMessage:
    puzzle_no: int
    submissions: tuple[ParsedSubmission, ...]
    unresolved: tuple[UnresolvedSubmission, ...] = ()
    from_date: bool = False  # puzzle_no is only a guess from the post date


def _extract_puzzle_no(*texts: str) -> int | None:
    for t in texts:
        if not t:
            continue
        m = PUZZLE_RE.search(t)
        if m:
            return int(m.group(1).replace(",", ""))
    return None


def _parse_lines(content: str) -> list[ParsedSubmission | UnresolvedSubmission]:
    """Every player in message order, which is also the card order in the image."""
    entries: list[ParsedSubmission | UnresolvedSubmission] = []
    seen: set[int | str] = set()
    for m in LINE_RE.finditer(content):
        token = m.group("guesses")
        guesses = X_FAIL_GUESSES if token == "X" else int(token)
        hard = bool(m.group("hard"))
        for uid, name in ENTRY_RE.findall(m.group("users")):
            key = int(uid) if uid else name.casefold()
            if key in seen:
                continue
            seen.add(key)
            entries.append(
                ParsedSubmission(int(uid), guesses, hard) if uid
                else UnresolvedSubmission(name, guesses, hard)
            )
    return entries


def _grid_fits(grid: str, guesses: int) -> bool:
    rows = grid.split()
    solved = [row == "ggggg" for row in rows]
    if guesses == X_FAIL_GUESSES:
        return len(rows) == 6 and not any(solved)
    return len(rows) == guesses and solved[-1] and not any(solved[:-1])


def _attach_grids(entries: list, grids: list[str]) -> list:
    """Pair grids with players, or leave every grid out if anything disagrees.

    The image sometimes omits X/6 players. The solvers come first, so they still
    pair up, but whose X grid is shown is then unknown and none is kept.
    """
    solvers = sum(e.guesses != X_FAIL_GUESSES for e in entries)
    if not (
        solvers <= len(grids) <= len(entries)
        and all(_grid_fits(g, e.guesses) for e, g in zip(entries, grids))
    ):
        return entries
    known = len(grids) if len(grids) == len(entries) else solvers
    return [replace(e, grid=g) for e, g in zip(entries[:known], grids)] + entries[known:]


def parse_text(
    content: str,
    embed_texts: list[str] | None = None,
    fallback_puzzle_no: int | None = None,
    image_puzzle_no: int | None = None,
    grids: list[str] | None = None,
) -> ParsedMessage | None:
    """Pure parsing entrypoint — kept free of discord.py dependencies for unit tests."""
    entries = _parse_lines(content or "")
    if not entries:
        return None
    puzzle_no = _extract_puzzle_no(content or "", *(embed_texts or []))
    if puzzle_no is None:
        puzzle_no = image_puzzle_no
    from_date = puzzle_no is None
    if from_date:
        puzzle_no = fallback_puzzle_no
    if puzzle_no is None:
        return None
    entries = _attach_grids(entries, grids or [])
    return ParsedMessage(
        puzzle_no,
        tuple(e for e in entries if isinstance(e, ParsedSubmission)),
        tuple(e for e in entries if isinstance(e, UnresolvedSubmission)),
        from_date,
    )


def collect_embed_texts(message) -> list[str]:
    """Pull every candidate text field out of a discord.py Message's embeds."""
    out: list[str] = []
    for emb in getattr(message, "embeds", []) or []:
        for attr in ("title", "description"):
            v = getattr(emb, attr, None)
            if v:
                out.append(v)
        author = getattr(emb, "author", None)
        if author and getattr(author, "name", None):
            out.append(author.name)
        footer = getattr(emb, "footer", None)
        if footer and getattr(footer, "text", None):
            out.append(footer.text)
        for f in getattr(emb, "fields", []) or []:
            if getattr(f, "name", None):
                out.append(f.name)
            if getattr(f, "value", None):
                out.append(f.value)
        for img_attr in ("image", "thumbnail"):
            img = getattr(emb, img_attr, None)
            if img and getattr(img, "url", None):
                out.append(img.url)
    return out


async def _read_image(message) -> tuple[int | None, list[str]]:
    """Puzzle number and grids from the attached preview. Never raises: scoring
    only needs the text."""
    for attachment in getattr(message, "attachments", None) or []:
        try:
            async with asyncio.timeout(30):
                data = await attachment.read()
            return await asyncio.to_thread(read_preview, data)
        except Exception:
            log.exception("Failed to read the image of message %s", message.id)
    return None, []


async def parse_message(message) -> ParsedMessage | None:
    if not LINE_RE.search(message.content or ""):
        return None  # not a results message: skip the download
    image_puzzle_no, grids = await _read_image(message)
    fallback = None
    created_at = getattr(message, "created_at", None)
    if created_at is not None:
        fallback = _puzzle_no_from_created_at(created_at)
    return parse_text(
        message.content or "",
        collect_embed_texts(message),
        fallback_puzzle_no=fallback,
        image_puzzle_no=image_puzzle_no,
        grids=grids,
    )
