"""Checks for the shared budget: the tables, spending per category per month,
the bills line, the 50/50 balance and Settle up.

    hearth/.venv/bin/python tests/test_budget.py
"""
import asyncio
import datetime as dt

import reflex as rx
from sqlmodel import Session, select                       # noqa: E402

import _db  # first: never the real hearth.db
_db.migrate()

from hearth.core.models import Bill, BudgetCategory, Spend    # noqa: E402
from hearth.core.profile import ProfileState                 # noqa: E402
from hearth.core.state import ENGINE                        # noqa: E402
from hearth.pages import budget as B                         # noqa: E402

TODAY = dt.date.today()


def wipe():
    """Each check starts from an empty budget: the balance is over all rows."""
    with Session(ENGINE) as s:
        for model in (Spend, BudgetCategory, Bill):
            for row in s.exec(select(model)).all():
                s.delete(row)
        s.commit()


def cat(name: str, cents: int) -> int:
    with Session(ENGINE) as s:
        c = BudgetCategory(name=name, monthly_cents=cents)
        s.add(c)
        s.commit()
        s.refresh(c)
        return c.id


def test_tables_exist_after_migrating():
    wipe()
    cid = cat("Groceries", 40000)
    with Session(ENGINE) as s:
        s.add(Spend(day=TODAY, cents=1234, category_id=cid, user_id=1))
        s.commit()
        sp = s.exec(select(Spend)).one()
        assert sp.note == "" and sp.settle is False and sp.cents == 1234


def test_month_bounds():
    assert B.month_bounds(dt.date(2026, 2, 14)) == (dt.date(2026, 2, 1), dt.date(2026, 2, 28))
    assert B.month_bounds(dt.date(2026, 12, 31)) == (dt.date(2026, 12, 1), dt.date(2026, 12, 31))
    assert B.shift_month(dt.date(2026, 1, 1), -1) == dt.date(2025, 12, 1)
    assert B.shift_month(dt.date(2026, 12, 1), 1) == dt.date(2027, 1, 1)


def test_spent_by_category_counts_only_that_month():
    wipe()
    g = cat("Groceries", 40000)
    with Session(ENGINE) as s:
        B.add_spend(s, 1000, g, 1, "", dt.date(2026, 3, 1))
        B.add_spend(s, 2000, g, 2, "", dt.date(2026, 3, 31))
        B.add_spend(s, 4000, g, 2, "", dt.date(2026, 4, 1))
        B.add_spend(s, 500, None, 1, "", dt.date(2026, 3, 9))
        s.add(Spend(day=dt.date(2026, 3, 10), cents=9999, user_id=2, settle=True))
        s.commit()
        got = B.spent_by_category(s, *B.month_bounds(dt.date(2026, 3, 5)))
    assert got == {g: 3000, None: 500}, got


def test_deleting_a_category_leaves_its_spends_under_other():
    wipe()
    g = cat("Treats", 1000)
    with Session(ENGINE) as s:
        B.add_spend(s, 700, g, 1, "", TODAY)
        B.delete_category(s, g)
        assert s.get(BudgetCategory, g) is None
        got = B.spent_by_category(s, *B.month_bounds(TODAY))
    assert got == {None: 700}, got


def test_bills_per_month_spreads_long_cycles():
    wipe()
    with Session(ENGINE) as s:
        s.add(Bill(name="Rent", cents=90000))
        s.add(Bill(name="Insurance", cents=12000, every_months=12, due_month=3))
        s.commit()
        assert B.bills_per_month(s) == 91000


def test_balance_halves_shared_spends_and_rounds_once():
    wipe()
    with Session(ENGINE) as s:
        assert B.balance(s) == 0
        B.add_spend(s, 1, None, 1, "", TODAY)
        B.add_spend(s, 1, None, 1, "", TODAY)
        assert B.balance(s) == 1, "two half cents are one cent, not 0 twice"
        B.add_spend(s, 5000, None, 2, "", TODAY)
        assert B.balance(s) == -2499       # Alex is owed 1, owes 2500: owes 2499


