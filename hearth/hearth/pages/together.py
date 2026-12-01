"""Together: what you both want, and what is waiting on your vote.

The votes were spread over four tables on four pages, so the one question they
exist to answer ("what do we both want?") had no page. This reads the verdict
table once and answers it across everything.
"""
import reflex as rx
from sqlmodel import Session, select

from ..core import verdicts as V
from ..core.models import Game, Place, Recipe, Title, Verdict
from ..core.profile import ProfileState
from ..core.state import ENGINE
from ..core.ui import navbar, notice_toast

# kind -> (word on the card, hue). The hues are the ones Tonight already uses.
KINDS = {"place": ("go", "var(--mustard)"), "recipe": ("cook", "var(--vermilion)"),
         "game": ("play", "#6FBF73"), "title": ("watch", "#8A7DD8")}


def _named(s: Session) -> dict[tuple[str, int], tuple[str, str]]:
    """(kind, row id) -> (name, link) for every row a vote can point at."""
    out = {}
    for t in s.exec(select(Title)).all():
        out[("title", t.id)] = (t.name, "/library")
    for r in s.exec(select(Recipe)).all():
        out[("recipe", r.id)] = (r.name, f"/recipes/{r.slug}")
    for g in s.exec(select(Game)).all():
        if not g.dismissed:
            out[("game", g.id)] = (g.name, "/household#games")
    for p in s.exec(select(Place)).all():
        if not p.dismissed:
            out[("place", p.id)] = (p.name, "/dates")
    return out


class TogetherState(rx.State):
    matches: list[dict[str, str]] = []
    queue: list[dict[str, str]] = []
    waiting: int = 0
    other_name: str = ""
    notice: str = ""

    @rx.event
    async def load(self):
        profile = await self.get_state(ProfileState)
        me = profile.me
        other = next((p for p in V.PEOPLE if p != me), "")
        self.other_name = profile.names.get(other, "") or "The other one"
        with Session(ENGINE) as s:
            named = _named(s)
            votes: dict[tuple[str, int], dict[str, str]] = {}
            for v in s.exec(select(Verdict)).all():
                votes.setdefault((v.kind, v.row_id), {})[str(v.user_id)] = v.value

        def card(key) -> dict[str, str]:
            name, href = named[key]
            word, hue = KINDS.get(key[0], ("", "var(--rule)"))
            return {"kind": key[0], "id": str(key[1]), "name": name, "href": href,
                    "word": word, "hue": hue}

        live = [(k, v) for k, v in votes.items() if k in named]
        self.matches = sorted((card(k) for k, v in live if V.agreed(v)),
                              key=lambda c: (c["word"], c["name"].lower()))
        if me:
            self.queue = [card(k) for k, v in live
                          if v.get(other) == V.UP and me not in v]
            self.waiting = sum(1 for k, v in live
                               if v.get(me) == V.UP and other not in v)
        else:
            self.queue, self.waiting = [], 0

    @rx.event
    async def vote(self, kind: str, row_id: str, value: str):
        me = (await self.get_state(ProfileState)).me
        if me and await V.write_as(self, kind, int(row_id), me, value):
            self.notice = "a match" if value == V.UP else ""
        return TogetherState.load

    @rx.var
    def has_queue(self) -> bool:
        return bool(self.queue)

    @rx.var
    def next_up(self) -> dict[str, str]:
        return self.queue[0] if self.queue else {}

    @rx.var
    def queue_line(self) -> str:
        n = len(self.queue)
        return f"{self.other_name} wants {n} thing{'s' if n != 1 else ''} you haven't voted on"


def _match(c: rx.Var) -> rx.Component:
    return rx.link(
        rx.el.span(c["word"], class_name="kind-word", style={"color": c["hue"]}),
        rx.el.span(c["name"], class_name="match-name"),
        href=c["href"], underline="none", class_name="match-row",
        style={"--kind": c["hue"]},
    )


def _queue_card() -> rx.Component:
    c = TogetherState.next_up
    return rx.box(
        rx.text(TogetherState.queue_line, size="1", style={"color": "var(--dim)"}),
        rx.el.span(c["word"], class_name="kind-word", style={"color": c["hue"]}),
        rx.link(rx.el.h2(c["name"], class_name="queue-title"), href=c["href"],
                underline="none"),
        rx.hstack(
            rx.button("Me too", size="3",
                      on_click=TogetherState.vote(c["kind"], c["id"], V.UP),
                      class_name="btn-yes"),
            rx.button("Maybe", size="3", variant="surface",
                      on_click=TogetherState.vote(c["kind"], c["id"], V.MID)),
            rx.button("Not for me", size="3", variant="surface",
                      on_click=TogetherState.vote(c["kind"], c["id"], V.DOWN)),
            spacing="2", wrap="wrap",
        ),
        class_name="queue-card",
        style={"--kind": c["hue"]},
    )


def page() -> rx.Component:
    return rx.container(
        rx.vstack(
            navbar("/together"),
            rx.heading("Together", size="8"),
            notice_toast(TogetherState.notice),
            rx.cond(
                ProfileState.me == "",
                rx.text("Pick who you are at the top, and this page shows what is "
                        "waiting on your vote.", class_name="prose"),
                rx.cond(
                    TogetherState.has_queue,
                    _queue_card(),
                    rx.text(rx.cond(TogetherState.waiting > 0,
                                    "You're all caught up. "
                                    + TogetherState.waiting.to_string()
                                    + " of your yeses are waiting on the other vote.",
                                    "You're all caught up."),
                            class_name="prose"),
                ),
            ),
            rx.heading("You both want", size="5", as_="h2", class_name="block-head"),
            rx.cond(
                TogetherState.matches,
                rx.box(rx.foreach(TogetherState.matches, _match), class_name="match-list"),
                rx.text("No matches yet. Vote ▲ on things in Collections; when you "
                        "both do, they land here.", class_name="prose"),
            ),
            spacing="5", width="100%", align="start",
        ),
        size="4",
    )
