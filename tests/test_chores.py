"""Checks for chores: the tables, when a chore is due, Done and Undo keeping
last_done in step with the log, and the 30-day count per person.

    hearth/.venv/bin/python tests/test_chores.py
"""
import asyncio
import datetime as dt

import reflex as rx
from sqlmodel import Session, select                       # noqa: E402

import _db  # first: never the real hearth.db
_db.migrate()

from hearth.core.models import Chore, ChoreDone              # noqa: E402
from hearth.core.profile import ProfileState                 # noqa: E402
from hearth.core.state import ENGINE                        # noqa: E402
from hearth.pages import chores as C                         # noqa: E402

TODAY = dt.date.today()
MADE: list[int] = []


def make(**kw) -> int:
    with Session(ENGINE) as s:
        c = Chore(**kw)
        s.add(c)
        s.commit()
        s.refresh(c)
    MADE.append(c.id)
    return c.id


def cleanup():
    with Session(ENGINE) as s:
        for cid in MADE:
            for d in s.exec(select(ChoreDone).where(ChoreDone.chore_id == cid)).all():
                s.delete(d)
            row = s.get(Chore, cid)
            if row:
                s.delete(row)
        s.commit()
    MADE.clear()


def test_tables_exist_after_migrating():
    cid = make(name="zz Bins", every_days=7)
    with Session(ENGINE) as s:
        s.add(ChoreDone(chore_id=cid, user_id=1, day=TODAY))
        s.commit()
        assert s.exec(select(ChoreDone).where(ChoreDone.chore_id == cid)).one().user_id == 1
        c = s.get(Chore, cid)
        assert c.last_done is None and c.notes == ""


def test_due_in_counts_from_the_last_doing():
    assert C.due_in(7, TODAY - dt.timedelta(days=7), TODAY) == 0
    assert C.due_in(7, TODAY - dt.timedelta(days=9), TODAY) == -2
    assert C.due_in(14, TODAY - dt.timedelta(days=9), TODAY) == 5
    assert C.due_in(7, None, TODAY) == 0
    assert C.due_in(None, None, TODAY) is None
    assert C.due_in(None, TODAY, TODAY) is None


def test_parse_every_refuses_what_is_not_a_whole_number_of_days():
    assert C.parse_every("") is None and C.parse_every("  ") is None
    assert C.parse_every(" 7 ") == 7
    for bad in ("abc", "0", "-3", "1.5", "²"):
        try:
            C.parse_every(bad)
        except ValueError:
            continue
        raise AssertionError(f"{bad!r} was accepted")


def test_tick_and_undo_keep_last_done_matching_the_log():
    cid = make(name="zz Vacuum", every_days=7)
    with Session(ENGINE) as s:
        C.tick(s, cid, 1, TODAY - dt.timedelta(days=3))
        C.tick(s, cid, 2, TODAY)
        assert s.get(Chore, cid).last_done == TODAY
        assert C.undo(s, cid) is True
        s.expire_all()
        assert s.get(Chore, cid).last_done == TODAY - dt.timedelta(days=3)
        assert C.undo(s, cid) is True
        s.expire_all()
        assert s.get(Chore, cid).last_done is None


def test_undo_with_nothing_to_undo_is_a_no_op():
    cid = make(name="zz Never", every_days=3)
    with Session(ENGINE) as s:
        assert C.undo(s, cid) is False
        assert s.get(Chore, cid).last_done is None


def test_tally_counts_the_last_30_days_per_person():
    cid = make(name="zz Dishes", every_days=1)
    with Session(ENGINE) as s:
        before = C.tally(s, TODAY)
        assert set(before) == {1, 2}
        C.tick(s, cid, 1, TODAY - dt.timedelta(days=29))
        C.tick(s, cid, 1, TODAY - dt.timedelta(days=30))   # outside the window
        C.tick(s, cid, 2, TODAY)
        C.tick(s, cid, 2, TODAY)                           # twice in a day counts twice
        after = C.tally(s, TODAY)
    assert after[1] - before[1] == 1 and after[2] - before[2] == 2


