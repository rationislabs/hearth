"""Two people, one opinion each.

Read the docstring on `models.Verdict` for why this is a table and not two
columns. This module is the only thing that writes it, so the three-state
control behaves identically wherever it appears.

Nothing here knows about a page. A caller passes `kind` and a row id and gets
back a pair of controls; that is the whole interface.
"""
import reflex as rx
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from .models import Verdict
from .household import SLOTS
from .profile import ProfileState
from .ui import choice_row

def _engine():
    """Imported on use, not at module load.

    state.py needs this module for the library's verdict column, and this
    module needs state.ENGINE — importing it at the top makes that a cycle.
    Deferring it here fixes it for every caller rather than making each one
    import late.
    """
    from .state import ENGINE
    return ENGINE


# The two slots, "1" and "2" — user ids. Names live in the user table and
# reach components through ProfileState (core/profile.py), so renaming a
# person is a database write and keeps every vote.
PEOPLE = SLOTS

UP, MID, DOWN = "up", "mid", "down"
VALUES = [UP, MID, DOWN]
GLYPH = {UP: "▲", MID: "●", DOWN: "▼"}
HUE = {UP: "var(--good)", MID: "var(--dim)", DOWN: "var(--vermilion)"}
WORD = {UP: "yes", MID: "maybe", DOWN: "no"}   # what a screen reader says for the glyph


def read(kind: str, row_ids: list[int]) -> dict[int, dict[str, str]]:
    """{row_id: {person: value}} for one page's worth of rows, in one query."""
    if not row_ids:
        return {}
    out: dict[int, dict[str, str]] = {r: {} for r in row_ids}
    with Session(_engine()) as s:
        rows = s.exec(select(Verdict).where(Verdict.kind == kind)).all()
    for v in rows:
        if v.row_id in out:
            out[v.row_id][str(v.user_id)] = v.value
    return out


def write(kind: str, row_id: int, person: str, value: str) -> None:
    """Set, or clear by setting the value already held.

    Clearing matters: "no opinion recorded" and "I could go either way" are
    different answers, and a control that cannot return to the first one
    turns every accidental click into a permanent preference.
    """
    if person not in PEOPLE or value not in VALUES:
        return
    uid = int(person)
    # Twice at most: another tab can insert between our read and our insert,
    # and the unique index then rejects ours. The second pass sees its row.
    for attempt in (1, 2):
        with Session(_engine()) as s:
            row = s.exec(select(Verdict).where(
                Verdict.kind == kind, Verdict.row_id == row_id,
                Verdict.user_id == uid)).first()
            if row is None:
                s.add(Verdict(user_id=uid, kind=kind, row_id=row_id, value=value))
            elif row.value == value:
                s.delete(row)
            else:
                row.value = value
                s.add(row)
            try:
                s.commit()
                return
            except IntegrityError:
                if attempt == 2:
                    raise


async def write_as(state: rx.State, kind: str, row_id: int, person: str, value: str) -> bool:
    """Write only the vote of the person selected in this browser. The other
    row's buttons are disabled, but a handler must not trust the client."""
    me = (await state.get_state(ProfileState)).me
    if person != me:
        return False
    write(kind, row_id, person, value)
    return True


def agreed(verdicts: dict[str, str]) -> bool:
    """Both said yes. The query the app could not answer before this table."""
    return all(verdicts.get(p) == UP for p in PEOPLE)


def summarise(verdicts: dict[str, str], names: dict[str, str]) -> str:
    if agreed(verdicts):
        return "both yes"
    said = [p for p in PEOPLE if verdicts.get(p)]
    if not said:
        return ""
    return " · ".join(f"{(names.get(p) or p)[:1].upper()}{GLYPH[verdicts[p]]}" for p in said)


def control(verdicts, on_click) -> rx.Component:
    """Your three buttons, and the other person's answer as one small initial.
    `verdicts` is a Var holding {slot: value}.

    Only your own vote is a control: the other person's was never clickable,
    so drawing it as three disabled buttons spent six buttons per row on what
    one coloured letter says. Both "yes" becomes a match, the thing the votes
    exist to find. With nobody picked in the header, both answers show as
    initials and the header is where you pick.

    `on_click` takes (person, value) and is built by the caller, which is what
    binds the row id — the page owns the event because it has to reload its own
    rows afterwards.
    """
    if isinstance(verdicts, dict):     # pages pass {slot: Var}; indexing by a Var needs a Var
        verdicts = rx.Var.create(verdicts)
    other = rx.cond(ProfileState.me == PEOPLE[0], PEOPLE[1], PEOPLE[0])
    both_up = (verdicts[PEOPLE[0]] == UP) & (verdicts[PEOPLE[1]] == UP)

    def pill(person) -> rx.Component:
        v = verdicts[person]
        return rx.el.span(
            ProfileState.initials[person],
            rx.cond(v != "", rx.match(v, *[(k, GLYPH[k]) for k in VALUES], ""), ""),
            title=rx.match(v, *[(k, ProfileState.names[person] + f": {WORD[k]}") for k in VALUES],
                           ProfileState.names[person] + ": not yet"),
            class_name="vote-pill",
            custom_attrs={"data-vote": rx.cond(v != "", v, "none")},
        )

    def mine(person) -> rx.Component:
        return rx.hstack(
            *[rx.el.button(
                GLYPH[v], type="button",
                aria_label=f"I say {WORD[v]}",
                aria_pressed=verdicts[person] == v,
                on_click=on_click(person, v),
                class_name="vote-btn",
                custom_attrs={"data-vote": v,
                              "data-on": rx.cond(verdicts[person] == v, "1", "0")},
            ) for v in VALUES],
            spacing="1", align="center",
        )

    return rx.hstack(
        rx.cond(ProfileState.me == "",
                rx.hstack(*[pill(p) for p in PEOPLE], spacing="1"),
                rx.hstack(mine(ProfileState.me), pill(other), spacing="2", align="center")),
        rx.cond(both_up, rx.el.span("match", class_name="vote-match"), rx.fragment()),
        spacing="2", align="center", class_name="verdicts")


def unvoted_row(state) -> rx.Component:
    """One chip per person: only the rows they have not voted on yet, so the
    backlog of unanswered rows can be worked through. `state` needs `unvoted`
    and `set_unvoted`. A row leaves the list the moment its vote lands."""
    return choice_row("to vote", state.unvoted, state.set_unvoted,
                      [(p, ProfileState.names[p]) for p in PEOPLE])