def test_settle_up_zeroes_the_balance_and_is_a_no_op_at_zero():
    wipe()
    with Session(ENGINE) as s:
        B.add_spend(s, 4680, None, 1, "", TODAY)       # Sam owes Alex 23.40
        assert B.balance(s) == 2340
        assert B.settle(s, TODAY) == 2340
        assert B.balance(s) == 0
        row = s.exec(select(Spend).where(Spend.settle == True)).one()   # noqa: E712
        assert row.user_id == 2 and row.cents == 2340
        assert B.settle(s, TODAY) == 0
        assert len(s.exec(select(Spend).where(Spend.settle == True)).all()) == 1  # noqa: E712
        B.add_spend(s, 1000, None, 2, "", TODAY)       # now Alex owes Sam 5
        assert B.settle(s, TODAY) == 500 and B.balance(s) == 0


def test_balance_line_names_the_debtor():
    names = {"1": "Alex", "2": "Sam"}
    assert B.balance_line(2340, names) == "Sam owes Alex €23.40"
    assert B.balance_line(-500, names) == "Alex owes Sam €5.00"
    assert B.balance_line(0, names) == "all square"
    assert B.balance_line(10, {}) == "person 2 owes person 1 €0.10"


def test_parse_amount_refuses_zero_negative_and_junk():
    assert B.parse_amount("12,50") == 1250 and B.parse_amount("€3") == 300
    for bad in ("", "0", "-4", "abc", "0,00"):
        try:
            B.parse_amount(bad)
        except ValueError:
            continue
        raise AssertionError(f"{bad!r} was accepted")


def _states():
    root = rx.State(_reflex_internal_init=True)
    b = root.get_substate(B.BudgetState.get_full_name().split(".")[1:])
    me = root.get_substate(ProfileState.get_full_name().split(".")[1:])
    b.load()
    return b, me


def test_add_spend_needs_a_person_and_an_amount():
    wipe()
    g = cat("Groceries", 40000)
    b, me = _states()
    me.me = ""
    b.new_amount, b.new_category = "12", str(g)
    asyncio.run(b.add_spend())
    assert "pick" in b.notice.lower()
    me.me = "1"
    for bad in ("", "-3", "abc"):
        b.notice, b.new_amount = "", bad
        asyncio.run(b.add_spend())
        assert b.notice, bad
    with Session(ENGINE) as s:
        assert not s.exec(select(Spend)).all()


def test_add_spend_shows_in_the_month_and_the_balance():
    wipe()
    g = cat("Groceries", 1000)
    b, me = _states()
    me.me = "2"
    b.new_amount, b.new_category, b.new_note = "12,40", str(g), "Billa"
    asyncio.run(b.add_spend())
    row = next(r for r in b.rows if r.name == "Groceries")
    assert row.over and row.left == "€2.40 over", row
    assert [sp.note for sp in b.spends] == ["Billa"] and b.new_amount == ""
    assert "owes" in b.balance_text and b.can_settle
    b.settle_up()
    assert b.balance_text == "all square" and not b.can_settle


def test_earlier_month_shows_its_own_spends():
    wipe()
    g = cat("Groceries", 1000)
    last = B.shift_month(TODAY.replace(day=1), -1)
    with Session(ENGINE) as s:
        B.add_spend(s, 300, g, 1, "old", last)
    b, _ = _states()
    assert not b.spends
    b.step(-1)
    assert [sp.note for sp in b.spends] == ["old"] and b.month_label == last.strftime("%B %Y")
    b.step(1)
    assert not b.spends


def test_category_limit_is_checked():
    wipe()
    b, _ = _states()
    b.new_cat_name, b.new_cat_limit = "Fun", "abc"
    b.add_category()
    assert b.notice and not b.rows
    b.new_cat_name, b.new_cat_limit = "Fun", "50"
    b.add_category()
    assert [r.name for r in b.rows] == ["Fun"]


def test_a_category_name_is_used_once():
    wipe()
    cat("Fun", 5000)
    b, _ = _states()
    b.new_cat_name, b.new_cat_limit = " fun ", "10"
    b.add_category()
    assert "already" in b.notice and [r.name for r in b.rows] == ["Fun"]