def test_deleting_a_chore_takes_its_history_with_it():
    cid = make(name="zz Windows", every_days=30)
    with Session(ENGINE) as s:
        C.tick(s, cid, 1, TODAY)
        before = C.tally(s, TODAY)[1]
        C.delete_chore(s, cid)
        assert s.get(Chore, cid) is None
        assert not s.exec(select(ChoreDone).where(ChoreDone.chore_id == cid)).all()
        assert C.tally(s, TODAY)[1] == before - 1


def test_due_names_most_late_first():
    make(name="zz Late", every_days=7, last_done=TODAY - dt.timedelta(days=10))
    make(name="zz Today", every_days=7, last_done=TODAY - dt.timedelta(days=7))
    make(name="zz Soon", every_days=7, last_done=TODAY - dt.timedelta(days=1))
    make(name="zz Whenever")
    with Session(ENGINE) as s:
        mine = {"zz Late", "zz Today", "zz Soon", "zz Whenever"}
        names = [n for n in C.due_names(s, TODAY) if n in mine]
    assert names == ["zz Late", "zz Today"], names


def _states():
    """ChoreState and ProfileState under one root, as the browser has them."""
    root = rx.State(_reflex_internal_init=True)
    ch = root.get_substate(C.ChoreState.get_full_name().split(".")[1:])
    me = root.get_substate(ProfileState.get_full_name().split(".")[1:])
    ch.load()
    return ch, me


def test_add_refuses_an_empty_name_and_a_bad_interval():
    ch, _ = _states()
    for name, every in (("   ", "7"), ("zz Mop", "0"), ("zz Mop", "abc"), ("zz Mop", "-3")):
        ch.notice = ""
        ch.new_name, ch.new_every = name, every
        ch.add_chore()
        assert ch.notice, (name, every)
    with Session(ENGINE) as s:
        assert not s.exec(select(Chore).where(Chore.name == "zz Mop")).all()


def test_add_saves_and_shows_the_chore():
    ch, _ = _states()
    ch.new_name, ch.new_every = "zz Hoover", "7"
    ch.add_chore()
    with Session(ENGINE) as s:
        c = s.exec(select(Chore).where(Chore.name == "zz Hoover")).one()
    MADE.append(c.id)
    assert c.every_days == 7 and ch.new_name == "" and ch.new_every == ""
    row = next(r for r in ch.rows if r.id == c.id)
    assert row.due and row.status == "due today" and not row.can_undo


def test_done_with_nobody_picked_changes_nothing():
    cid = make(name="zz Bins2", every_days=7)
    ch, me = _states()
    me.me = ""
    asyncio.run(ch.done(cid))
    assert "pick" in ch.notice.lower()
    with Session(ENGINE) as s:
        assert s.get(Chore, cid).last_done is None


def test_done_records_the_picked_person_and_undo_takes_it_back():
    cid = make(name="zz Bins3", every_days=7)
    ch, me = _states()
    me.me = "2"
    before = ch.counts["2"]
    asyncio.run(ch.done(cid))
    with Session(ENGINE) as s:
        assert s.exec(select(ChoreDone).where(ChoreDone.chore_id == cid)).one().user_id == 2
    row = next(r for r in ch.rows if r.id == cid)
    assert not row.due and row.can_undo and row.status.startswith("in 7 days")
    assert ch.counts["2"] == before + 1
    ch.undo(cid, row.undo_id)
    row = next(r for r in ch.rows if r.id == cid)
    assert row.due and not row.can_undo and ch.counts["2"] == before


def test_status_lines():
    late = make(name="zz Late2", every_days=7, last_done=TODAY - dt.timedelta(days=9))
    one = make(name="zz One", every_days=7, last_done=TODAY - dt.timedelta(days=8))
    whenever = make(name="zz Kettle")
    ch, _ = _states()
    st = {r.id: r.status for r in ch.rows}
    assert st[late] == "2 days late" and st[one] == "1 day late"
    assert st[whenever] == "never done"
    ids = [r.id for r in ch.rows]
    assert ids.index(late) < ids.index(one) < ids.index(whenever), "most late first"


def test_edit_checks_like_add():
    cid = make(name="zz Edit", every_days=7)
    ch, _ = _states()
    ch.edit(cid, "every", "abc")
    assert ch.notice
    ch.edit(cid, "name", "  ")
    ch.edit(cid, "every", "")
    with Session(ENGINE) as s:
        c = s.get(Chore, cid)
        assert c.name == "zz Edit" and c.every_days is None


