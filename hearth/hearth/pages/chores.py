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

import dataclasses
import datetime as dt

import reflex as rx
from sqlmodel import Session, col, func, select

from ..core import household as H
from ..core.models import Chore, ChoreDone
from ..core.profile import ProfileState
from ..core.state import ENGINE
from ..core.ui import header_cells, notice_toast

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
    try:
        n = int(t)
    except ValueError:
        n = 0
    if n < 1:
        raise ValueError("every must be a whole number of days, at least 1")
    return n


def tick(s: Session, chore_id: int, user_id: int, today: dt.date) -> bool:
    """False when the chore no longer exists (deleted in another tab)."""
    c = s.get(Chore, chore_id)
    if c is None:
        return False
    s.add(ChoreDone(chore_id=chore_id, user_id=user_id, day=today))
    c.last_done = max(c.last_done or today, today)
    s.add(c)
    s.commit()
    return True


def undo(s: Session, chore_id: int, done_id: int | None = None) -> bool:
    """Remove the newest tick only. With done_id, only if that tick is still
    the newest: a double tap or a stale tab then removes nothing more.
    False when there was nothing to undo."""
    ticks = s.exec(select(ChoreDone).where(ChoreDone.chore_id == chore_id)
                   .order_by(col(ChoreDone.day).desc(), col(ChoreDone.id).desc())
                   .limit(2)).all()
    if not ticks or (done_id is not None and ticks[0].id != done_id):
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


def _days(n: int) -> str:
    return f"{n} day" if n == 1 else f"{n} days"


def status(due: int | None, last_done: dt.date | None, by: str, today: dt.date) -> str:
    """The row's one line: due today, 2 days late, in 5 days, Sam ..."""
    if due is not None and due == 0:
        return "due today"
    if due is not None and due < 0:
        return f"{_days(-due)} late"
    who = f", {by}" if by else ""
    if due is not None:
        return f"in {_days(due)}{who}"
    if last_done is None:
        return "never done"
    ago = (today - last_done).days
    when = "today" if ago == 0 else f"{ago} d ago"
    return f"{by}, {when}" if by else when


@dataclasses.dataclass
class ChoreRow:
    id: int
    name: str
    every: str            # "every 7 d" or "whenever"
    every_days: str       # the raw number for the edit box, "" for whenever
    status: str
    due: bool
    can_undo: bool        # the newest tick was made today: Undo is for a mis-tap
    undo_id: int          # that tick's id, 0 when there is none


def _rows(s: Session, today: dt.date) -> list[ChoreRow]:
    names = H.names()
    newest: dict[int, ChoreDone] = {}
    for d in s.exec(select(ChoreDone).order_by(col(ChoreDone.day), col(ChoreDone.id))).all():
        newest[d.chore_id] = d                   # newest wins
    keyed = []
    for c in s.exec(select(Chore)).all():
        d = due_in(c.every_days, c.last_done, today)
        last = newest.get(c.id)
        uid = last.user_id if last else None
        by = (names.get(str(uid)) or f"person {uid}") if uid else ""
        row = ChoreRow(id=c.id, name=c.name,
                       every=f"every {c.every_days} d" if c.every_days else "whenever",
                       every_days=str(c.every_days or ""),
                       status=status(d, c.last_done, by, today),
                       due=d is not None and d <= 0,
                       can_undo=last is not None and last.day == today,
                       undo_id=last.id if last else 0)
        # due first, most late first; then soonest; whenever last; then by name
        keyed.append(((d is None, d if d is not None else 0, c.name.lower()), row))
    return [r for _, r in sorted(keyed, key=lambda kr: kr[0])]


class ChoreState(rx.State):
    rows: list[ChoreRow] = []
    counts: dict[str, int] = {"1": 0, "2": 0}
    notice: str = ""
    edit_mode: bool = False
    new_name: str = ""
    new_every: str = ""

    @rx.event
    def load(self):
        today = dt.date.today()
        with Session(ENGINE) as s:
            self.rows = _rows(s, today)
            self.counts = {str(k): v for k, v in tally(s, today).items()}

    @rx.event
    def set_new_name(self, v: str):
        self.new_name = v

    @rx.event
    def set_new_every(self, v: str):
        self.new_every = v

    @rx.event
    def toggle_edit(self):
        self.edit_mode = not self.edit_mode

    @rx.event
    def add_chore(self):
        name = self.new_name.strip()
        if not name:
            self.notice = "a chore needs a name"
            return
        try:
            every = parse_every(self.new_every)
        except ValueError as e:
            self.notice = str(e)
            return
        with Session(ENGINE) as s:
            s.add(Chore(name=name, every_days=every))
            s.commit()
        self.new_name = self.new_every = ""
        self.load()
        self.notice = f"added {name}"

    @rx.event
    async def done(self, chore_id: int):
        profile = await self.get_state(ProfileState)
        if profile.me not in H.SLOTS:
            self.notice = "pick who you are at the top first"
            return
        with Session(ENGINE) as s:
            ticked = tick(s, chore_id, int(profile.me), dt.date.today())
        self.load()
        self.notice = "done" if ticked else "that chore was deleted"

    @rx.event
    def undo(self, chore_id: int, done_id: int):
        with Session(ENGINE) as s:
            undone = undo(s, chore_id, done_id)
        self.load()
        self.notice = "undone" if undone else "nothing to undo"

    @rx.event
    def delete(self, chore_id: int):
        with Session(ENGINE) as s:
            delete_chore(s, chore_id)
        self.load()
        self.notice = "deleted"

    @rx.event
    def edit(self, chore_id: int, field: str, value: str):
        """Name or interval, on blur, with the same checks as Add."""
        with Session(ENGINE) as s:
            c = s.get(Chore, chore_id)
            if c is None:
                self.load()
                self.notice = "that chore was deleted"
                return
            if field == "name":
                if not value.strip():
                    self.notice = "a chore needs a name"
                    return
                c.name = value.strip()
            elif field == "every":
                try:
                    c.every_days = parse_every(value)
                except ValueError as e:
                    self.notice = f"'{value.strip()}': {e}"
                    return
            else:
                return
            s.add(c)
            s.commit()
        self.load()
        self.notice = ""      # the toast re-shows only on new text, so a later refusal must differ


