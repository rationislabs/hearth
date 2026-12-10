"""Budget: the shared spending on /admin, above the bills.

Categories carry one monthly limit; a Spend is money one person paid, split
50/50. "Who owes whom" is recomputed from every Spend row each time, never
stored, so it cannot drift; Settle up writes one more row (settle=True) for
the amount owed. The bills join as one fixed line, their monthly average.

The rules are plain functions over a Session so the tests can drive them
without a browser; BudgetState below is the section.
"""
from __future__ import annotations

import dataclasses
import datetime as dt

import reflex as rx
from sqlmodel import Session, col, select

from ..core import household as H
from ..core.models import Bill, BudgetCategory, Spend
from ..core.profile import ProfileState
from ..core.state import ENGINE
from ..core.ui import header_cells, notice_toast
from .admin import euros, parse_cents


def month_bounds(day: dt.date) -> tuple[dt.date, dt.date]:
    first = day.replace(day=1)
    return first, shift_month(first, 1) - dt.timedelta(days=1)


def shift_month(first: dt.date, by: int) -> dt.date:
    m = first.year * 12 + first.month - 1 + by
    return dt.date(m // 12, m % 12 + 1, 1)


def parse_amount(text: str) -> int:
    """Cents of a spend: more than zero, or ValueError."""
    cents = parse_cents(text or "")
    if cents is None or cents <= 0:
        raise ValueError("an amount is a number above zero, like 12,50")
    return cents


def add_spend(s: Session, cents: int, category_id: int | None, user_id: int,
              note: str, day: dt.date) -> None:
    s.add(Spend(day=day, cents=cents, category_id=category_id, user_id=user_id,
                note=note.strip()))
    s.commit()


def _month_rows(s: Session, first: dt.date, last: dt.date) -> list[Spend]:
    """Spends and settlements in [first, last], newest first."""
    return list(s.exec(select(Spend).where(Spend.day >= first, Spend.day <= last)
                       .order_by(col(Spend.day).desc(), col(Spend.id).desc())).all())


def spent_by_category(s: Session, first: dt.date, last: dt.date) -> dict[int | None, int]:
    """Cents per category id in [first, last]; None is "other"."""
    out: dict[int | None, int] = {}
    for sp in _month_rows(s, first, last):
        if sp.settle:
            continue
        out[sp.category_id] = out.get(sp.category_id, 0) + sp.cents
    return out


def bills_per_month(s: Session) -> int:
    """The bills' monthly average: a yearly bill counts a twelfth, as /admin."""
    return round(sum(b.cents / max(b.every_months, 1) for b in s.exec(select(Bill)).all()))


def balance(s: Session) -> int:
    """Cents person 2 owes person 1 (negative: 1 owes 2), over every row.
    Kept in half cents until the end, so odd cents are not lost twice."""
    half = 0
    for sp in s.exec(select(Spend)).all():
        sign = 1 if sp.user_id == 1 else -1
        half += sign * sp.cents * (2 if sp.settle else 1)
    return round(half / 2)


def settle(s: Session, today: dt.date) -> int:
    """Record the debtor paying the balance back; the cents recorded, 0 if square."""
    owed = balance(s)
    if owed == 0:
        return 0
    s.add(Spend(day=today, cents=abs(owed), user_id=2 if owed > 0 else 1,
                note="settled up", settle=True))
    s.commit()
    return abs(owed)


def delete_category(s: Session, category_id: int) -> None:
    """Its spends stay, counted under "other"."""
    for sp in s.exec(select(Spend).where(Spend.category_id == category_id)).all():
        sp.category_id = None
        s.add(sp)
    c = s.get(BudgetCategory, category_id)
    if c is not None:
        s.delete(c)
    s.commit()


def live_category(s: Session, category_id: int, shown_name: str | None
                  ) -> BudgetCategory | None:
    """The category a tab shows as `shown_name` under this id, or None when it
    was deleted elsewhere, also when a new category has since reused the id."""
    c = s.get(BudgetCategory, category_id)
    return c if c is not None and c.name == shown_name else None


def _who(names: dict[str, str], uid: int) -> str:
    return names.get(str(uid)) or f"person {uid}"


def balance_line(owed: int, names: dict[str, str]) -> str:
    if owed == 0:
        return "all square"
    debtor, creditor = (2, 1) if owed > 0 else (1, 2)
    return f"{_who(names, debtor)} owes {_who(names, creditor)} {euros(abs(owed))}"


@dataclasses.dataclass
class BudgetRow:
    id: int                 # 0 for the "other" row
    name: str
    spent: str
    limit: str              # "of €400", "no limit" for a 0 limit, "" for other
    limit_raw: str          # the limit in euros for the edit box
    left: str               # "€90 left", "€32 over"
    over: bool


@dataclasses.dataclass
class SpendRow:
    id: int
    day: str
    category: str
    note: str
    amount: str
    who: str


@dataclasses.dataclass
class CatOption:
    id: str
    name: str


def _short(cents: int) -> str:
    return euros(cents).removesuffix(".00")


class BudgetState(rx.State):
    offset: int = 0                       # months back from this one
    _owed: int = 0                        # the balance the section last showed
    month_label: str = ""
    rows: list[BudgetRow] = []
    bills_text: str = ""
    total_text: str = ""
    paid_text: str = ""
    spends: list[SpendRow] = []
    categories: list[CatOption] = []
    balance_text: str = ""
    can_settle: bool = False
    notice: str = ""
    edit_mode: bool = False
    new_amount: str = ""
    new_category: str = ""
    new_note: str = ""
    new_cat_name: str = ""
    new_cat_limit: str = ""
    confirm_id: int = 0                   # the category whose Delete was pressed once

    def _shown(self, category_id: int) -> str | None:
        return {c.id: c.name for c in self.categories}.get(str(category_id))

    @rx.event
    def load(self):
        first, last = month_bounds(shift_month(dt.date.today().replace(day=1), self.offset))
        names = H.names()
        with Session(ENGINE) as s:
            cats = s.exec(select(BudgetCategory).order_by(BudgetCategory.name)).all()
            spent = spent_by_category(s, first, last)
            bills = bills_per_month(s)
            month = _month_rows(s, first, last)
            owed = balance(s)
        known = {c.id for c in cats}
        rows = []
        for c in cats:
            n, cap = spent.get(c.id, 0), c.monthly_cents
            if not cap:                     # 0, or a limit box left empty: no limit
                rows.append(BudgetRow(id=c.id, name=c.name, spent=_short(n), limit="no limit",
                                      limit_raw="", left="", over=False))
                continue
            rows.append(BudgetRow(id=c.id, name=c.name, spent=_short(n),
                                  limit=f"of {_short(cap)}",
                                  limit_raw=f"{cap / 100:.2f}".removesuffix(".00"),
                                  left=(f"{_short(n - cap)} over" if n > cap
                                        else f"{_short(cap - n)} left"),
                                  over=n > cap))
        other = sum(v for k, v in spent.items() if k not in known)
        if other:
            rows.append(BudgetRow(id=0, name="Other", spent=_short(other), limit="",
                                  limit_raw="", left="", over=False))
        self.rows = rows
        self.month_label = first.strftime("%B %Y")
        self.bills_text = _short(bills)
        plan = sum(c.monthly_cents for c in cats) + bills
        self.total_text = f"{_short(sum(spent.values()) + bills)} of {_short(plan)}"
        by = {1: 0, 2: 0}
        for sp in month:
            if sp.settle:
                continue
            by[sp.user_id] = by.get(sp.user_id, 0) + sp.cents
        self.paid_text = (f"{_who(names, 1)} paid {_short(by[1])} · "
                          f"{_who(names, 2)} paid {_short(by[2])}")
        cat_name = {c.id: c.name for c in cats}
        self.spends = [SpendRow(id=sp.id, day=sp.day.strftime("%-d %b"),
                                category="settled up" if sp.settle
                                else cat_name.get(sp.category_id, "other"),
                                note=(f"{_who(names, sp.user_id)} paid "
                                      f"{_who(names, 3 - sp.user_id)} back") if sp.settle
                                else sp.note,
                                amount=euros(sp.cents), who=_who(names, sp.user_id))
                       for sp in month]
        self.categories = [CatOption(id=str(c.id), name=c.name) for c in cats]
        self.balance_text = balance_line(owed, names)
        self.can_settle = owed != 0
        self._owed = owed

    @rx.event
    def open(self):
        """/admin's on_load: always start on this month."""
        self.offset = 0
        self.load()

    @rx.event
    def step(self, by: int):
        self.offset = min(self.offset + by, 0)
        self.load()

    @rx.event
    def set_new_amount(self, v: str):
        self.new_amount = v

    @rx.event
    def set_new_category(self, v: str):
        self.new_category = v

    @rx.event
    def set_new_note(self, v: str):
        self.new_note = v

    @rx.event
    def set_new_cat_name(self, v: str):
        self.new_cat_name = v

    @rx.event
    def set_new_cat_limit(self, v: str):
        self.new_cat_limit = v

    @rx.event
    def toggle_edit(self):
        self.edit_mode = not self.edit_mode
        self.confirm_id = 0

    @rx.event
    async def add_spend(self):
        profile = await self.get_state(ProfileState)
        if profile.me not in H.SLOTS:
            self.notice = "pick who you are at the top first"
            return
        if self.offset:
            self.notice = "go back to this month to add a spend"
            return
        try:
            cents = parse_amount(self.new_amount)
        except ValueError as e:
            self.notice = f"'{self.new_amount.strip()}': {e}"
            return
        cid = int(self.new_category) if self.new_category in {c.id for c in self.categories} \
            else None
        with Session(ENGINE) as s:
            # deleted in another tab, maybe with its id reused by a new category
            gone = cid is not None and live_category(s, cid, self._shown(cid)) is None
            add_spend(s, cents, None if gone else cid, int(profile.me), self.new_note,
                      dt.date.today())
        self.new_amount = self.new_note = ""
        self.offset = 0
        self.load()
        self.notice = (f"added {euros(cents)} under other: that category was deleted" if gone
                       else f"added {euros(cents)}")

    @rx.event
    def remove_spend(self, spend_id: int):
        with Session(ENGINE) as s:
            sp = s.get(Spend, spend_id)
            if sp is not None:              # a settlement too: the balance is recomputed
                s.delete(sp)
                s.commit()
        self.load()
        self.notice = "removed" if sp is not None else "already removed"

    @rx.event
    def settle_up(self):
        """Settles the balance on screen; if it moved since (the other phone
        logged a spend), shows the new one instead of paying it unseen."""
        if self.offset:
            self.notice = "go back to this month to settle up"
            return
        with Session(ENGINE) as s:
            changed = balance(s) != self._owed
            paid = 0 if changed else settle(s, dt.date.today())
        line = self.balance_text
        self.load()
        self.notice = (f"the balance changed: {self.balance_text}. Check it and press again"
                       if changed else f"settled: {line}" if paid else "already square")

    @rx.event
    def add_category(self):
        name = self.new_cat_name.strip()
        cents = parse_cents(self.new_cat_limit or "0")
        if not name:
            self.notice = "a category needs a name"
            return
        if cents is None or cents < 0:
            self.notice = (f"'{self.new_cat_limit.strip()}': a limit is euros a month, "
                           "or empty for no limit")
            return
        with Session(ENGINE) as s:
            if any(c.name.casefold() == name.casefold()
                   for c in s.exec(select(BudgetCategory)).all()):
                self.notice = f"there is already a category called {name}"
                return
            s.add(BudgetCategory(name=name, monthly_cents=cents))
            s.commit()
        self.new_cat_name = self.new_cat_limit = ""
        self.load()
        self.notice = f"added {name}"

    @rx.event
    def set_limit(self, category_id: int, value: str):
        cents = parse_cents(value or "0")
        if cents is None or cents < 0:
            self.notice = f"'{value.strip()}': a limit is euros a month, or empty for no limit"
            return
        with Session(ENGINE) as s:
            c = live_category(s, category_id, self._shown(category_id))
            if c is None:
                self.load()
                self.notice = "that category was deleted"
                return
            c.monthly_cents = cents
            s.add(c)
            s.commit()
        self.load()
        self.notice = ""      # the toast re-shows only on new text

    @rx.event
    def delete_category(self, category_id: int):
        """Two presses: the first turns the button into Confirm."""
        name = self._shown(category_id)
        if self.confirm_id != category_id:
            self.confirm_id = category_id
            self.notice = f"press Confirm to delete {name}; its spends will count as other"
            return
        self.confirm_id = 0
        with Session(ENGINE) as s:
            gone = live_category(s, category_id, name) is None
            if not gone:
                delete_category(s, category_id)
        self.load()
        self.notice = "that category was deleted" if gone else \
            f"deleted {name}; its spends now count as other"


# ---- section --------------------------------------------------------------
def _row(r: rx.Var) -> rx.Component:
    return rx.table.row(
        rx.table.row_header_cell(rx.text(r.name, size="2")),
        rx.table.cell(rx.text(r.spent, size="2", class_name="tnum")),
        rx.table.cell(
            rx.cond(BudgetState.edit_mode & (r.id != 0),
                    rx.input(default_value=r.limit_raw, size="1", width="6rem",
                             key=f"cat-{r.id}-limit", aria_label="Monthly limit in euros",
                             on_blur=BudgetState.set_limit(r.id)),
                    rx.text(r.limit, size="1", class_name="tnum",
                            style={"color": "var(--dim)"}))),
        rx.table.cell(
            rx.text(r.left, size="1", class_name="tnum",
                    style={"color": rx.cond(r.over, "var(--vermilion)", "var(--steel)"),
                           "fontWeight": rx.cond(r.over, "700", "400"),
                           "whiteSpace": "nowrap"})),
        rx.table.cell(
            rx.cond(BudgetState.edit_mode & (r.id != 0),
                    rx.button(rx.cond(BudgetState.confirm_id == r.id, "Confirm", "Delete"),
                              size="1", color_scheme="red",
                              variant=rx.cond(BudgetState.confirm_id == r.id, "solid", "ghost"),
                              on_click=BudgetState.delete_category(r.id)),
                    rx.fragment())),
    )


def _fixed(name: str, value, note: str) -> rx.Component:
    return rx.table.row(
        rx.table.row_header_cell(rx.text(name, size="2", weight="bold")),
        rx.table.cell(rx.text(value, size="2", class_name="tnum", weight="bold")),
        rx.table.cell(rx.text(note, size="1", style={"color": "var(--dim)"})),
        rx.table.cell(), rx.table.cell(),
    )


def _spend(r: rx.Var) -> rx.Component:
    return rx.table.row(
        rx.table.cell(rx.text(r.day, size="1", class_name="tnum",
                              style={"whiteSpace": "nowrap"})),
        rx.table.row_header_cell(rx.text(r.category, size="2")),
        rx.table.cell(rx.text(r.note, size="2")),
        rx.table.cell(rx.text(r.amount, size="2", class_name="tnum")),
        rx.table.cell(rx.text(r.who, size="1", style={"color": "var(--dim)"})),
        rx.table.cell(rx.button("Remove", size="1", variant="ghost", color_scheme="red",
                                on_click=BudgetState.remove_spend(r.id))),
    )


def section() -> rx.Component:
    return rx.vstack(
        rx.hstack(
            rx.heading("Budget", size="5", as_="h2", class_name="block-head"),
            rx.button("‹", size="1", variant="ghost", on_click=BudgetState.step(-1),
                      aria_label="Previous month"),
            rx.text(BudgetState.month_label, size="2", class_name="tnum"),
            rx.button("›", size="1", variant="ghost", on_click=BudgetState.step(1),
                      aria_label="Next month", disabled=BudgetState.offset == 0),
            rx.spacer(),
            rx.text(BudgetState.paid_text, size="1", class_name="tnum",
                    style={"color": "var(--dim)"}),
            width="100%", align="center", spacing="2", wrap="wrap",
        ),
        notice_toast(BudgetState.notice),
        rx.box(
            rx.table.root(
                rx.table.header(rx.table.row(
                    *header_cells("Category", "Spent", "Limit", "Left", "~Actions"))),
                rx.table.body(
                    rx.foreach(BudgetState.rows, _row),
                    _fixed("Bills", BudgetState.bills_text, "monthly average, fixed"),
                    _fixed("Total", BudgetState.total_text, ""),
                ),
                variant="surface", size="1",
            ),
            width="100%", overflow_x="auto",
        ),
        rx.hstack(
            rx.text(BudgetState.balance_text, size="2", weight="bold", class_name="tnum"),
            rx.cond(BudgetState.can_settle & (BudgetState.offset == 0),
                    rx.button("Settle up", size="1", variant="surface",
                              on_click=BudgetState.settle_up),
                    rx.fragment()),
            align="center", spacing="3",
        ),
        rx.cond(BudgetState.offset == 0, rx.hstack(
            rx.input(placeholder="€ amount", value=BudgetState.new_amount,
                     aria_label="Amount spent", on_change=BudgetState.set_new_amount,
                     width="7rem"),
            rx.select.root(
                rx.select.trigger(placeholder="category", aria_label="Category"),
                rx.select.content(rx.foreach(
                    BudgetState.categories,
                    lambda c: rx.select.item(c.name, value=c.id))),
                value=BudgetState.new_category, on_change=BudgetState.set_new_category,
            ),
            rx.input(placeholder="note", value=BudgetState.new_note, aria_label="Note",
                     on_change=BudgetState.set_new_note, width="10rem"),
            rx.button("Add", on_click=BudgetState.add_spend, size="2"),
            rx.spacer(),
            rx.button(rx.cond(BudgetState.edit_mode, "Done editing", "Edit categories"),
                      on_click=BudgetState.toggle_edit, size="1",
                      variant=rx.cond(BudgetState.edit_mode, "solid", "surface")),
            width="100%", align="center", spacing="2", wrap="wrap",
        ), rx.fragment()),
        rx.cond(BudgetState.edit_mode & (BudgetState.offset == 0),
                rx.hstack(
                    rx.input(placeholder="New category", value=BudgetState.new_cat_name,
                             aria_label="New category",
                             on_change=BudgetState.set_new_cat_name, width="10rem"),
                    rx.input(placeholder="€ a month, optional", value=BudgetState.new_cat_limit,
                             aria_label="Monthly limit in euros",
                             on_change=BudgetState.set_new_cat_limit, width="7rem"),
                    rx.button("Add category", on_click=BudgetState.add_category, size="2"),
                    spacing="2", align="center", wrap="wrap"),
                rx.fragment()),
        rx.cond(
            BudgetState.spends,
            rx.box(
                rx.table.root(
                    rx.table.header(rx.table.row(
                        *header_cells("Day", "Category", "Note", "Amount", "Paid by",
                                      "~Actions"))),
                    rx.table.body(rx.foreach(BudgetState.spends, _spend)),
                    variant="surface", size="1",
                ),
                width="100%", overflow_x="auto",
            ),
            rx.text("Nothing spent this month yet.", size="2",
                    style={"color": "var(--dim)"}),
        ),
        width="100%", spacing="3", align="start",
    )
