from wordle_elo.badges import BADGES, earned_badges
from wordle_elo.leaderboard import format_badge_holders_embed, format_badges_embed

X = 7


def _earned(guesses, *, start=1, processed=(), grids=None):
    """Badges of user 1, who played consecutive puzzles; None skips a day."""
    subs = [(start + i, 1, g) for i, g in enumerate(guesses) if g is not None]
    days = {*processed, *range(start, start + len(guesses))}
    badges = earned_badges(subs, {(p, 1): g for p, g in (grids or {}).items()}, days)
    return {b.name: puzzle for b, puzzle in badges[1].items()}


def test_streaks_survive_absence_but_attendance_does_not():
    assert _earned([3, 4] * 4 + [None] + [3, 4]) == {"On Fire": 11}
    assert _earned([X, None, X]) == {"Slump": 3}
    assert "Regular" not in _earned([3, 4] * 14 + [None] + [3, 4])
    assert _earned([3, 4] * 15)["Regular"] == 30


def test_losing_streak_tiers_are_dated_at_first_reach():
    assert _earned([X] * 6) == {"Slump": 2, "Cold Streak": 3, "Rock Bottom": 5}


def test_absence_counts_processed_puzzles_only():
    assert _earned([3] + [None] * 30 + [3]) == {"Long Time No See": 32}
    assert _earned([3] + [None] * 29 + [3]) == {}
    # Bot outage: puzzles 2..99 were never processed, so nobody missed them.
    assert earned_badges([(1, 1, 3), (100, 1, 3)], {}, [1, 100]) == {1: {}}


def test_outage_does_not_break_attendance():
    puzzles = [*range(1, 16), *range(50, 65)]
    badges = earned_badges([(p, 1, 3 + p % 2) for p in puzzles], {}, puzzles)
    assert {b.name: p for b, p in badges[1].items()}["Regular"] == 64


def test_clockwork_needs_the_same_win_on_consecutive_days():
    assert _earned([4] * 5) == {"Clockwork": 5}
    assert _earned([4, 4, None, 4, 4, 4]) == {}
    assert "Clockwork" not in _earned([X] * 5)


def test_hole_in_one_keeps_the_first_date():
    assert _earned([1, 3, 1]) == {"Hole in One": 1}


def test_grid_badges():
    assert _earned([3, 3], grids={1: "yyyyy .gg.. ggggg"}) == {"Mellow Yellow": 1}
    assert _earned([4], grids={1: "..... ..... ..... ggggg"}) == {"Eraser": 1}
    assert _earned([6], grids={1: "gggg. " * 5 + "ggggg"}) == {"Unlucky": 1}
    assert _earned([5], grids={1: "gggg. " * 4 + "ggggg"}) == {}


def test_lone_survivor_needs_four_players():
    def solo(players):
        return earned_badges([(1, 1, 6), *((1, u, X) for u in range(2, players + 1))], {}, [1])

    assert [b.name for b in solo(4)[1]] == ["Lone Survivor"]
    assert solo(4)[2] == {}
    assert solo(3)[1] == {}


def test_badges_embed_explains_every_badge_within_limits():
    for earned in ({}, {b: 2013 for b in BADGES}):
        embed = format_badges_embed("n" * 32, earned)
        assert all(f"**{b.name}** — {b.how}" in embed.description for b in BADGES)
        assert len(embed.description) <= 4096
    assert "⬜" not in embed.description


def test_embed_keeps_a_kind_together_whether_earned_or_not():
    text = format_badges_embed("x", {BADGES[0]: 1594}).description
    group = next(g for g in text.split("\n\n") if "Win streak" in g).splitlines()[1:]
    assert [line[0] for line in group] == ["✅", "⬜", "⬜", "⬜"]
    assert group[0].endswith("No. 1594")
    assert text.count("__") == 2 * len({b.kind for b in BADGES})


def test_holders_embed_lists_first_to_earn_first():
    first, second = BADGES[:2]
    text = format_badge_holders_embed(
        {1: {first: 20}, 2: {first: 10}, 3: {}}, {1: "alice"}
    ).description
    assert f"**{first.name}** (2) — <@2>, alice" in text
    assert f"**{second.name}** (0) — Nobody yet" in text
    assert all(f"**{b.name}**" in text for b in BADGES)
