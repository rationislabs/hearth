"""Checks for /admin: a bill's amount reads as the page shows it, falls due on
its own cycle, and "paid" holds for its due month only.

    ./hearth/.venv/bin/python tests/test_admin.py
"""
import reflex as rx
from sqlmodel import Session, select              # noqa: E402

import _db  # first: never the real hearth.db
_db.migrate()

from hearth.core.models import Bill               # noqa: E402
from hearth.core.state import ENGINE              # noqa: E402
from hearth.pages import admin as A               # noqa: E402

PREFIX = "zz-test-admin-"


def state():
    return rx.State(_reflex_internal_init=True).get_substate(
        A.AdminState.get_full_name().split(".")[1:])


def test_amounts_read_as_euros():
    assert A.parse_cents("12,50") == 1250 and A.parse_cents("€9.99") == 999
    assert A.parse_cents("12") == 1200 and A.parse_cents("twelve") is None
    assert A.euros(123456) == "€1,234.56"


def test_absurd_amounts_are_refused_not_crashed_on():
    """inf, nan and numbers past any household budget used to raise in round()
    or in SQLite's integer column, and the page showed a generic error."""
    for text in ("inf", "-inf", "nan", "1e400", "1e17", "1_000"):
        assert A.parse_cents(text) is None, text
    assert A.parse_cents("9999999,99") == 999999999


def test_a_bill_falls_due_on_its_own_cycle():
    import datetime as dt
    d = dt.date
    assert A.cycle_month(d(2026, 10, 15), 1, None) == d(2026, 10, 1), "monthly"
    assert A.cycle_month(d(2026, 10, 15), 12, 3) == d(2026, 3, 1), "yearly, due in March"
    assert A.cycle_month(d(2026, 2, 1), 12, 3) == d(2025, 3, 1), "before this year's"
    assert A.cycle_month(d(2026, 10, 15), 2, 1) == d(2026, 9, 1), "every 2 months from Jan"
    assert A.cycle_month(d(2026, 10, 15), 6, None) is None, "no month, no cycle"
    assert A.cycle_months(2, 1) == "Jan · Mar · May · Jul · Sep · Nov"
    assert A.cycle_months(3, 11) == "Nov · Feb · May · Aug", "wraps past December"
    assert A.cycle_months(12, 3) == A.cycle_months(1, None) == A.cycle_months(6, None) == ""
    assert A.next_due(d(2026, 10, 15), 1, None, 3) == d(2026, 11, 3), "this month's has passed"
    assert A.next_due(d(2026, 10, 15), 12, 3, 1) == d(2027, 3, 1)
    assert A.next_due(d(2026, 2, 10), 1, None, 31) == d(2026, 2, 28), "short month"


def test_paid_is_this_month_only():
    st, ids = state(), []
    try:
        st.new_bill, st.new_amount, st.new_due = PREFIX + "rent", "900", "1"
        st.add_bill()
        with Session(ENGINE) as s:
            ids.append(s.exec(select(Bill).where(Bill.name == PREFIX + "rent")).one().id)
        st.toggle_paid(ids[0])
        assert next(b for b in st.bills if b.id == ids[0]).paid
        with Session(ENGINE) as s:
            b = s.get(Bill, ids[0])
            b.paid_month = "2000-01"
            s.add(b)
            s.commit()
        st.load()
        assert not next(b for b in st.bills if b.id == ids[0]).paid, \
            "a month marked paid long ago is not this month"
        st.new_bill, st.new_due = PREFIX + "bad", "32"
        st.add_bill()
        assert "1-31" in st.notice
    finally:
        with Session(ENGINE) as s:
            for i in ids:
                s.delete(s.get(Bill, i))
            s.commit()


if __name__ == "__main__":
    for fn in (test_amounts_read_as_euros, test_absurd_amounts_are_refused_not_crashed_on,
               test_a_bill_falls_due_on_its_own_cycle,
               test_paid_is_this_month_only):
        fn()
        print(f"  ok  {fn.__name__}")
    print("admin checks passed")
