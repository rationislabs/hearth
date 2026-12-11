"""Ideas on /admin: the shared inbox for anything not yet a plan.

A note goes in as "new". Status is the only workflow: planned, done, or
dropped. Dropping is a status, so "we decided against that" stays findable;
Delete is for a duplicate or a slip. Each idea can name a project, and the
project chips filter by it.
"""
from __future__ import annotations

import dataclasses

import reflex as rx
from sqlmodel import Session, select

from ..core import inline as IN
from ..core.models import Idea
from ..core.state import ENGINE
from ..core.ui import (chip, choice_row, data_table, empty_state, filter_row,
                       notice_toast, toolbar)

STATUSES = ["new", "planned", "done", "dropped"]
DIM = {"color": "var(--dim)"}


@dataclasses.dataclass
class IdeaRow:
    id: int
    text: str
    added: str
    status: str
    notes: str
    project: str


class IdeaState(rx.State):
    _ideas: list[dict] = []
    status_filter: str = ""        # "" = new and planned
    project_filter: str = ""       # "" = every project
    new_text: str = ""
    new_project: str = ""
    notice: str = ""

    @rx.event
    def load(self):
        with Session(ENGINE) as s:
            self._ideas = [{"id": i.id, "text": i.text, "status": i.status,
                            "added": i.added_on.isoformat(), "notes": i.notes,
                            "project": i.project}
                           for i in s.exec(select(Idea)).all()]
        # newest first within each status
        self._ideas.sort(key=lambda i: i["added"], reverse=True)
        self._ideas.sort(key=lambda i: STATUSES.index(i["status"])
                         if i["status"] in STATUSES else len(STATUSES))

    @rx.var
    def rows(self) -> list[IdeaRow]:
        want = {self.status_filter} if self.status_filter else {"new", "planned"}
        return [IdeaRow(**i) for i in self._ideas if i["status"] in want
                and (not self.project_filter or i["project"] == self.project_filter)]

    @rx.var
    def projects(self) -> list[dict[str, str]]:
        """One chip per project named on any idea, with how many are open."""
        names = sorted({i["project"] for i in self._ideas if i["project"]}, key=str.lower)
        return [{"name": n, "on": "1" if n == self.project_filter else "",
                 "label": f"{n} {sum(1 for i in self._ideas if i['project'] == n and i['status'] in ('new', 'planned'))}"}
                for n in names]

    @rx.var
    def summary(self) -> str:
        n = {s: sum(1 for i in self._ideas if i["status"] == s) for s in STATUSES}
        return f"{n['new']} new, {n['planned']} planned, {n['done']} done"

    @rx.event
    def set_new_text(self, v: str):
        self.new_text = v

    @rx.event
    def set_new_project(self, v: str):
        self.new_project = v

    @rx.event
    def set_project_filter(self, v: str):
        self.project_filter = "" if v == self.project_filter else v

    @rx.event
    def set_status_filter(self, v: str):
        self.status_filter = "" if v == self.status_filter else v

    @rx.event
    def add(self):
        text = self.new_text.strip()[:500]
        if not text:
            return
        with Session(ENGINE) as s:
            s.add(Idea(text=text, project=self.new_project.strip()[:60]))
            s.commit()
        self.new_text = ""             # the project stays: notes come in runs
        self.load()
        self.notice = "noted"

    def _set(self, iid: int, field: str, value: str):
        with Session(ENGINE) as s:
            i = s.get(Idea, iid)
            if i is None:
                self.notice = "that idea was deleted in another tab"
            elif getattr(i, field) != value:
                setattr(i, field, value)
                s.add(i)
                s.commit()
        self.load()

    @rx.event
    def set_project(self, iid: int, value: str):
        self._set(iid, "project", value.strip()[:60])

    @rx.event
    def set_status(self, iid: int, status: str):
        if status in STATUSES:
            self._set(iid, "status", status)

    @rx.event
    def set_notes(self, iid: int, value: str):
        self.notice = IN.save(Idea, iid, "notes", value) or self.notice

    @rx.event
    def remove(self, iid: int):
        with Session(ENGINE) as s:
            i = s.get(Idea, iid)
            if i:
                s.delete(i)
                s.commit()
        self.load()
        self.notice = "deleted"


def _row(r: rx.Var) -> rx.Component:
    return rx.table.row(
        rx.table.row_header_cell(rx.text(r.text, size="2")),
        rx.table.cell(rx.select(STATUSES, value=r.status, size="1",
                                custom_attrs={"aria-label": "Status"},
                                on_change=IdeaState.set_status(r.id))),
        rx.table.cell(rx.input(default_value=r.project, key=f"idea-{r.id}-project-" + r.project,
                               size="1", width="8rem", placeholder="project",
                               custom_attrs={"aria-label": "Project"},
                               class_name="inline-edit",
                               on_blur=IdeaState.set_project(r.id))),
        IN.notes_cell(r.notes, IdeaState.set_notes(r.id), key=f"idea-{r.id}-notes"),
        rx.table.cell(rx.text(r.added, size="1", class_name="tnum", style=DIM)),
        rx.table.cell(rx.button("Delete", size="1", variant="ghost", color_scheme="red",
                                on_click=IdeaState.remove(r.id))),
    )


def section() -> rx.Component:
    return rx.vstack(
        rx.hstack(
            rx.heading("Ideas", size="5", as_="h2", class_name="block-head"),
            rx.spacer(),
            rx.text(IdeaState.summary, size="1", class_name="tnum", style=DIM),
            width="100%", align="end",
        ),
        toolbar(
            rx.input(placeholder="An idea, a wish, a thing to try",
                     value=IdeaState.new_text, on_change=IdeaState.set_new_text,
                     width="100%", max_width="36rem"),
            rx.input(placeholder="project", value=IdeaState.new_project,
                     on_change=IdeaState.set_new_project, width="9rem"),
            rx.button("Add", on_click=IdeaState.add, size="2"),
        ),
        choice_row("show", IdeaState.status_filter, IdeaState.set_status_filter,
                   [(s, s) for s in STATUSES]),
        rx.cond(IdeaState.projects,
                filter_row("project", rx.hstack(rx.foreach(
                    IdeaState.projects,
                    lambda p: chip(p["label"], p["on"] != "",
                                   IdeaState.set_project_filter(p["name"]))),
                    spacing="2", wrap="wrap")),
                rx.fragment()),
        notice_toast(IdeaState.notice),
        data_table(["Idea", "Status", "Project", "Notes", "Added", ""],
                   IdeaState.rows, _row,
                   empty=empty_state("Nothing here. Add an idea above.")),
        rx.text("New and planned show until you pick a status above.",
                size="1", style=DIM),
        spacing="4", width="100%", align="start",
    )