# ---- page -----------------------------------------------------------------
def _row(r: rx.Var) -> rx.Component:
    return rx.table.row(
        rx.table.cell(
            rx.box(class_name="hue",
                   style={"background": rx.cond(r.due, "var(--vermilion)", "transparent"),
                          "minHeight": "1.1rem"}),
            style={"width": "8px", "padding": "0 0 0 6px"},
        ),
        rx.table.row_header_cell(
            rx.cond(ChoreState.edit_mode,
                    rx.input(default_value=r.name, size="1", width="100%",
                             key=f"{r.id}-name", aria_label="Chore name",
                             on_blur=ChoreState.edit(r.id, "name")),
                    rx.text(r.name, size="2")),
        ),
        rx.table.cell(
            rx.cond(ChoreState.edit_mode,
                    rx.input(default_value=r.every_days, size="1", width="5rem",
                             placeholder="days", key=f"{r.id}-every",
                             aria_label="Every how many days",
                             on_blur=ChoreState.edit(r.id, "every")),
                    rx.text(r.every, size="1", class_name="tnum",
                            style={"color": "var(--dim)", "whiteSpace": "nowrap"})),
        ),
        rx.table.cell(
            rx.text(r.status, size="1", class_name="tnum",
                    style={"color": rx.cond(r.due, "var(--vermilion)", "var(--steel)"),
                           "fontWeight": rx.cond(r.due, "700", "400"),
                           "whiteSpace": "nowrap"}),
        ),
        rx.table.cell(
            rx.hstack(
                rx.button("Done", on_click=ChoreState.done(r.id), size="1",
                          variant=rx.cond(r.due, "solid", "surface")),
                rx.cond(r.can_undo,
                        rx.button("Undo", on_click=ChoreState.undo(r.id, r.undo_id), size="1",
                                  variant="ghost"),
                        rx.fragment()),
                rx.cond(ChoreState.edit_mode,
                        rx.button("Delete", on_click=ChoreState.delete(r.id), size="1",
                                  variant="ghost", color_scheme="red"),
                        rx.fragment()),
                spacing="2", align="center",
            ),
        ),
    )


def _count() -> rx.Component:
    """Plain numbers, same colour for both: who did more is visible, not judged."""
    return rx.text(
        "last 30 days: ", ProfileState.names["1"], " ", ChoreState.counts["1"],
        " · ", ProfileState.names["2"], " ", ChoreState.counts["2"],
        size="1", class_name="tnum", style={"color": "var(--dim)"},
    )


def section(heading: str = "5") -> rx.Component:
    """Chores on /household, with no container and no navbar."""
    return rx.vstack(
        rx.hstack(
            rx.heading("Chores", size=heading, as_="h2"),
            rx.spacer(),
            _count(),
            width="100%", align="end",
        ),
        rx.hstack(
            rx.input(placeholder="Chore", value=ChoreState.new_name, aria_label="New chore",
                     on_change=ChoreState.set_new_name, width="11rem"),
            rx.input(placeholder="every N days, or blank", value=ChoreState.new_every,
                     aria_label="Every how many days",
                     on_change=ChoreState.set_new_every, width="11rem"),
            rx.button("Add", on_click=ChoreState.add_chore, size="2"),
            rx.spacer(),
            rx.button(rx.cond(ChoreState.edit_mode, "Done editing", "Edit"),
                      on_click=ChoreState.toggle_edit, size="1",
                      variant=rx.cond(ChoreState.edit_mode, "solid", "surface")),
            width="100%", align="center", spacing="2", wrap="wrap",
        ),
        notice_toast(ChoreState.notice),
        rx.cond(
            ChoreState.rows,
            rx.box(
                rx.table.root(
                    rx.table.header(rx.table.row(
                        *header_cells("~Due", "Chore", "Every", "Status", "~Actions"))),
                    rx.table.body(rx.foreach(ChoreState.rows, _row)),
                    variant="surface", size="1",
                ),
                width="100%", overflow_x="auto",
            ),
            rx.text("No chores yet. Add the first one above.", size="2",
                    style={"color": "var(--dim)"}),
        ),
        width="100%", spacing="3", align="start",
    )
