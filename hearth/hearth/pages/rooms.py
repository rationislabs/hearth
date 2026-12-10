"""Home and Me: the landing page of each room.

A room opens on what needs your attention, one line each, every line a link
to the page that holds it, rather than on a table. The lines are computed here
with small queries, not by loading the pages' own states: /library's and
/music's states read every title and track, and a summary needs neither.
"""
from __future__ import annotations

import datetime as dt

import reflex as rx
from sqlmodel import Session, func, select

from ..core import household as H
from ..core import verdicts as V
from ..core.models import (Bill, Book, BudgetCategory, CheckIn, Chore, MealPlan, Plant, Shop,
                           StretchLog, Title, WatchState, WorkoutSet)
from ..core.profile import ProfileState
from ..core.state import ENGINE
from ..core.ui import page_shell
from .admin import cycle_month, euros
from .budget import month_bounds, spent_by_category
from .chores import due_names


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def home_lines(s: Session, today: dt.date) -> list[dict]:
    """[{title, line, href, hot}]: `hot` marks a line that wants doing now."""
    out = []

    bills = s.exec(select(Bill)).all()
    due = [b for b in bills
           if (c := cycle_month(today, b.every_months, b.due_month)) is not None
           and (c.year, c.month) == (today.year, today.month)
           and b.paid_month != c.strftime("%Y-%m")]
    out.append({"title": "Bills", "href": "/admin", "hot": bool(due),
                "line": (f"{_plural(len(due), 'bill')} unpaid this month, "
                         f"{euros(sum(b.cents for b in due))}") if due
                        else f"all paid this month · {_plural(len(bills), 'bill')}"
                        if bills else "none saved yet"})

    cats = s.exec(select(BudgetCategory)).all()
    spent = spent_by_category(s, *month_bounds(today))
    over = [c.name for c in cats if 0 < c.monthly_cents < spent.get(c.id, 0)]
    so_far = (f"{euros(sum(spent.values())).removesuffix('.00')} of "
              f"{euros(sum(c.monthly_cents for c in cats)).removesuffix('.00')} spent")
    out.append({"title": "Budget", "href": "/admin#budget", "hot": bool(over),
                "line": f"over: {', '.join(over)} · {so_far}" if over
                        else f"{so_far} this month" if cats
                        else f"{euros(sum(spent.values())).removesuffix('.00')} spent this month · "
                             "no categories yet" if spent else "no categories yet"})

    thirsty = []
    for p in s.exec(select(Plant).where(Plant.wishlist == False,           # noqa: E712
                                        Plant.dismissed == False)).all():  # noqa: E712
        if p.water_days and (p.last_watered is None
                             or p.last_watered + dt.timedelta(days=p.water_days) <= today):
            thirsty.append(p.name)
    out.append({"title": "Plants", "href": "/household#plants", "hot": bool(thirsty),
                "line": ("water " + ", ".join(thirsty[:3])
                         + (f" and {len(thirsty) - 3} more" if len(thirsty) > 3 else ""))
                        if thirsty else "nothing needs water"})

    due = due_names(s, today)
    out.append({"title": "Chores", "href": "/household#chores", "hot": bool(due),
                "line": ("due: " + ", ".join(due[:3])
                         + (f" and {len(due) - 3} more" if len(due) > 3 else ""))
                        if due else "nothing due"
                        if s.exec(select(func.count()).select_from(Chore)).one()
                        else "none saved yet"})

    week = [today + dt.timedelta(days=d) for d in range(7)]
    planned = {m.day for m in s.exec(select(MealPlan).where(
        MealPlan.slot == "dinner", MealPlan.day >= week[0], MealPlan.day <= week[-1])).all()
        if m.recipe_id or m.text}
    gaps = [d for d in week if d not in planned]
    out.append({"title": "Dinners", "href": "/meal-plan", "hot": today in gaps,
                "line": ("tonight not planned · " if today in gaps else "")
                        + f"{7 - len(gaps)} of the next 7 planned"})

    shops = s.exec(select(func.count()).select_from(Shop).where(
        Shop.dismissed == False)).one()                                     # noqa: E712
    out.append({"title": "Shopping", "href": "/household#shops", "hot": False,
                "line": f"{_plural(shops, 'shop')} saved"})
    return out


