"""Checks for check-ins: one private entry per person per day, the 8-week
trend for its author only, and a partner line that never carries content.

    hearth/.venv/bin/python tests/test_checkin.py
"""
import datetime as dt

import reflex as rx
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select                       # noqa: E402

import _db  # first: never the real hearth.db
_db.migrate()

from hearth.core import household as H                     # noqa: E402
from hearth.core.models import CheckIn                      # noqa: E402
from hearth.core.profile import ProfileState                 # noqa: E402
from hearth.core.state import ENGINE                        # noqa: E402
from hearth.pages import checkin as C                        # noqa: E402

TODAY = dt.date.today()


def wipe():
    with Session(ENGINE) as s:
        for row in s.exec(select(CheckIn)).all():
            s.delete(row)
        s.commit()


def test_one_row_per_person_per_day():
    wipe()
    with Session(ENGINE) as s:
        s.add(CheckIn(user_id=1, day=TODAY, mood=3, connection=4))
        s.commit()
        s.add(CheckIn(user_id=1, day=TODAY, mood=5, connection=5))
        try:
            s.commit()
        except IntegrityError:
            s.rollback()
        else:
            raise AssertionError("a second row for the same person and day was saved")


def test_save_replaces_the_days_entry_and_checks_the_range():
    wipe()
    with Session(ENGINE) as s:
        C.save(s, 1, TODAY, 2, 3, " tired ")
        C.save(s, 1, TODAY, 4, 5, "better")
        rows = s.exec(select(CheckIn)).all()
        assert [(r.mood, r.connection, r.note) for r in rows] == [(4, 5, "better")]
        for mood, conn in ((0, 3), (6, 3), (3, 0), (3, 9)):
            try:
                C.save(s, 1, TODAY, mood, conn, "")
            except ValueError:
                continue
            raise AssertionError((mood, conn))


def test_weekly_averages_only_the_authors_rows_and_leaves_gaps_empty():
    wipe()
    monday = TODAY - dt.timedelta(days=TODAY.weekday())
    with Session(ENGINE) as s:
        C.save(s, 1, monday, 2, 4, "")
        if TODAY != monday:
            C.save(s, 1, TODAY, 4, 4, "")
        C.save(s, 2, TODAY, 1, 1, "")                     # Sam's never counts for Alex
        C.save(s, 1, monday - dt.timedelta(days=14), 5, 5, "")
        weeks = C.weekly(s, 1, TODAY)
    assert len(weeks) == 8 and weeks[-1][0] == monday and weeks[0][0] == monday - dt.timedelta(weeks=7)
    want_mood = 3.0 if TODAY != monday else 2.0
    assert weeks[-1][1:] == (want_mood, 4.0), weeks[-1]
    assert weeks[-2][1:] == (None, None), "a week with no entries is empty, not 0"
    assert weeks[-3][1:] == (5.0, 5.0)


def test_done_today():
    wipe()
    with Session(ENGINE) as s:
        assert C.done_today(s, TODAY) == {1: False, 2: False}
        C.save(s, 2, TODAY, 3, 3, "")
        C.save(s, 1, TODAY - dt.timedelta(days=1), 3, 3, "")
        assert C.done_today(s, TODAY) == {1: False, 2: True}


def test_prompt_changes_by_week_and_is_the_same_all_week():
    monday = dt.date(2026, 11, 30)
    assert C.prompt_for(monday) == C.prompt_for(monday + dt.timedelta(days=6))
    assert C.prompt_for(monday) != C.prompt_for(monday + dt.timedelta(days=7))
    assert len(C.PROMPTS) >= 10


def _states():
    root = rx.State(_reflex_internal_init=True)
    c = root.get_substate(C.CheckinState.get_full_name().split(".")[1:])
    me = root.get_substate(ProfileState.get_full_name().split(".")[1:])
    return c, me


def _load(c):
    import asyncio
    asyncio.run(c.load())


def test_nobody_picked_shows_nothing_and_saves_nothing():
    wipe()
    with Session(ENGINE) as s:
        C.save(s, 1, TODAY, 2, 2, "secret")
    c, me = _states()
    me.me = ""
    _load(c)
    assert not c.picked and not c.entries and c.note == ""
    c.mood, c.connection = 3, 3
    import asyncio
    asyncio.run(c.save_entry())
    assert "pick" in c.notice.lower()
    with Session(ENGINE) as s:
        assert len(s.exec(select(CheckIn)).all()) == 1


def test_state_holds_only_the_picked_persons_rows():
    wipe()
    H.set_names("Alex", "Sam")
    with Session(ENGINE) as s:
        C.save(s, 1, TODAY - dt.timedelta(days=1), 2, 2, "alex note")
        C.save(s, 2, TODAY, 5, 1, "sam note")
    c, me = _states()
    me.me = "1"
    _load(c)
    blob = repr(c.dict())
    assert "alex note" in blob and "sam note" not in blob
    assert c.partner_line == "Sam checked in today"
    assert not any(ch.isdecimal() for ch in c.partner_line), "never the partner's numbers"
    me.me = "2"
    _load(c)                                  # what pick() triggers on /checkin
    blob = repr(c.dict())
    assert "sam note" in blob and "alex note" not in blob
    assert c.mood == 5 and c.connection == 1 and c.note == "sam note", "today's entry prefilled"
    assert c.partner_line == "Alex has not checked in today"


