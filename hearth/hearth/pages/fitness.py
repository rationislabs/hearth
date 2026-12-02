"""Fitness: workouts and stretching, for whoever is picked in the header.

Workout: log a set (exercise, kg, reps), and see what you did last time and
your best while you type. A day's sets are a session.

Stretch: pick a routine, and a timer walks you through it one stretch at a
time. A routine you finish is logged, for the streak.

Rows belong to a person by user id, like every other per-person row; the page
shows the section of the person picked in the header (core/profile.py).
"""
from __future__ import annotations

import asyncio
import dataclasses
import datetime as dt

import reflex as rx
from sqlmodel import Session, select

from ..core import household as H
from ..core.models import StretchLog, WorkoutSet
from ..core.profile import ProfileState
from ..core.state import ENGINE
from ..core.ui import data_table, empty_state, notice_toast, page_shell
from ..core.verdicts import PEOPLE

DIM = {"color": "var(--dim)"}

EXERCISES = [
    "Bench press", "Incline dumbbell press", "Overhead press", "Lateral raise",
    "Push-up", "Dip", "Pull-up", "Lat pulldown", "Seated cable row", "Bent-over row",
    "Squat", "Front squat", "Deadlift", "Romanian deadlift", "Leg press", "Lunge",
    "Hip thrust", "Leg curl", "Leg extension", "Calf raise", "Bicep curl",
    "Tricep pushdown", "Plank", "Hanging leg raise", "Glute bridge",
]

# (stretch, seconds, cue, both sides). A two-sided stretch becomes two steps.
ROUTINES: dict[str, list[tuple[str, int, str, bool]]] = {
    "Morning wake-up": [
        ("Neck rolls", 30, "Slow half circles, ear to shoulder, never back.", False),
        ("Shoulder rolls", 30, "Big circles backwards, then forwards.", False),
        ("Cat-cow", 45, "On all fours: round the back on the out-breath, arch on the in.", False),
        ("Standing side bend", 20, "Arm overhead, lean away, hips stay square.", True),
        ("Forward fold", 40, "Knees soft, let the head and arms hang.", False),
        ("Hip circles", 30, "Hands on hips, wide slow circles both ways.", False),
        ("Chest opener", 30, "Hands clasped behind you, lift them and open the chest.", False),
        ("Calf stretch", 30, "Hands on a wall, back heel down, back knee straight.", True),
    ],
    "Desk break": [
        ("Chin tucks", 30, "Slide the chin straight back, hold a breath, release.", False),
        ("Upper trap stretch", 30, "Ear towards shoulder, the other hand reaching down.", True),
        ("Doorway chest stretch", 40, "Forearms on the frame, step through gently.", False),
        ("Seated twist", 30, "Sit tall, turn from the ribs, hand on the chair back.", True),
        ("Wrist flexor stretch", 30, "Arm straight, palm up, ease the fingers back.", True),
        ("Standing hip flexor", 30, "Short lunge, tuck the pelvis, squeeze the back glute.", True),
    ],
    "After a workout": [
        ("Quad stretch", 40, "Heel to glute, knees together, stand tall.", True),
        ("Hamstring stretch", 40, "Heel on a step, hinge from the hips, back flat.", True),
        ("Kneeling hip flexor", 40, "Back knee down, tuck the pelvis, lean forward a little.", True),
        ("Figure four", 45, "On your back, ankle over knee, pull the thigh in.", True),
        ("Cross-body shoulder", 30, "Arm across the chest, press it in above the elbow.", True),
        ("Overhead triceps", 30, "Hand down the back, the other hand eases the elbow.", True),
        ("Calf stretch", 30, "Hands on a wall, back heel down, back knee straight.", True),
    ],
    "Evening wind-down": [
        ("Child's pose", 60, "Knees wide, arms long, breathe into the back.", False),
        ("Supine twist", 45, "Knees to one side, shoulders stay down.", True),
        ("Figure four", 45, "On your back, ankle over knee, pull the thigh in.", True),
        ("Butterfly", 45, "Soles together, sit tall, let the knees drop.", False),
        ("Happy baby", 45, "On your back, hold the feet, knees towards the armpits.", False),
        ("Legs up the wall", 90, "Hips close to the wall, arms out, just breathe.", False),
    ],
}


