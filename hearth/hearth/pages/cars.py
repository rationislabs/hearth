"""Cars on /admin: the ones you own and the ones you want.

Owned cars carry the dates that cost money when missed (service, the yearly
inspection, insurance), and a date within 30 days shows in mustard. A car you
want carries a price and a link. Both are one table; `kind` decides which
columns the page shows.
"""
from __future__ import annotations

import dataclasses
import datetime as dt

import reflex as rx
from sqlmodel import Session, select

from ..core import inline as IN
from ..core.models import Car
from ..core.state import ENGINE
from ..core.ui import data_table, empty_state, notice_toast, toolbar
from .admin import euros, parse_cents
from .links import clean_url

KINDS = ["own", "want"]
DATES = ("service_due", "inspection_due", "insurance_due")
SOON = 30                       # days
DIM = {"color": "var(--dim)"}


@dataclasses.dataclass
class CarRow:
    id: int
    name: str
    plate: str
    km: str
    service_due: str
    inspection_due: str
    insurance_due: str
    soon: str                   # the date fields due within SOON days, space-joined
    price: str
    url: str
    notes: str


def soon(c: dict, today: dt.date) -> str:
    return " ".join(f for f in DATES if c[f] and
                    (dt.date.fromisoformat(c[f]) - today).days <= SOON)


class CarState(rx.State):
    _cars: list[dict] = []
    new_name: str = ""
    new_kind: str = "own"
    notice: str = ""

    @rx.event
    def load(self):
        with Session(ENGINE) as s:
            self._cars = [{"id": c.id, "name": c.name, "kind": c.kind,
                           "plate": c.plate, "km": "" if c.km is None else str(c.km),
                           **{f: (getattr(c, f).isoformat() if getattr(c, f) else "")
                              for f in DATES},
                           "price": "" if c.cents is None else euros(c.cents),
                           "url": c.url, "notes": c.notes}
                          for c in s.exec(select(Car)).all()]
        self._cars.sort(key=lambda c: c["name"].lower())

    def _rows(self, kind: str) -> list[CarRow]:
        today = dt.date.today()
        return [CarRow(**{k: v for k, v in c.items() if k != "kind"},
                       soon=soon(c, today))
                for c in self._cars if c["kind"] == kind]

    @rx.var
    def owned(self) -> list[CarRow]:
        return self._rows("own")

    @rx.var
    def wanted(self) -> list[CarRow]:
        return self._rows("want")

    @rx.event
    def set_new_name(self, v: str):
        self.new_name = v

    @rx.event
    def set_new_kind(self, v: str):
        self.new_kind = v if v in KINDS else "own"

    @rx.event
    def add(self):
        name = self.new_name.strip()[:100]
        if not name:
            self.notice = "a car needs a name"
            return
        with Session(ENGINE) as s:
            s.add(Car(name=name, kind=self.new_kind))
            s.commit()
        self.new_name = ""
        self.load()
        self.notice = f"added {name}"

    @rx.event
    def set_field(self, cid: int, field: str, value: str):
        """One cell, on blur. Bad input leaves the row as it was."""
        v = value.strip()
        try:
            if field == "km":
                new = int(v.replace(".", "").replace(",", "")) if v else None
                if new is not None and not 0 <= new < 10_000_000:
                    raise ValueError
            elif field in DATES:
                new = dt.date.fromisoformat(v) if v else None
            elif field == "price":
                field, new = "cents", (parse_cents(v) if v else None)
                if v and new is None:
                    raise ValueError
            elif field == "url":
                new = clean_url(v) if v else ""
                if new is None:
                    raise ValueError
            elif field in ("name", "plate"):
                new = v[:100]
                if field == "name" and not v:
                    raise ValueError
            else:
                return
        except ValueError:
            self.notice = f"“{v}” is not a valid {field.replace('_', ' ')}"
            return
        with Session(ENGINE) as s:
            c = s.get(Car, cid)
            if c is None:
                self.notice = "that car was removed in another tab"
            elif getattr(c, field) != new:
                setattr(c, field, new)
                s.add(c)
                s.commit()
        self.load()

    @rx.event
    def set_notes(self, cid: int, value: str):
        self.notice = IN.save(Car, cid, "notes", value) or self.notice

    @rx.event
    def remove(self, cid: int):
        with Session(ENGINE) as s:
            c = s.get(Car, cid)
            if c:
                s.delete(c)
                s.commit()
        self.load()
        self.notice = "removed"


def _cell(r: rx.Var, field: str, value: rx.Var, width: str = "7rem",
          type_: str = "text") -> rx.Component:
    return rx.table.cell(rx.input(
        default_value=value, key=f"car-{r.id}-{field}-" + value, type=type_, size="1",
        width=width, custom_attrs={"aria-label": field.replace("_", " ")},
        class_name=rx.cond(r.soon.contains(field), "inline-edit due-soon", "inline-edit"),
        on_blur=CarState.set_field(r.id, field)))


def _remove(r: rx.Var) -> rx.Component:
    return rx.table.cell(rx.button("Remove", size="1", variant="ghost",
                                   color_scheme="red", on_click=CarState.remove(r.id)))


def _own_row(r: rx.Var) -> rx.Component:
    return rx.table.row(
        rx.table.row_header_cell(rx.text(r.name, size="2")),
        _cell(r, "plate", r.plate),
        _cell(r, "km", r.km, "6rem"),
        _cell(r, "service_due", r.service_due, "9rem", "date"),
        _cell(r, "inspection_due", r.inspection_due, "9rem", "date"),
        _cell(r, "insurance_due", r.insurance_due, "9rem", "date"),
        IN.notes_cell(r.notes, CarState.set_notes(r.id), key=f"car-{r.id}-notes"),
        _remove(r),
    )


def _want_row(r: rx.Var) -> rx.Component:
    return rx.table.row(
        rx.table.row_header_cell(rx.cond(
            r.url != "", rx.link(r.name, href=r.url, is_external=True, size="2"),
            rx.text(r.name, size="2"))),
        _cell(r, "price", r.price),
        _cell(r, "url", r.url, "14rem"),
        IN.notes_cell(r.notes, CarState.set_notes(r.id), key=f"car-{r.id}-notes"),
        _remove(r),
    )


def section() -> rx.Component:
    return rx.vstack(
        rx.heading("Cars", size="5", as_="h2", class_name="block-head"),
        toolbar(
            rx.input(placeholder="Car", value=CarState.new_name,
                     on_change=CarState.set_new_name, width="14rem"),
            rx.select(KINDS, value=CarState.new_kind, on_change=CarState.set_new_kind,
                      custom_attrs={"aria-label": "Own or want"}),
            rx.button("Add", on_click=CarState.add, size="2"),
        ),
        notice_toast(CarState.notice),
        rx.text("Ours", weight="bold", size="2"),
        data_table(["Car", "Plate", "km", "Service", "Inspection", "Insurance", "Notes", ""],
                   CarState.owned, _own_row,
                   empty=empty_state("No cars yet. Add one above as “own”.")),
        rx.text("A date within 30 days shows in mustard.", size="1", style=DIM),
        rx.text("Wanted", weight="bold", size="2"),
        data_table(["Car", "Price", "Link", "Notes", ""],
                   CarState.wanted, _want_row,
                   empty=empty_state("Nothing on the list. Add one above as “want”.")),
        spacing="4", width="100%", align="start",
    )
