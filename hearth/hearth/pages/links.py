"""Links on /admin: the dashboards and tools opened often.

Anything with a URL you would otherwise dig out of a bookmarks bar, grouped
by a free-text group, sorted by group then name.
"""
from __future__ import annotations

import dataclasses
import re

import reflex as rx
from sqlmodel import Session, select

from ..core import inline as IN
from ..core.models import Link
from ..core.state import ENGINE
from ..core.ui import data_table, empty_state, notice_toast, toolbar


@dataclasses.dataclass
class LinkRow:
    id: int
    name: str
    url: str
    group: str
    notes: str


def clean_url(raw: str) -> str | None:
    """An http(s) URL, with https:// added to a bare host; None for anything
    else, so a javascript: or file: link never reaches an href."""
    v = raw.strip()
    if not v:
        return None
    # a scheme of its own (javascript:, file:, data:) is refused, not prefixed;
    # host:port is not a scheme, since a digit follows the colon
    if "://" not in v and re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:(?!\d)", v):
        return None
    if "://" not in v:
        v = "https://" + v
    return v if v.startswith(("http://", "https://")) and " " not in v else None


class LinkState(rx.State):
    _links: list[dict] = []
    new_name: str = ""
    new_url: str = ""
    new_group: str = ""
    notice: str = ""

    @rx.event
    def load(self):
        with Session(ENGINE) as s:
            self._links = [{"id": l.id, "name": l.name, "url": l.url, "group": l.group,
                            "notes": l.notes} for l in s.exec(select(Link)).all()]
        self._links.sort(key=lambda l: (l["group"].lower() or "~", l["name"].lower()))

    @rx.var
    def rows(self) -> list[LinkRow]:
        return [LinkRow(**l) for l in self._links]

    @rx.event
    def set_new_name(self, v: str):
        self.new_name = v

    @rx.event
    def set_new_url(self, v: str):
        self.new_url = v

    @rx.event
    def set_new_group(self, v: str):
        self.new_group = v

    @rx.event
    def add(self):
        url = clean_url(self.new_url)
        name = self.new_name.strip()
        if not url:
            self.notice = "that is not a web address"
            return
        with Session(ENGINE) as s:
            s.add(Link(name=(name or url)[:100], url=url[:500],
                       group=self.new_group.strip()[:40]))
            s.commit()
        self.new_name = self.new_url = ""      # the group stays: links come in runs
        self.load()
        self.notice = f"added {name or url}"

    @rx.event
    def set_notes(self, lid: int, value: str):
        self.notice = IN.save(Link, lid, "notes", value) or self.notice

    @rx.event
    def remove(self, lid: int):
        with Session(ENGINE) as s:
            l = s.get(Link, lid)
            if l:
                s.delete(l)
                s.commit()
        self.load()
        self.notice = "removed"


def _row(r: rx.Var) -> rx.Component:
    return rx.table.row(
        rx.table.cell(rx.text(r.group, size="1", style={"color": "var(--dim)"})),
        rx.table.row_header_cell(rx.link(r.name, href=r.url, is_external=True, size="2")),
        IN.notes_cell(r.notes, LinkState.set_notes(r.id), key=f"link-{r.id}-notes"),
        rx.table.cell(rx.button("Remove", size="1", variant="ghost", color_scheme="red",
                                on_click=LinkState.remove(r.id))),
    )


def section() -> rx.Component:
    return rx.vstack(
        rx.heading("Links", size="5", as_="h2", class_name="block-head"),
        toolbar(
            rx.input(placeholder="Name", value=LinkState.new_name,
                     on_change=LinkState.set_new_name, width="12rem"),
            rx.input(placeholder="https://", value=LinkState.new_url,
                     on_change=LinkState.set_new_url, width="16rem"),
            rx.input(placeholder="group: bank, utilities…", value=LinkState.new_group,
                     on_change=LinkState.set_new_group, width="12rem"),
            rx.button("Add", on_click=LinkState.add, size="2"),
        ),
        notice_toast(LinkState.notice),
        data_table(["Group", "Link", "Notes", ""], LinkState.rows, _row,
                   empty=empty_state("No links yet. Add the bank, the utilities' "
                                     "portals or anything else you open often.")),
        spacing="4", width="100%", align="start",
    )