def steps(routine: str) -> list[tuple[str, int, str]]:
    """The routine with each two-sided stretch done left, then right."""
    out = []
    for name, secs, cue, sides in ROUTINES[routine]:
        out += ([(f"{name}, left", secs, cue), (f"{name}, right", secs, cue)]
                if sides else [(name, secs, cue)])
    return out


def minutes(routine: str) -> int:
    return max(1, round(sum(s for _, s, _ in steps(routine)) / 60))


def parse_set(exercise: str, kg: str, reps: str) -> tuple[str, float, int] | None:
    """A loggable set, or None. kg may be blank (bodyweight) or use a comma."""
    exercise = " ".join(exercise.split())[:60]
    try:
        w = float(kg.replace(",", ".")) if kg.strip() else 0.0
        r = int(reps)
    except ValueError:
        return None
    if not exercise or not 0 <= w <= 500 or not 1 <= r <= 200:
        return None
    return exercise, round(w, 2), r


def show_set(kg: float, reps: int) -> str:
    return f"{kg:g} kg × {reps}" if kg else f"× {reps}"


def streak(days: set[dt.date], today: dt.date) -> int:
    """Days in a row with a stretch, ending today, or yesterday if not yet today."""
    d = today if today in days else today - dt.timedelta(days=1)
    n = 0
    while d in days:
        n, d = n + 1, d - dt.timedelta(days=1)
    return n


def last_time(sets: list[tuple[dt.date, str, float, int]], exercise: str,
              today: dt.date) -> str:
    """'Last time, 12 Oct: 60 kg × 8, 60 kg × 8 · best 65 kg', from sets
    before today, ordered as logged; '' for an exercise never done."""
    mine = [s for s in sets if s[1].lower() == exercise.strip().lower()]
    before = [s for s in mine if s[0] < today]
    if not before:
        return ""
    last = max(s[0] for s in before)
    text = (f"Last time, {last.strftime('%-d %b')}: "
            + ", ".join(show_set(s[2], s[3]) for s in before if s[0] == last))
    best = max(s[2] for s in mine)
    return text + (f" · best {best:g} kg" if best else "")


@dataclasses.dataclass
class SetRow:
    id: int
    exercise: str
    n: str
    shown: str


