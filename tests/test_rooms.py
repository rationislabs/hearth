"""Checks for the four rooms: the vote deck's order and dealing (pages/us.py),
the Home and Me lines (pages/rooms.py), and that each new route renders what it
is for.

    ./hearth/.venv/bin/python tests/test_rooms.py
"""
import asyncio
import datetime as dt

import reflex as rx
from sqlmodel import Session, select              # noqa: E402

import _db  # first: never the real hearth.db
_db.migrate()

from hearth.core import verdicts as V             # noqa: E402
from hearth.core.models import Chore, Game, Place, Recipe, Title, Verdict  # noqa: E402
from hearth.core.profile import ProfileState      # noqa: E402
from hearth.core.state import ENGINE              # noqa: E402
from hearth.pages import rooms as RO              # noqa: E402
from hearth.pages import us as US                 # noqa: E402


def test_the_deck_skips_my_votes_and_leads_with_the_others_yes():
    c = [("place", 1), ("place", 2), ("title", 3), ("recipe", 4), ("place", 5)]
    held = {("place", 1): {"1": "up"},                    # I voted: gone
            ("title", 3): {"2": "down"},                  # their no: last
            ("recipe", 4): {"2": "up"},                   # their yes: first
            ("place", 5): {"2": "mid"}}                   # their maybe: second
    q = US.queue(c, held, "1")
    assert ("place", 1) not in q
    assert q[0] == ("recipe", 4) and q[1] == ("place", 5) and q[-1] == ("title", 3)
    assert q == US.queue(c, held, "1"), "the order must be stable for Undo"


def _seed(s: Session) -> dict[str, int]:
    rows = {"place": Place(name="zz Café", list_name="Want to go", country="AT", source="test"),
            "seen": Place(name="zz Been there", list_name="Want to go", country="AT",
                          source="test", visited=True),
            "title": Title(name="zz Film", medium="movie", source="test"),
            "recipe": Recipe(name="zz Soup", slug="zz-soup", source_url=""),
            "game": Game(name="zz Cards"),
            "spicy": Game(name="zz Spicy", spicy=True)}
    for r in rows.values():
        s.add(r)
    s.commit()
    return {k: r.id for k, r in rows.items()}


def _states():
    root = rx.State(_reflex_internal_init=True)
    us = root.get_substate(US.UsState.get_full_name().split(".")[1:])
    me = root.get_substate(ProfileState.get_full_name().split(".")[1:])
    return us, me


def test_the_deck_deals_for_the_picked_person_and_finds_matches():
    with Session(ENGINE) as s:
        ids = _seed(s)
    V.write("recipe", ids["recipe"], "2", V.UP)            # the other one's yes
    try:
        us, me = _states()
        me.me = ""
        asyncio.run(us.load())
        assert not us.has_card and us.me == "", "nobody picked, no deck"
        me.me = "1"
        asyncio.run(us.load())
        assert us.card["title"] == "zz Soup", "their yes comes first"
        assert "left to vote on" in us.tally
        dealt = set()
        while us.has_card:
            dealt.add(us.card["title"])
            asyncio.run(us.vote(V.UP))
        assert "zz Been there" not in dealt and "zz Spicy" not in dealt, \
            "a visited place and a spicy game are never dealt"
        assert {m["name"] for m in us.matches} == {"zz Soup"}
        asyncio.run(us.undo())
        assert us.has_card, "undo puts the last card back"
        card = (us.card["kind"], int(us.card["id"]))
        me.me = "2"                     # the header switched person after the deal
        asyncio.run(us.vote(V.DOWN))
        assert V.read(card[0], [card[1]])[card[1]].get("2") != V.DOWN, \
            "a card dealt for one person is never voted as the other"
    finally:
        with Session(ENGINE) as s:
            for v in s.exec(select(Verdict)).all():
                s.delete(v)
            for model, key in ((Place, "place"), (Place, "seen"), (Title, "title"),
                               (Recipe, "recipe"), (Game, "game"), (Game, "spicy")):
                s.delete(s.get(model, ids[key]))
            s.commit()


def test_home_and_me_lines_compute_and_link():
    with Session(ENGINE) as s:
        home = RO.home_lines(s, dt.date.today())
        me = RO.me_lines(s, dt.date.today())
    assert {"Bills", "Budget", "Plants", "Chores", "Dinners", "Shopping"} <= {r["title"] for r in home}
    assert {"Carry on with", "Reading", "Fitness today"} <= {r["title"] for r in me}
    for r in home + me:
        assert r["href"].startswith("/") and r["line"], r


