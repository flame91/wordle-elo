"""Badges, derived on demand from the submission log. Nothing is stored: every
badge is dated by the puzzle at which a player first met its condition.

A "day" is one entry in the ordered list of processed puzzles, so puzzles the bot
never saw don't count as absences.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from sqlalchemy import select

from .models import ProcessedPuzzle, Submission, SubmissionGrid
from .parser import X_FAIL_GUESSES

GOLD, SILVER, BRONZE = TIERS = ("Gold", "Silver", "Bronze")


@dataclass(frozen=True)
class Badge:
    name: str
    tier: str  # how hard it is to get
    kind: str
    how: str


# Grouped by kind, easiest first: /badge shows them in this order.
BADGES = (
    ON_FIRE := Badge("On Fire", BRONZE, "Win streak",
                     "Solve 10 games in a row"),
    UNSTOPPABLE := Badge("Unstoppable", BRONZE, "Win streak",
                         "Solve 20 games in a row"),
    UNTOUCHABLE := Badge("Untouchable", SILVER, "Win streak",
                         "Solve 50 games in a row"),
    LEGENDARY := Badge("Legendary", GOLD, "Win streak",
                       "Solve 100 games in a row"),
    SLUMP := Badge("Slump", BRONZE, "Losing streak",
                   "Fail 2 games in a row"),
    COLD_STREAK := Badge("Cold Streak", SILVER, "Losing streak",
                         "Fail 3 games in a row"),
    ROCK_BOTTOM := Badge("Rock Bottom", GOLD, "Losing streak",
                         "Fail 5 games in a row"),
    REGULAR := Badge("Regular", BRONZE, "Attendance",
                     "Play 30 days in a row"),
    DEVOTED := Badge("Devoted", SILVER, "Attendance",
                     "Play 100 days in a row"),
    PERFECT_YEAR := Badge("Perfect Year", GOLD, "Attendance",
                          "Play 365 days in a row"),
    LONG_TIME := Badge("Long Time No See", BRONZE, "Comeback",
                       "Come back after missing 30+ days"),
    BACK_FROM_DEAD := Badge("Back from the Dead", SILVER, "Comeback",
                            "Come back after missing 100+ days"),
    UNLUCKY := Badge("Unlucky", SILVER, "Special",
                     "Get 5+ rows of exactly 4 greens in one game"),
    ERASER := Badge("Eraser", SILVER, "Special",
                    "Get 3+ all-gray rows in one game"),
    CLOCKWORK := Badge("Clockwork", SILVER, "Special",
                       "Solve in the same number of guesses 5 days in a row"),
    HOLE_IN_ONE := Badge("Hole in One", GOLD, "Special",
                         "Solve on the first guess"),
    MELLOW_YELLOW := Badge("Mellow Yellow", GOLD, "Special",
                           "Get a row of 5 yellows"),
    LONE_SURVIVOR := Badge("Lone Survivor", GOLD, "Special",
                           "Be the only solver on a day with 4+ players"),
)


def earned_badges(
    submissions: Iterable[tuple[int, int, int]],
    grids: Mapping[tuple[int, int], str],
    processed: Iterable[int],
) -> dict[int, dict[Badge, int]]:
    """{user_id: {badge: puzzle it was first earned at}}.

    submissions are (puzzle_no, user_id, guesses); grids are keyed by
    (puzzle_no, user_id).
    """
    submissions = sorted(submissions)
    day_of = {
        puzzle: day
        for day, puzzle in enumerate(sorted({*processed, *(s[0] for s in submissions)}))
    }
    by_puzzle: dict[int, list[int]] = defaultdict(list)
    by_user: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for puzzle, user, guesses in submissions:
        by_puzzle[puzzle].append(guesses)
        by_user[user].append((puzzle, guesses))

    earned: dict[int, dict[Badge, int]] = {}
    for user, games in by_user.items():
        first = earned[user] = {}
        wins = losses = attended = same = 0
        prev_day = prev_guesses = None
        for puzzle, guesses in games:
            day, won = day_of[puzzle], guesses < X_FAIL_GUESSES
            missed = day - prev_day - 1 if prev_day is not None else 0
            wins, losses = (wins + 1, 0) if won else (0, losses + 1)
            if missed:
                attended = same = 0
            attended += 1
            same = same + 1 if guesses == prev_guesses else 1
            solvers = sum(g < X_FAIL_GUESSES for g in by_puzzle[puzzle])
            rows = grids.get((puzzle, user), "").split()

            met = {
                ON_FIRE: wins >= 10,
                UNSTOPPABLE: wins >= 20,
                UNTOUCHABLE: wins >= 50,
                LEGENDARY: wins >= 100,
                SLUMP: losses >= 2,
                COLD_STREAK: losses >= 3,
                ROCK_BOTTOM: losses >= 5,
                REGULAR: attended >= 30,
                DEVOTED: attended >= 100,
                PERFECT_YEAR: attended >= 365,
                LONG_TIME: missed >= 30,
                BACK_FROM_DEAD: missed >= 100,
                HOLE_IN_ONE: guesses == 1,
                MELLOW_YELLOW: "yyyyy" in rows,
                UNLUCKY: sum(row.count("g") == 4 for row in rows) >= 5,
                ERASER: rows.count(".....") >= 3,
                LONE_SURVIVOR: won and solvers == 1 and len(by_puzzle[puzzle]) >= 4,
                CLOCKWORK: won and same >= 5,
            }
            for badge, ok in met.items():
                if ok:
                    first.setdefault(badge, puzzle)
            prev_day, prev_guesses = day, guesses
    return earned


async def load_badges(session) -> dict[int, dict[Badge, int]]:
    """`earned_badges` for everyone, from the DB."""
    subs = await session.execute(
        select(Submission.puzzle_no, Submission.user_id, Submission.guesses)
    )
    grids = await session.execute(select(SubmissionGrid))
    processed = await session.execute(select(ProcessedPuzzle.puzzle_no))
    return earned_badges(
        [tuple(row) for row in subs],
        {(g.puzzle_no, g.user_id): g.grid for g in grids.scalars()},
        processed.scalars(),
    )
