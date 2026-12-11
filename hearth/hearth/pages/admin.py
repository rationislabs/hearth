"""Admin: the budget, the bills, cars, links and ideas.

Bills are the basics on purpose: what, how much, how often, which day, and
whether this cycle's is paid. No reminders and no history; `paid_month` is one
string, so "paid" resets itself when the next due month comes round without a
job to clear it.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import re

import reflex as rx
from sqlmodel import Session, select

from ..core import inline as IN
from ..core.models import Bill
from ..core.state import ENGINE
from ..core.ui import data_table, empty_state, notice_toast, page_shell, toolbar

FREQUENCIES = {1: "monthly", 2: "every 2 months", 3: "quarterly",
               6: "every 6 months", 12: "yearly"}
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct",
          "Nov", "Dec"]


def cycle_month(today: dt.date, every: int, due_month: int | None) -> dt.date | None:
    """The first of the latest month on or before this one that the bill falls
    due in. Monthly bills fall due every month; any other needs `due_month` to
    fix its cycle, and has none until it is set."""
    if every <= 1:
        return today.replace(day=1)
    if not due_month:
        return None
    now = today.year * 12 + today.month - 1
    m = now - (now - (due_month - 1)) % every
    return dt.date(m // 12, m % 12 + 1, 1)


def cycle_months(every: int, due_month: int | None) -> str:
    """Every month in the cycle, "Jan · Mar · May · …", so "next due: Nov"
    after picking Jan reads as the cycle it is. "" when there is one month or
    twelve, since the picker already says it."""
    if not due_month or not 1 < every < 12:
        return ""
    return " · ".join(MONTHS[(due_month - 1 + k) % 12] for k in range(0, 12, every))


def next_due(today: dt.date, every: int, due_month: int | None,
             due_day: int | None) -> dt.date | None:
    """The next date the bill falls due, today included."""
    start = cycle_month(today, every, due_month)
    if start is None:
        return None
    for k in (0, 1):
        m = start.year * 12 + start.month - 1 + k * max(every, 1)
        y, mo = m // 12, m % 12 + 1
        last = (dt.date(y + mo // 12, mo % 12 + 1, 1) - dt.timedelta(days=1)).day
        d = dt.date(y, mo, min(due_day or 1, last))
        if d >= today:
            return d
    return d


AMOUNT = re.compile(r"-?[0-9]{1,7}(?:[.,][0-9]{1,2})?")


def parse_cents(text: str) -> int | None:
    """"12,50", "12.5" or "12" as cents; None for anything else, including
    inf, nan, 1e5, 1_000 and amounts of ten million euros or more, which
    float() would take and round() or SQLite would then choke on."""
    t = text.strip().replace("€", "").strip()
    if not AMOUNT.fullmatch(t):
        return None
    return round(float(t.replace(",", ".")) * 100)


def euros(cents: int) -> str:
    return f"€{cents / 100:,.2f}"


def _budget_reload():
    """The budget's bills line is the same monthly average as the summary here."""
    from .budget import BudgetState      # budget imports euros/parse_cents from here
    return BudgetState.load


@dataclasses.dataclass
class BillRow:
    id: int
    name: str
    amount: str
    every: str                  # a FREQUENCIES label
    due_month: str              # a MONTHS name, or ""
    months: str                 # the whole cycle, see cycle_months
    due: str                    # "day 3", "15 Mar", or what is missing
    paid: bool
    notes: str


