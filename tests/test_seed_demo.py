"""Checks for scripts/seed/seed_demo.py: made-up data, and only into an empty ledger.

    hearth/.venv/bin/python tests/test_seed_demo.py
"""
import importlib.util
import os
import pathlib
import subprocess
import sys

import _db  # first: never the real hearth.db
_db.migrate()

from sqlmodel import Session, select  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/seed/seed_demo.py"
spec = importlib.util.spec_from_file_location("seed_demo", SCRIPT)
seed = importlib.util.module_from_spec(spec)
spec.loader.exec_module(seed)


def test_fills_an_empty_ledger():
    from hearth.core import household
    from datetime import date, timedelta
    from hearth.core.models import Chore, ChoreDone, Place, Recipe, RecipeStep
    from hearth.pages import chores as C

    seed.main()
    assert household.names() == {"1": "Alex", "2": "Sam"}
    assert household.settings().setup_done and household.home() == seed.VIENNA
    with Session(seed.ENGINE) as s:
        assert len(s.exec(select(Recipe)).all()) == len(seed.RECIPES)
        assert len(s.exec(select(Place)).all()) == len(seed.PLACES)
        assert s.exec(select(RecipeStep)).first() is not None
        today = date.today()
        chores = s.exec(select(Chore)).all()
        assert len(chores) == len(seed.CHORES)
        done = s.exec(select(ChoreDone)).all()
        assert {d.user_id for d in done} == {1, 2}
        assert all(today - timedelta(days=60) <= d.day <= today for d in done)
        for c in chores:   # last_done is the newest tick, as pages/chores.py keeps it
            days = [d.day for d in done if d.chore_id == c.id]
            assert c.last_done == (max(days) if days else None), c.name
        assert len(C.due_names(s, today)) >= 2, "the screenshot needs due rows"
        assert any(c.every_days is None for c in chores)
        from hearth.core.models import Bill, BudgetCategory, Spend
        from hearth.pages import budget as B
        assert len(s.exec(select(Bill)).all()) == len(seed.BILLS)
        cats = s.exec(select(BudgetCategory)).all()
        assert len(cats) == len(seed.BUDGET)
        spent = B.spent_by_category(s, *B.month_bounds(today))
        assert any(spent.get(c.id, 0) > c.monthly_cents for c in cats), "a row over its limit"
        assert {sp.user_id for sp in s.exec(select(Spend)).all()} == {1, 2}
        assert B.balance(s) != 0, "the screenshot needs a Settle up"
        from hearth.core.models import CheckIn
        from hearth.pages import checkin as CK
        rows = s.exec(select(CheckIn)).all()
        assert {r.user_id for r in rows} == {1, 2}
        assert all(1 <= r.mood <= 5 and 1 <= r.connection <= 5 for r in rows)
        assert CK.done_today(s, today) == {1: True, 2: False}, "Alex done, Sam not yet"
        assert all(w[1] is not None for w in CK.weekly(s, 1, today)), "8 full weeks for the trend"


def test_never_twice_and_never_into_a_real_ledger():
    try:
        seed.main()
    except SystemExit as e:
        assert "not empty" in str(e)
    else:
        raise AssertionError("seeded a ledger that already had data")
    env = {k: v for k, v in os.environ.items() if k != "HEARTH_DATA_DIR"}
    out = subprocess.run([sys.executable, str(SCRIPT)], env=env, capture_output=True, text=True)
    assert out.returncode != 0 and "HEARTH_DATA_DIR" in out.stderr


if __name__ == "__main__":
    for fn in (test_fills_an_empty_ledger, test_never_twice_and_never_into_a_real_ledger):
        fn()
        print(f"  ok  {fn.__name__}")
    print("demo seed checks passed")
