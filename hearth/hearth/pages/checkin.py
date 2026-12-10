"""Check-in: how you feel today and how close you feel, for you alone.

An entry is seen only by the person who wrote it; the other sees that one was
made today and nothing else. hearth has no login (core/profile.py: the header
picker is the honour system), so this is privacy by convention: the state
below loads only the picked person's rows, and switching the picker reloads
it (ProfileState.pick).

The question of the week is the same for both of you and is never stored: it
is something to talk about, not a form to fill in.
"""
from __future__ import annotations

import dataclasses
import datetime as dt

import reflex as rx
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from ..core import household as H
from ..core.models import CheckIn
from ..core.profile import ProfileState
from ..core.state import ENGINE
from ..core.ui import notice_toast, page_shell

WEEKS = 8
NOTE_MAX = 2000
MOODS = ["rough", "low", "okay", "good", "great"]
CLOSE = ["distant", "a bit apart", "fine", "close", "very close"]
PROMPTS = [
    "What is one thing the other did this week that you appreciated?",
    "When did you last laugh together, and what about?",
    "What is something you would like more of next week?",
    "Which small habit of theirs do you secretly love?",
    "What is weighing on you that the other may not know about?",
    "Where would you go if you had one free day together?",
    "What did you need this week that you did not ask for?",
    "Which memory of the two of you comes back most often?",
    "What is one thing you are looking forward to doing together?",
    "When did you feel most like a team lately?",
    "What would make the coming week easier for you?",
    "What is something new you learned about the other recently?",
]


def save(s: Session, user_id: int, day: dt.date, mood: int, connection: int, note: str) -> None:
    """The day's entry for this person, replacing an earlier one that day."""
    if not (1 <= mood <= 5 and 1 <= connection <= 5):
        raise ValueError("both ratings go from 1 to 5")
    # Twice at most: another tab can insert today's row between our read and our
    # insert, and the unique (user_id, day) rejects ours. The second pass sees it.
    for attempt in (1, 2):
        row = s.exec(select(CheckIn).where(CheckIn.user_id == user_id,
                                           CheckIn.day == day)).first()
        row = row or CheckIn(user_id=user_id, day=day)
        row.mood, row.connection, row.note = mood, connection, note.strip()[:NOTE_MAX]
        s.add(row)
        try:
            s.commit()
            return
        except IntegrityError:
            s.rollback()
            if attempt == 2:
                raise


def weekly(s: Session, user_id: int, today: dt.date, weeks: int = WEEKS
           ) -> list[tuple[dt.date, float | None, float | None]]:
    """(monday, average mood, average connection) for this person's last
    `weeks` weeks, oldest first; None for a week without entries."""
    monday = today - dt.timedelta(days=today.weekday())
    first = monday - dt.timedelta(weeks=weeks - 1)
    rows = s.exec(select(CheckIn).where(CheckIn.user_id == user_id, CheckIn.day >= first,
                                        CheckIn.day <= today)).all()
    out = []
    for k in range(weeks):
        start = first + dt.timedelta(weeks=k)
        wk = [r for r in rows if start <= r.day < start + dt.timedelta(weeks=1)]
        out.append((start,
                    sum(r.mood for r in wk) / len(wk) if wk else None,
                    sum(r.connection for r in wk) / len(wk) if wk else None))
    return out


def done_today(s: Session, today: dt.date) -> dict[int, bool]:
    who = set(s.exec(select(CheckIn.user_id).where(CheckIn.day == today)).all())
    return {1: 1 in who, 2: 2 in who}


def prompt_for(day: dt.date) -> str:
    return PROMPTS[day.isocalendar().week % len(PROMPTS)]


@dataclasses.dataclass
class Entry:
    day: str
    mood: str
    connection: str
    note: str


@dataclasses.dataclass
class Week:
    label: str              # "30 Nov"
    mood_pct: str           # bar height, "0%" for an empty week
    close_pct: str
    title: str              # what a hover or a screen reader gets


def _pct(v: float | None) -> str:
    return f"{v / 5 * 100:.0f}%" if v is not None else "0%"


class CheckinState(rx.State):
    picked: bool = False
    owner: str = ""             # whose rows these are; the page hides them unless it is `me`
    mood: int = 0
    connection: int = 0
    note: str = ""
    saved_today: bool = False
    partner_line: str = ""
    entries: list[Entry] = []
    weeks: list[Week] = []
    prompt: str = ""
    notice: str = ""

    @rx.event
    async def load(self):
        profile = await self.get_state(ProfileState)
        today = dt.date.today()
        self.prompt = prompt_for(today)
        self.mood = self.connection = 0
        self.note = ""
        self.entries, self.weeks = [], []
        self.saved_today = False
        self.picked = profile.me in H.SLOTS
        self.owner = profile.me if self.picked else ""
        if not self.picked:
            self.partner_line = ""
            return
        me = int(profile.me)
        other = 2 if me == 1 else 1
        names = H.names()
        with Session(ENGINE) as s:
            mine = s.exec(select(CheckIn).where(CheckIn.user_id == me)
                          .order_by(col(CheckIn.day).desc()).limit(10)).all()
            trend = weekly(s, me, today)
            done = done_today(s, today)
        if mine and mine[0].day == today:
            self.mood, self.connection, self.note = mine[0].mood, mine[0].connection, mine[0].note
            self.saved_today = True
        self.entries = [Entry(day=r.day.strftime("%a %-d %b"), mood=MOODS[r.mood - 1],
                              connection=CLOSE[r.connection - 1], note=r.note) for r in mine]
        self.weeks = [Week(label=m.strftime("%-d %b"), mood_pct=_pct(a), close_pct=_pct(b),
                           title=(f"week of {m.strftime('%-d %b')}: no entries" if a is None
                                  else f"week of {m.strftime('%-d %b')}: mood {a:.1f}, "
                                       f"close {b:.1f} of 5"))
                      for m, a, b in trend]
        name = names.get(str(other)) or f"person {other}"
        self.partner_line = (f"{name} checked in today" if done[other]
                             else f"{name} has not checked in today")

    @rx.event
    def clear(self):
        """Forget the last person's rows: the picker changed on another page."""
        self.reset()

    @rx.event
    def set_rating(self, which: str, value):
        try:
            v = int(value)
        except (TypeError, ValueError):
            return
        if which in ("mood", "connection") and 1 <= v <= 5:
            setattr(self, which, v)

    @rx.event
    def set_note(self, v: str):
        self.note = v[:NOTE_MAX]

    @rx.event
    async def save_entry(self):
        profile = await self.get_state(ProfileState)
        if profile.me not in H.SLOTS:
            self.notice = "pick who you are at the top first"
            return
        if profile.me != self.owner:   # switched in another tab: this one still showed the last person
            await self.load()
            self.notice = "switched person: check this is yours, then save again"
            return
        if not (self.mood and self.connection):
            self.notice = "pick both: how you feel and how close you feel"
            return
        with Session(ENGINE) as s:
            save(s, int(profile.me), dt.date.today(), self.mood, self.connection, self.note)
        await self.load()
        self.notice = "saved, for you only"