class AdminState(rx.State):
    _bills: list[dict] = []
    notice: str = ""
    new_bill: str = ""
    new_amount: str = ""
    new_due: str = ""

    @rx.event
    def load(self):
        today = dt.date.today()
        with Session(ENGINE) as s:
            self._bills = []
            for b in s.exec(select(Bill)).all():
                cycle = cycle_month(today, b.every_months, b.due_month)
                nxt = next_due(today, b.every_months, b.due_month, b.due_day)
                self._bills.append({
                    "id": b.id, "name": b.name, "cents": b.cents, "due_day": b.due_day,
                    "every": b.every_months, "due_month": b.due_month, "notes": b.notes,
                    "paid": bool(cycle) and b.paid_month == cycle.strftime("%Y-%m"),
                    "due_now": cycle is not None and cycle.month == today.month
                               and cycle.year == today.year,
                    "due": (f"day {b.due_day}" if b.every_months <= 1 and b.due_day
                            else "set the month" if nxt is None
                            else nxt.strftime(("%-d %b" if b.due_day else "%b")
                                              + ("" if nxt.year == today.year else " %Y"))),
                })
        self._bills.sort(key=lambda b: (b["due_day"] or 32, b["name"].lower()))

    @rx.var
    def bills(self) -> list[BillRow]:
        return [BillRow(id=b["id"], name=b["name"], amount=euros(b["cents"]),
                        every=FREQUENCIES.get(b["every"], f"every {b['every']} months"),
                        due_month=MONTHS[b["due_month"] - 1] if b["due_month"] else "",
                        months=cycle_months(b["every"], b["due_month"]),
                        due=b["due"], paid=b["paid"], notes=b["notes"])
                for b in self._bills]

    @rx.var
    def summary(self) -> str:
        """A yearly bill counts a twelfth of itself towards the monthly figure;
        "still to pay" is only what falls due this month."""
        per_month = sum(b["cents"] / max(b["every"], 1) for b in self._bills)
        due = sum(b["cents"] for b in self._bills if b["due_now"] and not b["paid"])
        return (f"{len(self._bills)} bills, {euros(round(per_month))} a month on average, "
                f"{euros(due)} due this month and unpaid")

    @rx.event
    def set_cycle(self, bid: int, field: str, value: str):
        """Frequency or due month, from the row's selects."""
        if field == "every":
            new = next((k for k, v in FREQUENCIES.items() if v == value), None)
            if new is None:
                return
        elif field == "due_month":
            new = MONTHS.index(value) + 1 if value in MONTHS else None
        else:
            return
        with Session(ENGINE) as s:
            b = s.get(Bill, bid)
            if b:
                setattr(b, "every_months" if field == "every" else "due_month", new)
                s.add(b)
                s.commit()
        self.load()
        return _budget_reload()

    @rx.event
    def set_new_bill(self, v: str):
        self.new_bill = v

    @rx.event
    def set_new_amount(self, v: str):
        self.new_amount = v

    @rx.event
    def set_new_due(self, v: str):
        self.new_due = v

    @rx.event
    def add_bill(self):
        name, cents = self.new_bill.strip(), parse_cents(self.new_amount or "0")
        due = self.new_due.strip()
        if not name:
            self.notice = "a bill needs a name"
            return
        if cents is None:
            self.notice = f"{self.new_amount!r} is not an amount"
            return
        if due and not (due.isdecimal() and 1 <= int(due) <= 31):
            self.notice = "the due day is a day of the month, 1-31"
            return
        with Session(ENGINE) as s:
            s.add(Bill(name=name, cents=cents, due_day=int(due) if due else None))
            s.commit()
        self.new_bill = self.new_amount = self.new_due = ""
        self.load()
        self.notice = f"added {name}"
        return _budget_reload()

    @rx.event
    def toggle_paid(self, bid: int):
        """Marks the bill's current due month paid, so a yearly bill paid in
        March stays paid until next March."""
        with Session(ENGINE) as s:
            b = s.get(Bill, bid)
            cycle = b and cycle_month(dt.date.today(), b.every_months, b.due_month)
            if not cycle:
                self.notice = "set the month it falls due first"
                return
            month = cycle.strftime("%Y-%m")
            b.paid_month = "" if b.paid_month == month else month
            s.add(b)
            s.commit()
        self.load()

    @rx.event
    def set_bill_notes(self, bid: int, value: str):
        """On blur; core/inline.py does the checking."""
        self.notice = IN.save(Bill, bid, "notes", value) or self.notice

    @rx.event
    def remove_bill(self, bid: int):
        with Session(ENGINE) as s:
            b = s.get(Bill, bid)
            if b:
                s.delete(b)
                s.commit()
        self.load()
        self.notice = "removed"
        return _budget_reload()


def _bill_row(r: rx.Var) -> rx.Component:
    return rx.table.row(
        rx.table.row_header_cell(rx.text(r.name, size="2")),
        rx.table.cell(rx.text(r.amount, size="2", class_name="tnum")),
        rx.table.cell(rx.select(list(FREQUENCIES.values()), value=r.every, size="1",
                                custom_attrs={"aria-label": "How often"},
                                on_change=AdminState.set_cycle(r.id, "every"))),
        rx.table.cell(rx.cond(r.every != "monthly",
                              rx.vstack(
                                  rx.select(MONTHS, value=r.due_month, size="1",
                                            placeholder="month",
                                            custom_attrs={"aria-label": "A month it falls due"},
                                            on_change=AdminState.set_cycle(r.id, "due_month")),
                                  rx.text(r.months, size="1", style={"color": "var(--dim)"}),
                                  spacing="1", align="start"),
                              rx.fragment())),
        rx.table.cell(rx.text(r.due, size="2", class_name="tnum")),
        rx.table.cell(rx.button(rx.cond(r.paid, "paid", "not yet"), size="1",
                                variant=rx.cond(r.paid, "solid", "surface"),
                                color_scheme=rx.cond(r.paid, "green", "gray"),
                                on_click=AdminState.toggle_paid(r.id))),
        IN.notes_cell(r.notes, AdminState.set_bill_notes(r.id), key=f"bill-{r.id}-notes"),
        rx.table.cell(rx.button("Remove", size="1", variant="ghost", color_scheme="red",
                                on_click=AdminState.remove_bill(r.id))),
    )


def page() -> rx.Component:
    # budget and cars import euros/parse_cents from here
    from . import budget as BU
    from . import cars as CR
    from . import ideas as ID
    from . import links as LK
    return page_shell(
        "Admin", "/admin",
        rx.box(BU.section(), id="budget", width="100%"),
        notice_toast(AdminState.notice),
        rx.heading("Bills", size="5", as_="h2", class_name="block-head"),
        toolbar(
            rx.input(placeholder="Bill", value=AdminState.new_bill,
                     on_change=AdminState.set_new_bill, width="12rem"),
            rx.input(placeholder="€ each time", value=AdminState.new_amount,
                     on_change=AdminState.set_new_amount, width="8rem"),
            rx.input(placeholder="due day", value=AdminState.new_due,
                     on_change=AdminState.set_new_due, width="6rem"),
            rx.button("Add", on_click=AdminState.add_bill, size="2"),
        ),
        data_table(["Bill", "Amount", "How often", "Month", "Next due", "Paid", "Notes", ""],
                   AdminState.bills, _bill_row,
                   empty=empty_state("No bills yet. Add one above.")),
        *[rx.box(section(), id=anchor, width="100%", class_name="household-section")
          for anchor, section in (("cars", CR.section), ("links", LK.section),
                                  ("ideas", ID.section))],
        aside=rx.text(AdminState.summary, size="1", class_name="tnum",
                      style={"color": "var(--dim)"}),
    )
