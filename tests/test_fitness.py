"""Checks for /fitness: a set's parsing, "last time" and the best, the stretch
streak, a routine stepping through both sides, and a logged set landing on the
person who logged it.

    ./hearth/.venv/bin/python tests/test_fitness.py
"""
import datetime as dt

import reflex as rx
from sqlmodel import Session, select              # noqa: E402

import _db  # first: never the real hearth.db
_db.migrate()

from hearth.core.models import WorkoutSet         # noqa: E402
from hearth.core.state import ENGINE              # noqa: E402
from hearth.core.verdicts import PEOPLE           # noqa: E402
from hearth.pages import fitness as F             # noqa: E402

TODAY = dt.date(2026, 10, 9)


def state():
    return rx.State(_reflex_internal_init=True).get_substate(
        F.FitnessState.get_full_name().split(".")[1:])


def test_the_page_renders_before_load():
    """The prod build prerenders from the defaults: every per-person var needs
    a key for each slot, or `today_sets["2"]` throws at build time."""
    st = state()
    for var in ("today_sets", "sessions", "previous", "stretch_summary"):
        assert set(getattr(st, var)) == set(PEOPLE), f"{var} lacks a person"
    js = str(F.page().render())
    assert "Log set" in js and "exercises-2" in js and "Morning wake-up" in js


def test_a_set_needs_an_exercise_and_reps():
    assert F.parse_set("  bench   press ", "62,5", "8") == ("bench press", 62.5, 8)
    assert F.parse_set("Push-up", "", "20") == ("Push-up", 0.0, 20), "bodyweight"
    for bad in (("", "60", "8"), ("Squat", "60", "0"), ("Squat", "lots", "5"),
                ("Squat", "60", ""), ("Squat", "900", "5")):
        assert F.parse_set(*bad) is None, f"{bad} was accepted"
    assert F.show_set(62.5, 8) == "62.5 kg × 8" and F.show_set(0, 20) == "× 20"


def test_last_time_is_the_latest_earlier_session_and_the_best():
    d, now = dt.date, dt.date(2026, 10, 15)
    sets = [(d(2026, 10, 8), "Squat", 70.0, 5), (d(2026, 10, 12), "Squat", 60.0, 8),
            (d(2026, 10, 12), "Squat", 60.0, 7), (now, "Squat", 80.0, 3),
            (d(2026, 10, 12), "Plank", 0.0, 60)]
    assert F.last_time(sets, "squat", now) == \
        "Last time, 12 Oct: 60 kg × 8, 60 kg × 7 · best 80 kg"
    assert F.last_time(sets, "Plank", now) == "Last time, 12 Oct: × 60"
    assert F.last_time(sets, "Deadlift", now) == ""
    assert F.last_time(sets, "Squat", d(2026, 10, 8)) == "", "nothing before the first"


def test_the_streak_counts_back_from_today_or_yesterday():
    days = {TODAY - dt.timedelta(days=i) for i in (1, 2, 3, 5)}
    assert F.streak(days, TODAY) == 3, "not yet today still keeps yesterday's run"
    assert F.streak(days | {TODAY}, TODAY) == 4
    assert F.streak({TODAY - dt.timedelta(days=2)}, TODAY) == 0


def test_a_routine_runs_both_sides_and_steps_through():
    plan = F.steps("Desk break")
    assert [n for n, _, _ in plan[:3]] == ["Chin tucks", "Upper trap stretch, left",
                                           "Upper trap stretch, right"]
    assert all(F.minutes(r) >= 1 for r in F.ROUTINES)
    st = state()
    st.routine, st.running, st.step = "Desk break", "1", 0
    st._show()
    assert st.position == f"1 of {len(plan)}" and st.next_name == plan[1][0]
    st.skip()                       # not the last step, so nothing is logged
    assert st.step == 1 and st.now_name == plan[1][0] and st.left == plan[1][1]
    st.stop()
    assert st.running == ""
    st.skip()
    assert st.step == 1, "skip after stop does nothing"


def test_a_set_lands_on_the_person_who_logged_it():
    st = state()
    st.new_exercise, st.new_kg, st.new_reps = "bench press", "60", "8"
    st.log_set("2")
    st.log_set("9")                 # not a slot: refused
    assert "reps" in st.notice
    with Session(ENGINE) as s:
        rows = s.exec(select(WorkoutSet)).all()
        assert [(w.user_id, w.exercise) for w in rows] == [(2, "Bench press")], \
            "the known spelling is kept, and only slot 2 got the set"
        for w in rows:
            s.delete(w)
        s.commit()
    assert [r.shown for r in st.today_sets["2"]] == ["60 kg × 8"] and not st.today_sets["1"]


if __name__ == "__main__":
    for fn in (test_the_page_renders_before_load,
               test_a_set_needs_an_exercise_and_reps,
               test_last_time_is_the_latest_earlier_session_and_the_best,
               test_the_streak_counts_back_from_today_or_yesterday,
               test_a_routine_runs_both_sides_and_steps_through,
               test_a_set_lands_on_the_person_who_logged_it):
        fn()
        print(f"  ok  {fn.__name__}")
    print("fitness checks passed")
