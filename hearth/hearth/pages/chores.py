"""Chores: one shared list on /household. Either person ticks a chore off;
ChoreDone keeps who and when, so the page can show what is due and how many
each of you did in the last 30 days.

The interval counts from the last doing, as plant watering does: a chore done
late moves its next due date. Fixed weekdays ("bins go out Tuesday") are left
out on purpose.

The rules are plain functions over a Session so the tests can drive them
without a browser; ChoreState below is the page.
"""
from __future__ import annotations

import datetime as dt

from sqlmodel import Session, col, func, select

from ..core.models import Chore, ChoreDone

WINDOW_DAYS = 30


def due_in(every_days: int | None, last_done: dt.date | None, today: dt.date) -> int | None:
    """Days until due: 0 is today, negative is that many days late, None is
    a chore with no interval. Never done with an interval means due now."""
    if every_days is None:
        return None
    if last_done is None:
        return 0
    return (last_done + dt.timedelta(days=every_days) - today).days


def parse_every(text: str) -> int | None:
    """The interval as typed: blank is "whenever", else a whole number >= 1."""
    t = text.strip()
    if not t:
        return None
    if not t.isdigit() or int(t) < 1:
        raise ValueError("every must be a whole number of days, at least 1")
    return int(t)


def tick(s: Session, chore_id: int, user_id: int, today: dt.date) -> None:
    c = s.get(Chore, chore_id)
    if c is None:
        return
    s.add(ChoreDone(chore_id=chore_id, user_id=user_id, day=today))
    c.last_done = max(c.last_done or today, today)
    s.add(c)
    s.commit()


def undo(s: Session, chore_id: int) -> bool:
    """Remove the newest tick only. False when there was nothing to undo."""
    ticks = s.exec(select(ChoreDone).where(ChoreDone.chore_id == chore_id)
                   .order_by(col(ChoreDone.day).desc(), col(ChoreDone.id).desc())
                   .limit(2)).all()
    if not ticks:
        return False
    s.delete(ticks[0])
    c = s.get(Chore, chore_id)
    if c is not None:
        c.last_done = ticks[1].day if len(ticks) > 1 else None
        s.add(c)
    s.commit()
    return True


def tally(s: Session, today: dt.date) -> dict[int, int]:
    """Ticks per person in the last 30 days, today included: {1: n, 2: m}."""
    since = today - dt.timedelta(days=WINDOW_DAYS)
    rows = s.exec(select(ChoreDone.user_id, func.count())
                  .where(ChoreDone.day > since)
                  .group_by(ChoreDone.user_id)).all()
    out = {1: 0, 2: 0}
    out.update({uid: n for uid, n in rows})
    return out


def due_names(s: Session, today: dt.date) -> list[str]:
    """Names of chores due today or late, most late first."""
    due = [(d, c.name) for c in s.exec(select(Chore)).all()
           if (d := due_in(c.every_days, c.last_done, today)) is not None and d <= 0]
    return [name for _, name in sorted(due)]


def delete_chore(s: Session, chore_id: int) -> None:
    for d in s.exec(select(ChoreDone).where(ChoreDone.chore_id == chore_id)).all():
        s.delete(d)
    c = s.get(Chore, chore_id)
    if c is not None:
        s.delete(c)
    s.commit()