def test_settle_up_from_a_stale_tab_rechecks_instead_of_paying_a_new_amount():
    wipe()
    b, me = _states()
    with Session(ENGINE) as s:
        B.add_spend(s, 2000, None, 1, "", TODAY)          # Sam owes Alex 10
    b.load()
    with Session(ENGINE) as s:
        B.add_spend(s, 5000, None, 2, "", TODAY)          # meanwhile, on Sam's phone
    b.settle_up()
    with Session(ENGINE) as s:
        assert not s.exec(select(Spend).where(Spend.settle == True)).all()   # noqa: E712
    assert "changed" in b.notice and b.balance_text.endswith("owes person 2 €15.00")
    b.settle_up()                                         # now on the shown amount
    with Session(ENGINE) as s:
        assert B.balance(s) == 0
    assert "€15.00" in b.notice


def test_a_settle_up_is_listed_and_removing_it_restores_the_balance():
    wipe()
    b, _ = _states()
    with Session(ENGINE) as s:
        B.add_spend(s, 4680, None, 1, "", TODAY)
    b.load()
    b.settle_up()
    row = next(sp for sp in b.spends if sp.category == "settled up")
    assert row.amount == "€23.40"
    b.remove_spend(row.id)
    assert b.balance_text.endswith("€23.40") and b.can_settle


def test_changing_a_bill_reloads_the_budget_too():
    from hearth.pages import admin as AD
    root = rx.State(_reflex_internal_init=True)
    adm = root.get_substate(AD.AdminState.get_full_name().split(".")[1:])
    adm.new_bill, adm.new_amount = "zz Gym", "60"
    out = adm.add_bill()
    assert "BudgetState.load" in repr(out), out


def test_the_limit_box_holds_the_exact_limit():
    wipe()
    cat("Big", 1234567)
    b, _ = _states()
    assert b.rows[0].limit_raw == "12345.67"


def test_earlier_months_are_read_only_apart_from_remove():
    wipe()
    b, me = _states()
    me.me = "1"
    with Session(ENGINE) as s:
        B.add_spend(s, 1000, None, 1, "", TODAY)
    b.step(-1)
    b.new_amount = "5"
    asyncio.run(b.add_spend())
    b.settle_up()
    with Session(ENGINE) as s:
        assert len(s.exec(select(Spend)).all()) == 1
    assert b.offset == -1 and "this month" in b.notice


def test_a_spend_from_a_stale_tab_never_lands_in_a_deleted_category():
    wipe()
    g = cat("Home", 1000)
    b, me = _states()
    me.me = "1"
    with Session(ENGINE) as s:
        B.delete_category(s, g)                  # deleted in another tab
    b.new_amount, b.new_category = "42", str(g)  # this tab still offers it
    asyncio.run(b.add_spend())
    with Session(ENGINE) as s:
        assert s.exec(select(Spend)).one().category_id is None
    assert "other" in b.notice


def test_actions_on_rows_gone_elsewhere_say_so():
    wipe()
    g = cat("Fun", 1000)
    b, _ = _states()
    b.remove_spend(99999)
    assert b.notice == "already removed"
    with Session(ENGINE) as s:
        B.delete_category(s, g)
    b.set_limit(g, "50")
    assert b.notice == "that category was deleted" and not b.rows


def test_opening_admin_starts_on_this_month():
    import test_pages
    wipe()
    b, _ = _states()
    b.step(-2)
    b.open()
    assert b.offset == 0 and b.month_label == TODAY.strftime("%B %Y")
    assert "BudgetState.open" in test_pages.registration("/admin")


def test_admin_shows_budget_and_loads_it():
    import test_pages
    assert "BudgetState.open" in test_pages.registration("/admin")