def me_lines(s: Session, today: dt.date, person: str = "") -> list[dict]:
    """`person` (a slot) narrows Today to that one; "" (nobody picked) shows both."""
    out = []
    watching = s.exec(select(Title.name).join(WatchState, WatchState.title_id == Title.id)
                      .where(WatchState.state == "watching")
                      .order_by(WatchState.last_played.desc()).limit(4)).all()
    out.append({"title": "Carry on with", "href": "/library", "hot": False,
                "line": " · ".join(dict.fromkeys(watching)) if watching
                        else "nothing on the go"})

    reading = s.exec(select(Book.name).where(Book.shelf == "reading",
                                             Book.dismissed == False)).all()  # noqa: E712
    out.append({"title": "Reading", "href": "/books", "hot": False,
                "line": " · ".join(reading[:3]) if reading else "no book on the go"})

    sets = dict(s.exec(select(WorkoutSet.user_id, func.count())
                       .where(WorkoutSet.day == today).group_by(WorkoutSet.user_id)).all())
    stretched = set(s.exec(select(StretchLog.user_id).where(StretchLog.day == today)).all())
    names = H.names()

    def today_for(p: str) -> str:
        uid = int(p)
        bits = [_plural(sets[uid], "set")] if sets.get(uid) else []
        if uid in stretched:
            bits.append("stretched")
        return (names.get(p) or p) + ": " + (", ".join(bits) or "nothing yet")
    out.append({"title": "Fitness today", "href": "/fitness", "hot": False,
                "line": " · ".join(today_for(p)
                                   for p in ([person] if person in V.PEOPLE else V.PEOPLE))})
    if person in V.PEOPLE:          # private: only ever the picked person's own
        done = s.exec(select(func.count()).select_from(CheckIn).where(
            CheckIn.user_id == int(person), CheckIn.day == today)).one()
        out.append({"title": "Check-in", "href": "/checkin", "hot": not done,
                    "line": "done today" if done else "not yet today"})
    else:
        out.append({"title": "Check-in", "href": "/checkin", "hot": False,
                    "line": "pick who you are to see yours"})
    out.append({"title": "Music", "href": "/music", "hot": False,
                "line": "build a playlist from a vibe"})
    return out


class RoomState(rx.State):
    _home: list[dict] = []
    _me: list[dict] = []

    @rx.event
    def load_home(self):
        with Session(ENGINE) as s:
            self._home = home_lines(s, dt.date.today())

    @rx.event
    async def load_me(self):
        me = (await self.get_state(ProfileState)).me
        with Session(ENGINE) as s:
            self._me = me_lines(s, dt.date.today(), me)

    @rx.var
    def home(self) -> list[dict[str, str]]:
        return [{**r, "hot": "yes" if r["hot"] else ""} for r in self._home]

    @rx.var
    def me(self) -> list[dict[str, str]]:
        return [{**r, "hot": ""} for r in self._me]


def _line(r: rx.Var) -> rx.Component:
    return rx.link(
        rx.vstack(
            rx.text(r["title"], size="2", weight="bold", class_name="room-line-title"),
            rx.text(r["line"], size="2", style={"color": "var(--steel)"}),
            spacing="1", align="start",
        ),
        href=r["href"], underline="none",
        class_name=rx.cond(r["hot"] != "", "room-line hot", "room-line"),
    )


def _grid(rows) -> rx.Component:
    return rx.grid(rx.foreach(rows, _line),
                   columns={"initial": "1", "sm": "2", "lg": "3"},
                   spacing="3", width="100%")


def home_page() -> rx.Component:
    return page_shell("Home", "/home", _grid(RoomState.home),
                      aside=rx.text("what needs doing", size="1",
                                    style={"color": "var(--dim)"}))


def me_page() -> rx.Component:
    return page_shell("Me", "/me", _grid(RoomState.me),
                      aside=rx.text("your own things", size="1",
                                    style={"color": "var(--dim)"}))