def test_home_chores_line_names_what_is_due():
    today = dt.date.today()
    with Session(ENGINE) as s:
        made = [Chore(name="zz Due chore", every_days=1, last_done=today - dt.timedelta(days=2))]
        made += [Chore(name=f"zz Due {i}", every_days=1) for i in range(3)]
        s.add_all(made)
        s.commit()
        try:
            line = next(r for r in RO.home_lines(s, today) if r["title"] == "Chores")
            assert line["hot"] and line["href"] == "/household#chores"
            assert line["line"].startswith("due: zz Due chore, "), "most late first"
            assert line["line"].endswith(" and 1 more"), line["line"]
        finally:
            for c in made:
                s.delete(c)
            s.commit()
        line = next(r for r in RO.home_lines(s, today) if r["title"] == "Chores")
        assert not line["hot"] and line["line"] in ("nothing due", "none saved yet")


def test_home_budget_line_says_what_is_over():
    from hearth.core.models import BudgetCategory, Spend
    today = dt.date.today()
    with Session(ENGINE) as s:
        line = next(r for r in RO.home_lines(s, today) if r["title"] == "Budget")
        assert not line["hot"] and line["line"] == "no categories yet"
        other = Spend(day=today, cents=300, category_id=None, user_id=1)
        s.add(other)
        s.commit()
        line = next(r for r in RO.home_lines(s, today) if r["title"] == "Budget")
        s.delete(other)
        s.commit()
        assert line["line"] == "€3 spent this month · no categories yet", line["line"]
        cats = [BudgetCategory(name="zz Food", monthly_cents=1000),
                BudgetCategory(name="zz Fun", monthly_cents=5000)]
        s.add_all(cats)
        s.commit()
        made = [Spend(day=today, cents=1500, category_id=cats[0].id, user_id=1),
                Spend(day=today, cents=200, category_id=cats[1].id, user_id=2)]
        s.add_all(made)
        s.commit()
        try:
            line = next(r for r in RO.home_lines(s, today) if r["title"] == "Budget")
            assert line["hot"] and line["href"] == "/admin#budget"
            assert line["line"] == "over: zz Food · €17 of €60 spent", line["line"]
            s.delete(made[0])
            s.commit()
            line = next(r for r in RO.home_lines(s, today) if r["title"] == "Budget")
            assert not line["hot"] and line["line"] == "€2 of €60 spent this month"
            cats[1].monthly_cents = 0                 # no limit: never "over"
            s.add(cats[1])
            s.commit()
            line = next(r for r in RO.home_lines(s, today) if r["title"] == "Budget")
            assert not line["hot"], line["line"]
        finally:
            for row in [*made[1:], *cats]:
                s.delete(row)
            s.commit()


def test_me_checkin_line_is_for_the_picked_person_only():
    from hearth.core.models import CheckIn
    today = dt.date.today()
    with Session(ENGINE) as s:
        line = next(r for r in RO.me_lines(s, today, "") if r["title"] == "Check-in")
        assert not line["hot"] and line["href"] == "/checkin" and "pick" in line["line"]
        row = CheckIn(user_id=2, day=today, mood=4, connection=4, note="private")
        s.add(row)
        s.commit()
        try:
            one = next(r for r in RO.me_lines(s, today, "1") if r["title"] == "Check-in")
            two = next(r for r in RO.me_lines(s, today, "2") if r["title"] == "Check-in")
            assert one["hot"] and one["line"] == "not yet today"
            assert not two["hot"] and two["line"] == "done today"
        finally:
            s.delete(row)
            s.commit()


def test_each_room_renders_what_it_is_for():
    us = str(US.page().render())
    assert "deck-votes" in us and "data-vote" in us and "You both want" in us
    home = str(RO.home_page().render())
    assert "room-line" in home and '"strip-item on"' in home
    assert "room-line" in str(RO.me_page().render())


if __name__ == "__main__":
    for fn in (test_the_deck_skips_my_votes_and_leads_with_the_others_yes,
               test_the_deck_deals_for_the_picked_person_and_finds_matches,
               test_home_and_me_lines_compute_and_link,
               test_home_chores_line_names_what_is_due,
               test_home_budget_line_says_what_is_over,
               test_me_checkin_line_is_for_the_picked_person_only,
               test_each_room_renders_what_it_is_for):
        fn()
        print(f"  ok  {fn.__name__}")
    print("room checks passed")
