"""Checks for chores: the tables, when a chore is due, Done and Undo keeping
last_done in step with the log, and the 30-day count per person.

    hearth/.venv/bin/python tests/test_chores.py
"""
import datetime as dt

from sqlmodel import Session, select                       # noqa: E402

import _db  # first: never the real hearth.db
_db.migrate()

from hearth.core.models import Chore, ChoreDone              # noqa: E402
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
    for bad in ("abc", "0", "-3", "1.5"):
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


if __name__ == "__main__":
    try:
        for fn in (test_tables_exist_after_migrating,
                   test_due_in_counts_from_the_last_doing,
                   test_parse_every_refuses_what_is_not_a_whole_number_of_days,
                   test_tick_and_undo_keep_last_done_matching_the_log,
                   test_undo_with_nothing_to_undo_is_a_no_op,
                   test_tally_counts_the_last_30_days_per_person,
                   test_deleting_a_chore_takes_its_history_with_it,
                   test_due_names_most_late_first):
            fn()
            print(f"  ok  {fn.__name__}")
        print("chore checks passed")
    finally:
        cleanup()