def test_save_entry_records_today_for_the_picked_person():
    wipe()
    c, me = _states()
    me.me = "2"
    _load(c)
    c.mood, c.connection, c.note = 4, 3, "walk by the canal"
    import asyncio
    asyncio.run(c.save_entry())
    with Session(ENGINE) as s:
        row = s.exec(select(CheckIn)).one()
    assert (row.user_id, row.day, row.mood, row.connection) == (2, TODAY, 4, 3)
    assert c.entries and c.entries[0].note == "walk by the canal" and c.saved_today


def test_set_rating_refuses_out_of_range():
    c, _ = _states()
    c.set_rating("mood", 9)
    c.set_rating("connection", "x")
    c.set_rating("other", 3)
    assert c.mood == 0 and c.connection == 0
    c.set_rating("mood", 2)
    assert c.mood == 2


def test_route_nav_and_reload_on_pick():
    import test_pages
    from hearth.core import ui
    assert "CheckinState.load" in test_pages.registration("/checkin")
    us = next(t for t in ui.ROOM_TABS if t[0] == "Us")
    assert ("Check-in", "/checkin") in us[3]
    assert ui.ROOMS["/checkin"] == "private"
    src = (test_pages.SRC / "core/profile.py").read_text()
    assert '"/checkin"' in src and "CheckinState.load" in src


def test_a_stale_tab_after_a_switch_neither_shows_nor_saves_the_old_persons_entry():
    wipe()
    with Session(ENGINE) as s:
        C.save(s, 1, TODAY, 2, 4, "alex today")
    c, me = _states()
    me.me = "1"
    _load(c)
    assert c.owner == "1"
    me.me = "2"                     # switched in another tab: this one only syncs `me`
    import asyncio
    asyncio.run(c.save_entry())
    with Session(ENGINE) as s:
        assert not s.exec(select(CheckIn).where(CheckIn.user_id == 2)).all()
    assert c.owner == "2" and c.note == "" and "switched" in c.notice
    src = str(C.page().render())
    assert "owner" in src, "the private block must be hidden while owner != me"


def test_picking_anywhere_clears_or_reloads_the_checkin_state():
    from hearth.core import profile as P
    for path, want in (("/home", "CheckinState.clear"), ("/me", "CheckinState.clear"),
                       ("/me", "RoomState.load_me"), ("/us", "UsState.load"),
                       ("/checkin", "CheckinState.load")):
        assert want in repr(P.reload_for(path)), (path, P.reload_for(path))
    c, _ = _states()
    c.entries = [C.Entry(day="x", mood="okay", connection="fine", note="old")]
    c.note, c.owner = "old", "1"
    c.clear()
    assert not c.entries and c.note == "" and c.owner == ""


def test_rating_groups_are_labelled_and_the_note_is_capped():
    src = str(C.page().render())
    assert src.count('"group"') >= 2 and "How close do you feel?" in src
    wipe()
    with Session(ENGINE) as s:
        C.save(s, 1, TODAY, 3, 3, "x" * 5000)
        assert len(s.exec(select(CheckIn)).one().note) == C.NOTE_MAX


def test_two_saves_at_once_end_as_one_entry_not_an_error():
    """Another tab inserts today's row between our read and our insert."""
    from sqlalchemy import event
    wipe()
    with Session(ENGINE) as s:
        def race(*_):
            with Session(ENGINE) as other:
                other.add(CheckIn(user_id=1, day=TODAY, mood=1, connection=1, note="other tab"))
                other.commit()
        event.listen(s, "before_flush", race, once=True)
        C.save(s, 1, TODAY, 4, 5, "mine")
    with Session(ENGINE) as s:
        row = s.exec(select(CheckIn).where(CheckIn.user_id == 1)).one()
        assert (row.mood, row.connection, row.note) == (4, 5, "mine")


if __name__ == "__main__":
    try:
        for fn in (test_one_row_per_person_per_day,
                   test_save_replaces_the_days_entry_and_checks_the_range,
                   test_weekly_averages_only_the_authors_rows_and_leaves_gaps_empty,
                   test_done_today,
                   test_prompt_changes_by_week_and_is_the_same_all_week,
                   test_nobody_picked_shows_nothing_and_saves_nothing,
                   test_state_holds_only_the_picked_persons_rows,
                   test_save_entry_records_today_for_the_picked_person,
                   test_set_rating_refuses_out_of_range,
                   test_route_nav_and_reload_on_pick,
                   test_a_stale_tab_after_a_switch_neither_shows_nor_saves_the_old_persons_entry,
                   test_picking_anywhere_clears_or_reloads_the_checkin_state,
                   test_rating_groups_are_labelled_and_the_note_is_capped,
                   test_two_saves_at_once_end_as_one_entry_not_an_error):
            fn()
            print(f"  ok  {fn.__name__}")
        print("check-in checks passed")
    finally:
        wipe()