def test_a_zero_limit_means_no_limit():
    wipe()
    g = cat("Gifts", 0)
    with Session(ENGINE) as s:
        B.add_spend(s, 2500, g, 1, "", TODAY)
    b, _ = _states()
    row = b.rows[0]
    assert (row.limit, row.left, row.limit_raw, row.over) == ("no limit", "", "", False), row
    b.new_cat_name, b.new_cat_limit = "Trips", ""
    b.add_category()
    with Session(ENGINE) as s:
        assert s.exec(select(BudgetCategory).where(BudgetCategory.name == "Trips")
                      ).one().monthly_cents == 0


def test_a_stale_tab_never_touches_a_category_that_reused_the_id():
    wipe()
    g = cat("Home", 1000)
    b, me = _states()                            # this tab still shows Home under g
    me.me = "1"
    with Session(ENGINE) as s:
        B.delete_category(s, g)                  # another tab deletes Home ...
        s.add(BudgetCategory(id=g, name="Fun", monthly_cents=5000))   # ... and adds Fun
        s.commit()
    b.new_amount, b.new_category = "42", str(g)
    asyncio.run(b.add_spend())
    assert "other" in b.notice
    b.load()                                     # now shows Fun; go stale again
    b.categories = [B.CatOption(id=str(g), name="Home")]
    b.set_limit(g, "1")
    assert b.notice == "that category was deleted"
    b.categories = [B.CatOption(id=str(g), name="Home")]
    b.confirm_id = g
    b.delete_category(g)
    assert b.notice == "that category was deleted"
    with Session(ENGINE) as s:
        fun = s.get(BudgetCategory, g)
        assert fun is not None and fun.name == "Fun" and fun.monthly_cents == 5000
        assert s.exec(select(Spend)).one().category_id is None


def test_deleting_a_category_asks_once_more():
    wipe()
    g = cat("Fun", 1000)
    b, _ = _states()
    b.toggle_edit()
    b.delete_category(g)
    with Session(ENGINE) as s:
        assert s.get(BudgetCategory, g) is not None
    assert b.confirm_id == g and "Confirm" in b.notice and "Fun" in b.notice
    b.delete_category(g)
    with Session(ENGINE) as s:
        assert s.get(BudgetCategory, g) is None
    assert b.confirm_id == 0 and "deleted" in b.notice
    g2 = cat("Food", 1000)
    b.load()
    b.delete_category(g2)
    b.toggle_edit()                              # leaving edit mode forgets the first press
    b.toggle_edit()
    b.delete_category(g2)
    with Session(ENGINE) as s:
        assert s.get(BudgetCategory, g2) is not None


if __name__ == "__main__":
    try:
        for fn in (test_tables_exist_after_migrating,
                   test_month_bounds,
                   test_spent_by_category_counts_only_that_month,
                   test_deleting_a_category_leaves_its_spends_under_other,
                   test_bills_per_month_spreads_long_cycles,
                   test_balance_halves_shared_spends_and_rounds_once,
                   test_settle_up_zeroes_the_balance_and_is_a_no_op_at_zero,
                   test_balance_line_names_the_debtor,
                   test_parse_amount_refuses_zero_negative_and_junk,
                   test_add_spend_needs_a_person_and_an_amount,
                   test_add_spend_shows_in_the_month_and_the_balance,
                   test_earlier_month_shows_its_own_spends,
                   test_category_limit_is_checked,
                   test_a_category_name_is_used_once,
                   test_settle_up_from_a_stale_tab_rechecks_instead_of_paying_a_new_amount,
                   test_a_settle_up_is_listed_and_removing_it_restores_the_balance,
                   test_changing_a_bill_reloads_the_budget_too,
                   test_the_limit_box_holds_the_exact_limit,
                   test_earlier_months_are_read_only_apart_from_remove,
                   test_a_spend_from_a_stale_tab_never_lands_in_a_deleted_category,
                   test_actions_on_rows_gone_elsewhere_say_so,
                   test_opening_admin_starts_on_this_month,
                   test_admin_shows_budget_and_loads_it,
                   test_a_zero_limit_means_no_limit,
                   test_a_stale_tab_never_touches_a_category_that_reused_the_id,
                   test_deleting_a_category_asks_once_more):
            fn()
            print(f"  ok  {fn.__name__}")
        print("budget checks passed")
    finally:
        wipe()
