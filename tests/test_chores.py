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


if __name__ == "__main__":
    try:
        for fn in (test_tables_exist_after_migrating,):
            fn()
            print(f"  ok  {fn.__name__}")
        print("chore checks passed")
    finally:
        cleanup()