# ---- page -----------------------------------------------------------------
def _scale(which: str, question: str, labels: list[str], current) -> rx.Component:
    return rx.hstack(
        *[rx.button(label, size="2",
                    variant=rx.cond(current == k, "solid", "surface"),
                    aria_pressed=rx.cond(current == k, "true", "false"),
                    on_click=CheckinState.set_rating(which, k))
          for k, label in enumerate(labels, 1)],
        spacing="2", wrap="wrap", role="group", aria_label=question,
    )


def _week(w: rx.Var) -> rx.Component:
    bar = {"width": "10px", "borderRadius": "3px 3px 0 0", "alignSelf": "end"}
    return rx.vstack(
        rx.hstack(
            rx.box(style={**bar, "height": w.mood_pct, "background": "var(--accent-9)"}),
            rx.box(style={**bar, "height": w.close_pct, "background": "var(--steel)"}),
            spacing="1", align="end", style={"height": "5rem"},
        ),
        rx.text(w.label, size="1", class_name="tnum", style={"color": "var(--dim)"}),
        title=w.title, aria_label=w.title, role="img", spacing="1", align="center",
    )


def _entry(e: rx.Var) -> rx.Component:
    return rx.table.row(
        rx.table.row_header_cell(rx.text(e.day, size="1", class_name="tnum",
                                         style={"whiteSpace": "nowrap"})),
        rx.table.cell(rx.text(e.mood, size="2")),
        rx.table.cell(rx.text(e.connection, size="2")),
        rx.table.cell(rx.text(e.note, size="2")),
    )


def page() -> rx.Component:
    return page_shell(
        "Check-in", "/checkin",
        notice_toast(CheckinState.notice),
        rx.box(
            rx.text("This week, to talk about", size="1", style={"color": "var(--dim)"}),
            rx.text(CheckinState.prompt, size="4", class_name="prose"),
            class_name="block", width="100%",
        ),
        rx.cond(
            CheckinState.picked & (CheckinState.owner == ProfileState.me),   # a stale tab hides them
            rx.vstack(
                rx.text("How do you feel today?", weight="bold", size="2"),
                _scale("mood", "How do you feel today?", MOODS, CheckinState.mood),
                rx.text("How close do you feel?", weight="bold", size="2"),
                _scale("connection", "How close do you feel?", CLOSE, CheckinState.connection),
                rx.text_area(value=CheckinState.note, on_change=CheckinState.set_note,
                             placeholder="A note for yourself (only you see it)",
                             aria_label="Private note", width="100%", max_width="36rem"),
                rx.hstack(
                    rx.button(rx.cond(CheckinState.saved_today, "Update today", "Save"),
                              on_click=CheckinState.save_entry, size="2"),
                    rx.text(CheckinState.partner_line, size="1",
                            style={"color": "var(--dim)"}),
                    spacing="3", align="center", wrap="wrap",
                ),
                rx.heading("Your last 8 weeks", size="4", as_="h2", class_name="block-head"),
                rx.hstack(rx.foreach(CheckinState.weeks, _week), spacing="4", wrap="wrap"),
                rx.text("Left bar: mood. Right bar: how close. Only you see these.",
                        size="1", style={"color": "var(--dim)"}),
                rx.cond(
                    CheckinState.entries,
                    rx.box(rx.table.root(
                        rx.table.header(rx.table.row(
                            rx.table.column_header_cell("Day"),
                            rx.table.column_header_cell("Mood"),
                            rx.table.column_header_cell("Close"),
                            rx.table.column_header_cell("Note"))),
                        rx.table.body(rx.foreach(CheckinState.entries, _entry)),
                        variant="surface", size="1"), width="100%", overflow_x="auto"),
                    rx.fragment(),
                ),
                spacing="3", width="100%", align="start",
            ),
            rx.text(rx.cond(ProfileState.me == "",
                            "Pick who you are at the top first. Check-ins are private to each "
                            "of you, so nothing shows until you do.",
                            "Someone else was picked in another tab. Open Check-in again to "
                            "see your own."),
                    size="2", style={"color": "var(--dim)"}),
        ),
    )
