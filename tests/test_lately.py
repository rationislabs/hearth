"""Checks for shared tracking: every "played" and "asked" leaves a dated row,
and /us Lately reads dates, dinners, games, questions and books back as one list.

    ./hearth/.venv/bin/python tests/test_lately.py
"""
import asyncio
import datetime as dt

import reflex as rx
from sqlmodel import Session, select

import _db  # first: never the real hearth.db
_db.migrate()

from hearth.core.models import (AskLog, Book, ConvoQuestion, CookLog, DateEntry,  # noqa: E402
                               Game, GamePlay, Place, Recipe)
from hearth.core.state import ENGINE              # noqa: E402
from hearth.pages import us as US                 # noqa: E402
from hearth.pages.convo import ConvoState         # noqa: E402
from hearth.pages.games import GameState          # noqa: E402
from hearth.pages.home import HomeState           # noqa: E402

TODAY = dt.date.today()


def _seed() -> dict[str, int]:
    with Session(ENGINE) as s:
        rows = {"game": Game(name="zz-lately Cards"),
                "q": ConvoQuestion(text="zz-lately What made you laugh today?"),
                "place": Place(name="zz-lately Café", list_name="Want to go", source="test"),
                "recipe": Recipe(name="zz-lately Dal", slug="zz-lately-dal")}
        s.add_all(rows.values())
        s.commit()
        ids = {k: r.id for k, r in rows.items()}
        s.add_all([DateEntry(place_id=ids["place"], went_on=TODAY),
                   DateEntry(place_text="zz-lately picnic", went_on=TODAY - dt.timedelta(days=2)),
                   CookLog(recipe_id=ids["recipe"], cooked_on=TODAY),
                   Book(name="zz-lately Novel", shelf="read", finished_on=TODAY),
                   # Older than the window and last month: in neither list.
                   CookLog(recipe_id=ids["recipe"], cooked_on=TODAY - dt.timedelta(days=70))])
        s.commit()
    return ids


def _logs(model, col, rid) -> int:
    with Session(ENGINE) as s:
        return len(s.exec(select(model).where(col == rid)).all())


def test_both_played_buttons_leave_a_dated_row(ids):
    GameState(_reflex_internal_init=True).played(ids["game"])
    hs = HomeState(_reflex_internal_init=True)
    hs._game = {"id": ids["game"], "name": "zz-lately Cards"}
    hs.done("play")
    with Session(ENGINE) as s:
        plays = s.exec(select(GamePlay).where(GamePlay.game_id == ids["game"])).all()
        assert [p.played_on for p in plays] == [TODAY, TODAY]
        assert s.get(Game, ids["game"]).played_count == 2, "the count moves with the log"


def test_asking_logs_and_unticking_undoes_only_the_latest(ids):
    cs = ConvoState(_reflex_internal_init=True)
    cs.toggle_asked(ids["q"])                     # asked
    assert _logs(AskLog, AskLog.question_id, ids["q"]) == 1
    cs.toggle_asked(ids["q"])                     # un-ticked: an undo
    assert _logs(AskLog, AskLog.question_id, ids["q"]) == 0
    hs = HomeState(_reflex_internal_init=True)
    hs._question = {"id": ids["q"]}
    hs.done("ask")                                # Tonight's "done"
    assert _logs(AskLog, AskLog.question_id, ids["q"]) == 1


def test_lately_unions_every_log(ids):
    with Session(ENGINE) as s:
        mine = [e for e in US.lately(s, TODAY) if "zz-lately" in e[2]]
    kinds = sorted(k for _, k, _ in mine)
    assert kinds == ["ask", "cook", "date", "date", "play", "play", "read"], kinds
    assert (TODAY, "date", "zz-lately Café") in mine, "a wishlist date shows the place name"
    assert (TODAY - dt.timedelta(days=2), "date", "zz-lately picnic") in mine
    assert all(d >= TODAY - dt.timedelta(days=40) for d, _, _ in mine), "old rows stay out"
    assert [d for d, _, _ in mine] == sorted((d for d, _, _ in mine), reverse=True)


def test_a_question_rebuilt_away_still_counts():
    """import_convo.py rebuilds the question table: the log has no foreign key."""
    with Session(ENGINE) as s:
        s.add(AskLog(question_id=987654, asked_on=TODAY))
        s.commit()
        assert (TODAY, "ask", "a question") in US.lately(s, TODAY)


def test_month_line():
    dec = dt.date(2026, 12, 11)
    ev = [(dec, "date", "a"), (dt.date(2026, 12, 1), "date", "b"),
          (dec, "play", "c"), (dt.date(2026, 11, 30), "cook", "d")]
    assert US.month_line(ev, dec) == "December: 2 dates · 1 game"
    assert US.month_line([], dec) == ""


def test_lately_reaches_back_to_a_given_day(ids):
    with Session(ENGINE) as s:
        mine = [e for e in US.lately(s, TODAY, since=TODAY - dt.timedelta(days=80))
                if "zz-lately" in e[2]]
    assert (TODAY - dt.timedelta(days=70), "cook", "zz-lately Dal") in mine


def test_year_grid():
    dec = dt.date(2026, 12, 11)
    ev = [(dec, "cook", "a")] * 11 + [(dt.date(2026, 1, 3), "date", "b"),
                                      (dt.date(2025, 12, 31), "date", "too old")]
    g = US.year_grid(ev, dec)
    assert len(g) == 13 * (1 + len(US.DID)), "a header row, then one row per kind"
    assert [c["text"] for c in g[1:13]] == ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                                           "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    row = {g[i]["text"]: g[i + 1:i + 13] for i in range(13, len(g), 13)}
    assert set(row) == {"dates", "dinners", "games", "questions", "books"}
    assert row["dinners"][11]["text"] == "●" * US.YEAR_DOTS + "+3"
    assert row["dinners"][11]["label"] == "11 dinners cooked in December 2026"
    assert row["dates"][0]["text"] == "●" and row["dates"][0]["label"] == "1 date in January 2026"
    assert row["games"][5] == {"text": "", "hue": US.DID["play"][1],
                               "label": "no games in June 2026", "cls": "year-cell"}
    jan = US.year_grid([], dt.date(2027, 1, 5))
    assert [c["text"] for c in jan[1:13]][:2] == ["Feb", "Mar"], "a rolling 12 months"


def test_us_page_prints_each_day_once():
    root = rx.State(_reflex_internal_init=True)
    us = root.get_substate(US.UsState.get_full_name().split(".")[1:])
    asyncio.run(us.load())
    today = [r for r in us.did if r["name"].startswith("zz-lately")]
    assert today and today[0]["day"] != "", "the first row of a day carries the day"
    assert us.month.startswith(f"{TODAY:%B}: ")
    labels = [r["day"] for r in us.did if r["day"]]
    assert len(labels) == len(set(labels)), "each day printed once"
    dal = [c for c in us.year if c["label"].startswith("1 dinner cooked in ")]
    assert any(f"{TODAY - dt.timedelta(days=70):%B %Y}" in c["label"] for c in dal), \
        "the year view reaches past the 30-day list"


if __name__ == "__main__":
    ids = _seed()
    for fn in (test_both_played_buttons_leave_a_dated_row,
               test_asking_logs_and_unticking_undoes_only_the_latest,
               test_lately_unions_every_log, test_lately_reaches_back_to_a_given_day):
        fn(ids)
        print(f"  ok  {fn.__name__}")
    for fn in (test_a_question_rebuilt_away_still_counts, test_month_line, test_year_grid,
               test_us_page_prints_each_day_once):
        fn()
        print(f"  ok  {fn.__name__}")
    print("lately checks passed")
