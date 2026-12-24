from dataclasses import dataclass, field
from datetime import datetime, timezone

import pytest

from wordle_elo.parser import parse_message, parse_text
from wordle_elo.preview import read_preview

from .preview_image import FakeAttachment, draw_preview

IN_2 = "..y.. ggggg"
IN_3 = "..... .gg.. ggggg"
FAILED = "..... y.... .g... .gg.. .ggg. gggg."


@pytest.mark.parametrize("puzzle_no", [1234, 1567, 1890, 1644])
def test_reads_every_digit(puzzle_no):
    assert read_preview(draw_preview(puzzle_no, []))[0] == puzzle_no


def test_reads_grids_in_card_order_across_rows():
    grids = [IN_2, IN_3, IN_3, "ggggg", FAILED]
    assert read_preview(draw_preview(2010, grids)) == (2010, grids)


def _grids(content, grids):
    parsed = parse_text(content, fallback_puzzle_no=1, grids=grids)
    return (
        {s.user_id: s.grid for s in parsed.submissions},
        {s.name: s.grid for s in parsed.unresolved},
    )


def test_grids_follow_text_order_across_mentions_and_plain_names():
    assert _grids("2/6: @bob <@1>\n3/6: <@2>", ["yyyyy ggggg", IN_2, IN_3]) == (
        {1: IN_2, 2: IN_3}, {"bob": "yyyyy ggggg"},
    )


def test_ambiguous_x_grid_is_dropped_but_solvers_keep_theirs():
    content = "2/6: <@1>\nX/6: <@2> <@3>"
    assert _grids(content, [IN_2, FAILED])[0] == {1: IN_2, 2: None, 3: None}
    assert _grids(content, [IN_2, FAILED, FAILED])[0] == {1: IN_2, 2: FAILED, 3: FAILED}


@pytest.mark.parametrize("grids", [[IN_3, IN_3], [IN_2], [IN_2, FAILED], [IN_2, IN_3, IN_3]])
def test_disagreeing_image_stores_nothing(grids):
    assert _grids("2/6: <@1>\n3/6: <@2>", grids)[0] == {1: None, 2: None}


@dataclass
class _Msg:
    attachments: list
    content: str = "2/6: <@1>"
    id: int = 1
    embeds: list = field(default_factory=list)
    # 2026-12-21 in Seoul -> the date alone says puzzle 2010
    created_at: datetime = datetime(2026, 12, 21, 3, tzinfo=timezone.utc)


async def test_image_number_beats_the_post_date():
    parsed = await parse_message(_Msg([FakeAttachment(draw_preview(2009, [IN_2]))]))
    assert (parsed.puzzle_no, parsed.from_date) == (2009, False)
    assert parsed.submissions[0].grid == IN_2


@pytest.mark.parametrize("data", [None, b"not an image"])
async def test_image_failure_falls_back_to_the_date(data):
    parsed = await parse_message(_Msg([FakeAttachment(data)]))
    assert (parsed.puzzle_no, parsed.from_date) == (2010, True)
    assert parsed.submissions[0].guesses == 2