class FitnessState(rx.State):
    # Every per-person var has a key for each slot: the prod build prerenders
    # from these defaults (see ProfileState).
    today_sets: dict[str, list[SetRow]] = {p: [] for p in PEOPLE}
    sessions: dict[str, list[dict[str, str]]] = {p: [] for p in PEOPLE}
    previous: dict[str, str] = {p: "" for p in PEOPLE}
    stretch_summary: dict[str, str] = {p: "" for p in PEOPLE}
    known: list[str] = EXERCISES
    new_exercise: str = ""
    new_kg: str = ""
    new_reps: str = ""
    notice: str = ""
    _sets: dict[str, list[tuple]] = {}

    # the stretch timer: one at a time, for one person
    routine: str = list(ROUTINES)[0]
    running: str = ""                   # the person it is running for
    paused: bool = False
    step: int = 0
    left: int = 0
    now_name: str = ""
    now_cue: str = ""
    next_name: str = ""
    position: str = ""
    _run: int = 0

    @rx.event
    def load(self):
        today = dt.date.today()
        with Session(ENGINE) as s:
            sets = s.exec(select(WorkoutSet).order_by(WorkoutSet.id)).all()
            stretched = s.exec(select(StretchLog)).all()
        names = {e.lower(): e for e in EXERCISES}
        for w in sets:
            names.setdefault(w.exercise.lower(), w.exercise)
        self.known = sorted(names.values())
        for p in PEOPLE:
            mine = [w for w in sets if str(w.user_id) == p]
            self._sets[p] = [(w.day, w.exercise, w.kg, w.reps) for w in mine]
            count: dict[str, int] = {}
            rows = []
            for w in mine:
                if w.day == today:
                    count[w.exercise] = count.get(w.exercise, 0) + 1
                    rows.append(SetRow(id=w.id, exercise=w.exercise,
                                       n=str(count[w.exercise]), shown=show_set(w.kg, w.reps)))
            self.today_sets[p] = rows
            days = sorted({w.day for w in mine}, reverse=True)[:6]
            self.sessions[p] = [self._session(mine, d) for d in days]
            self.previous[p] = last_time(self._sets[p], self.new_exercise, today)
            done = [x for x in stretched if str(x.user_id) == p]
            week = [x for x in done if x.day > today - dt.timedelta(days=7)]
            n = streak({x.day for x in done}, today)
            self.stretch_summary[p] = (
                f"{len(week)} in the last 7 days, {sum(x.minutes for x in week)} min"
                + (f" · {n}-day streak" if n > 1 else "")) if done else ""
        self.today_sets, self.sessions = dict(self.today_sets), dict(self.sessions)
        self.previous, self.stretch_summary = dict(self.previous), dict(self.stretch_summary)

    @staticmethod
    def _session(mine: list, day: dt.date) -> dict[str, str]:
        sets = [w for w in mine if w.day == day]
        per: dict[str, int] = {}
        for w in sets:
            per[w.exercise] = per.get(w.exercise, 0) + 1
        volume = sum(w.kg * w.reps for w in sets)
        return {"day": day.strftime("%a %-d %b"),
                "what": ", ".join(f"{e} {n}×" for e, n in per.items()),
                "volume": f"{volume:,.0f} kg" if volume else ""}

    @rx.event
    def set_new_exercise(self, v: str):
        self.new_exercise = v
        today = dt.date.today()
        self.previous = {p: last_time(self._sets.get(p, []), v, today) for p in PEOPLE}

    @rx.event
    def set_new_kg(self, v: str):
        self.new_kg = v

    @rx.event
    def set_new_reps(self, v: str):
        self.new_reps = v

    @rx.event
    def log_set(self, person: str):
        got = parse_set(self.new_exercise, self.new_kg, self.new_reps)
        if person not in PEOPLE or not got:
            self.notice = "a set needs an exercise and reps (1–200); kg may be blank"
            return
        exercise, kg, reps = got
        # the spelling already in use, so "bench press" joins "Bench press"
        exercise = next((k for k in self.known if k.lower() == exercise.lower()), exercise)
        with Session(ENGINE) as s:
            s.add(WorkoutSet(user_id=int(person), exercise=exercise, kg=kg, reps=reps))
            s.commit()
        self.new_exercise = exercise          # kept, with kg and reps: sets come in runs
        self.notice = ""
        self.load()

    @rx.event
    def remove_set(self, sid: int):
        with Session(ENGINE) as s:
            w = s.get(WorkoutSet, sid)
            if w:
                s.delete(w)
                s.commit()
        self.load()

    @rx.event
    def set_routine(self, v: str):
        if v in ROUTINES:
            self.routine = v

    def _show(self):
        plan = steps(self.routine)
        name, secs, cue = plan[self.step]
        self.now_name, self.now_cue, self.left = name, cue, secs
        self.next_name = plan[self.step + 1][0] if self.step + 1 < len(plan) else "the end"
        self.position = f"{self.step + 1} of {len(plan)}"

    def _advance(self):
        """On to the next stretch; past the last one, log the routine."""
        if self.step + 1 < len(steps(self.routine)):
            self.step += 1
            self._show()
            return
        with Session(ENGINE) as s:
            s.add(StretchLog(user_id=int(self.running), routine=self.routine,
                             minutes=minutes(self.routine)))
            s.commit()
        who = H.names().get(self.running, "")
        self.notice = f"{self.routine} done" + (f", {who}" if who else "")
        self.running = ""
        self.load()

    @rx.event(background=True)
    async def start(self, person: str):
        async with self:
            if self.running or person not in PEOPLE:
                return
            self.running, self.paused, self.step = person, False, 0
            self._run += 1
            run = self._run
            self._show()
        while True:
            await asyncio.sleep(1)
            async with self:
                if self._run != run or not self.running:
                    return
                if self.paused:
                    continue
                self.left -= 1
                if self.left <= 0:
                    self._advance()

    @rx.event
    def toggle_pause(self):
        self.paused = not self.paused

    @rx.event
    def skip(self):
        if self.running:
            self._advance()

    @rx.event
    def stop(self):
        self.running = ""


def _set_row(r: rx.Var) -> rx.Component:
    return rx.table.row(
        rx.table.row_header_cell(rx.text(r.exercise, size="2")),
        rx.table.cell(rx.text(r.n, size="1", class_name="tnum", style=DIM)),
        rx.table.cell(rx.text(r.shown, size="2", class_name="tnum")),
        rx.table.cell(rx.button("Remove", size="1", variant="ghost", color_scheme="red",
                                on_click=FitnessState.remove_set(r.id))),
    )