def test_delete_removes_the_chore():
    cid = make(name="zz Gone", every_days=7)
    ch, _ = _states()
    ch.delete(cid)
    assert all(r.id != cid for r in ch.rows)


def test_double_undo_or_a_stale_tab_removes_only_the_tick_it_showed():
    cid = make(name="zz Bins4", every_days=7)
    with Session(ENGINE) as s:
        C.tick(s, cid, 2, TODAY - dt.timedelta(days=5))     # Sam, earlier
    ch, me = _states()
    me.me = "1"
    asyncio.run(ch.done(cid))                               # Alex, today
    row = next(r for r in ch.rows if r.id == cid)
    shown = row.undo_id
    ch.undo(cid, shown)
    ch.undo(cid, shown)                                     # the second tap
    with Session(ENGINE) as s:
        left = s.exec(select(ChoreDone).where(ChoreDone.chore_id == cid)).all()
        assert [d.user_id for d in left] == [2], "Sam's tick must survive"
        assert s.get(Chore, cid).last_done == TODAY - dt.timedelta(days=5)
    assert ch.notice == "nothing to undo"


def test_undo_is_offered_only_for_a_tick_made_today():
    cid = make(name="zz Kettle2")
    with Session(ENGINE) as s:
        C.tick(s, cid, 2, TODAY - dt.timedelta(days=40))
    ch, _ = _states()
    assert not next(r for r in ch.rows if r.id == cid).can_undo


def test_a_second_refused_edit_still_says_so():
    cid = make(name="zz Edit2", every_days=5)
    ch, _ = _states()
    ch.edit(cid, "every", "abc")
    first = ch.notice
    ch.edit(cid, "every", "6")
    assert ch.notice == "", "a saved edit clears the old refusal"
    ch.edit(cid, "every", "0")
    assert ch.notice and ch.notice != first, "the toast only re-shows on new text"


def test_done_on_a_chore_deleted_elsewhere_says_so():
    cid = make(name="zz Gone2", every_days=7)
    ch, me = _states()
    me.me = "1"
    with Session(ENGINE) as s:
        C.delete_chore(s, cid)
    asyncio.run(ch.done(cid))
    assert ch.notice == "that chore was deleted"


def test_editing_a_chore_deleted_elsewhere_drops_its_row():
    cid = make(name="zz Gone3", every_days=7)
    ch, _ = _states()
    with Session(ENGINE) as s:
        C.delete_chore(s, cid)
    ch.edit(cid, "name", "zz Renamed")
    assert ch.notice == "that chore was deleted" and all(r.id != cid for r in ch.rows)


def test_household_shows_chores_first_and_loads_them():
    import test_pages
    from hearth.pages import household as HH
    assert HH.SECTIONS[0][0] == "chores"
    assert "ChoreState.load" in test_pages.registration("/household")


if __name__ == "__main__":
    try:
        for fn in (test_tables_exist_after_migrating,
                   test_due_in_counts_from_the_last_doing,
                   test_parse_every_refuses_what_is_not_a_whole_number_of_days,
                   test_tick_and_undo_keep_last_done_matching_the_log,
                   test_undo_with_nothing_to_undo_is_a_no_op,
                   test_tally_counts_the_last_30_days_per_person,
                   test_deleting_a_chore_takes_its_history_with_it,
                   test_due_names_most_late_first,
                   test_add_refuses_an_empty_name_and_a_bad_interval,
                   test_add_saves_and_shows_the_chore,
                   test_done_with_nobody_picked_changes_nothing,
                   test_done_records_the_picked_person_and_undo_takes_it_back,
                   test_status_lines,
                   test_edit_checks_like_add,
                   test_delete_removes_the_chore,
                   test_household_shows_chores_first_and_loads_them,
                   test_double_undo_or_a_stale_tab_removes_only_the_tick_it_showed,
                   test_undo_is_offered_only_for_a_tick_made_today,
                   test_a_second_refused_edit_still_says_so,
                   test_done_on_a_chore_deleted_elsewhere_says_so,
                   test_editing_a_chore_deleted_elsewhere_drops_its_row):
            fn()
            print(f"  ok  {fn.__name__}")
        print("chore checks passed")
    finally:
        cleanup()