def _timer() -> rx.Component:
    return rx.card(
        rx.vstack(
            rx.hstack(rx.text(FitnessState.routine, size="1", style=DIM),
                      rx.spacer(),
                      rx.text(FitnessState.position, size="1", class_name="tnum", style=DIM),
                      width="100%"),
            rx.heading(FitnessState.now_name, size="6", as_="h3"),
            rx.text(FitnessState.now_cue, size="2"),
            rx.text(FitnessState.left, size="9", weight="bold", class_name="tnum"),
            rx.text("Next: " + FitnessState.next_name, size="1", style=DIM),
            rx.hstack(
                rx.button(rx.cond(FitnessState.paused, "Resume", "Pause"),
                          on_click=FitnessState.toggle_pause, size="2", variant="soft"),
                rx.button("Skip", on_click=FitnessState.skip, size="2", variant="surface"),
                rx.button("Stop", on_click=FitnessState.stop, size="2", variant="ghost",
                          color_scheme="red"),
                spacing="2",
            ),
            spacing="2", align="center", width="100%",
        ),
        width="100%", max_width="28rem",
    )


def section(person: str) -> rx.Component:
    datalist = f"exercises-{person}"
    return rx.vstack(
        rx.heading("Workout", size="5", as_="h2", class_name="block-head"),
        rx.hstack(
            rx.input(placeholder="Exercise", value=FitnessState.new_exercise,
                     on_change=FitnessState.set_new_exercise, width="14rem",
                     custom_attrs={"list": datalist, "aria-label": "Exercise"}),
            rx.el.datalist(rx.foreach(FitnessState.known, lambda e: rx.el.option(value=e)),
                           id=datalist),
            rx.input(placeholder="kg", value=FitnessState.new_kg, input_mode="decimal",
                     on_change=FitnessState.set_new_kg, width="5rem",
                     custom_attrs={"aria-label": "Weight, kg"}),
            rx.input(placeholder="reps", value=FitnessState.new_reps, input_mode="numeric",
                     on_change=FitnessState.set_new_reps, width="5rem",
                     custom_attrs={"aria-label": "Reps"}),
            rx.button("Log set", on_click=FitnessState.log_set(person), size="2",
                      variant="soft"),
            spacing="2", wrap="wrap", align="center",
        ),
        rx.cond(FitnessState.previous[person] != "",
                rx.text(FitnessState.previous[person], size="1", class_name="tnum", style=DIM),
                rx.fragment()),
        data_table(["Exercise", "Set", "Weight × reps", ""],
                   FitnessState.today_sets[person], _set_row,
                   empty=empty_state("No sets today.")),
        rx.foreach(FitnessState.sessions[person], lambda d: rx.hstack(
            rx.text(d["day"], size="1", class_name="tnum", style={**DIM, "whiteSpace": "nowrap"}),
            rx.text(d["what"], size="1"),
            rx.text(d["volume"], size="1", class_name="tnum", style={**DIM, "whiteSpace": "nowrap"}),
            spacing="3", align="baseline")),

        rx.heading("Stretch", size="5", as_="h2", class_name="block-head"),
        rx.cond(
            FitnessState.running == person,
            _timer(),
            rx.hstack(
                rx.select(list(ROUTINES), value=FitnessState.routine,
                          on_change=FitnessState.set_routine,
                          custom_attrs={"aria-label": "Routine"}),
                rx.text(rx.match(FitnessState.routine,
                                 *[(r, f"{minutes(r)} min, {len(steps(r))} stretches")
                                   for r in ROUTINES], ""),
                        size="1", style=DIM),
                rx.button("Start", on_click=FitnessState.start(person), size="2",
                          variant="soft", disabled=FitnessState.running != ""),
                spacing="2", wrap="wrap", align="center",
            ),
        ),
        rx.cond(FitnessState.stretch_summary[person] != "",
                rx.text(FitnessState.stretch_summary[person], size="1", class_name="tnum", style=DIM),
                rx.text("No stretches yet.", size="1", style=DIM)),
        rx.text("Gentle, never into pain. Stop if anything hurts.", size="1",
                style=DIM),
        spacing="4", width="100%", align="start",
    )


def page() -> rx.Component:
    return page_shell(
        "Fitness", "/fitness",
        notice_toast(FitnessState.notice),
        rx.match(
            ProfileState.me,
            *[(p, section(p)) for p in PEOPLE],
            rx.text("Pick who you are at the top; workouts and stretches are kept "
                    "per person.", class_name="prose"),
        ),
    )
