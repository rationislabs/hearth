"""Us: the vote deck, and what you both want.

Votes are the one thing an off-the-shelf app cannot do for two people, and in
a table they sit in a cell a phone scrolls sideways to reach. This deals one
item at a time instead, from every kind that takes a vote, with three big
buttons, a swipe and the arrow keys (assets/keys.js) all pressing the same
buttons. Under the deck: everything you have both said yes to.

The deck is for whoever is picked in the header (core/profile.py); switching
person there redeals it. No schema change: `core/verdicts.py` already stores
one vote per person per row for every kind used here.
"""
from __future__ import annotations

import zlib

import reflex as rx
from sqlmodel import Session, select

from ..core import verdicts as V
from ..core.models import Game, Place, Recipe, Title, Verdict
from ..core.profile import ProfileState
from ..core.state import ENGINE
from ..core.ui import chip, country_name, notice_toast, page_shell

GROUPS = {
    "all": ["place", "title", "recipe", "game"],
    "places": ["place"], "watch": ["title"], "food": ["recipe"], "games": ["game"],
}
GROUP_LABELS = [("all", "All"), ("places", "Places"), ("watch", "Watch"),
                ("food", "Food"), ("games", "Games")]
# kind -> (word on the card, hue, list it lives in). Hues as on Tonight.
KINDS = {"place": ("go", "var(--mustard)", "/dates"),
         "recipe": ("cook", "var(--vermilion)", "/recipes"),
         "game": ("play", "#6FBF73", "/household#games"),
         "title": ("watch", "#8A7DD8", "/library")}
VOTE_WORD = {V.UP: "Yes", V.MID: "Maybe", V.DOWN: "No"}


def _short(text: str, n: int = 260) -> str:
    text = (text or "").strip()
    return text if len(text) <= n else text[:n].rsplit(" ", 1)[0] + "…"


def _rows(s: Session, kind: str, open_only: bool = True) -> dict[int, dict]:
    """{id: {title, meta, detail, href}} for every row of `kind` that takes a vote:
    nothing dismissed. `open_only` also leaves out what is already done (a place
    visited) and spicy games, which this page could show on a shared screen."""
    if kind == "place":
        q = select(Place).where(Place.dismissed == False)                  # noqa: E712
        if open_only:
            q = q.where(Place.visited == False)                            # noqa: E712
        return {p.id: {"title": p.name, "href": "/dates",
                       "meta": " · ".join(x for x in (p.city, country_name(p.country)) if x),
                       "detail": _short(p.note or p.tags.replace(",", " · "))}
                for p in s.exec(q).all()}
    if kind == "title":
        return {t.id: {"title": t.name, "href": "/library",
                       "meta": " · ".join(x for x in (t.medium, str(t.year or "")) if x),
                       "detail": _short(t.description)}
                for t in s.exec(select(Title)).all()}
    if kind == "recipe":
        return {r.id: {"title": r.name, "href": f"/recipes/{r.slug}", "meta": "",
                       "detail": _short(r.description)}
                for r in s.exec(select(Recipe)).all()}
    if kind == "game":
        q = select(Game).where(Game.dismissed == False)                    # noqa: E712
        if open_only:
            q = q.where(Game.spicy == False)                               # noqa: E712
        return {g.id: {"title": g.name, "href": "/household#games",
                       "meta": " · ".join(x for x in (g.kind, g.players) if x),
                       "detail": _short(g.note)}
                for g in s.exec(q).all()}
    return {}


def queue(candidates: list[tuple[str, int]], held: dict[tuple[str, int], dict[str, str]],
          me: str) -> list[tuple[str, int]]:
    """What `me` has not voted on, best first.

    1. the other one said yes: one vote from a match
    2. the other one said maybe
    3. nobody has voted yet
    4. the other one said no: least worth a vote
    Within a tier the kinds are mixed by a fixed hash, so "All" is not every
    place before the first film, and the order is the same on every load —
    which is what lets Undo put a card back where it was.
    """
    others = [p for p in V.PEOPLE if p != me]
    tier = {V.UP: 0, V.MID: 1, None: 2, V.DOWN: 3}

    def key(c):
        votes = held.get(c, {})
        best = min((tier[votes[o]] for o in others if votes.get(o)), default=tier[None])
        return best, zlib.crc32(f"{c[0]}:{c[1]}".encode())
    return sorted((c for c in candidates if not held.get(c, {}).get(me)), key=key)


class UsState(rx.State):
    group: str = "all"
    me: str = ""                  # copied from ProfileState on every deal
    other_name: str = ""
    _card: dict = {}
    _left: int = 0
    _waiting: int = 0
    _last: dict = {}
    matches: list[dict[str, str]] = []
    match: str = ""
    match_href: str = ""
    notice: str = ""

    @rx.event
    async def load(self):
        await self._deal()

    async def _deal(self):
        profile = await self.get_state(ProfileState)
        self.me = profile.me if profile.me in V.PEOPLE else ""
        other = next((p for p in V.PEOPLE if p != self.me), "")
        self.other_name = profile.names.get(other, "") or "The other one"
        kinds = GROUPS.get(self.group, GROUPS["all"])
        with Session(ENGINE) as s:
            everything = {k: _rows(s, k, open_only=False) for k in GROUPS["all"]}
            rows = {k: _rows(s, k) for k in kinds}
            held: dict[tuple[str, int], dict[str, str]] = {}
            for v in s.exec(select(Verdict)).all():
                held.setdefault((v.kind, v.row_id), {})[str(v.user_id)] = v.value
        self.matches = sorted(
            ({"word": KINDS[k][0], "hue": KINDS[k][1], "name": everything[k][i]["title"],
              "href": everything[k][i]["href"]}
             for (k, i), votes in held.items()
             if k in everything and i in everything[k] and V.agreed(votes)),
            key=lambda m: (m["word"], m["name"].lower()))
        if not self.me:
            self._card, self._left, self._waiting = {}, 0, 0
            return
        q = queue([(k, i) for k in kinds for i in rows[k]], held, self.me)
        self._left = len(q)
        self._waiting = sum(1 for c in q if held.get(c, {}).get(other) == V.UP)
        if not q:
            self._card = {}
            return
        kind, rid = q[0]
        word, hue, _ = KINDS[kind]
        self._card = {"kind": kind, "id": rid, **rows[kind][rid], "word": word, "hue": hue}

    @rx.var
    def card(self) -> dict[str, str]:
        return {k: str(v) for k, v in self._card.items()}

    @rx.var
    def has_card(self) -> bool:
        return bool(self._card)

    @rx.var
    def tally(self) -> str:
        if not self._left:
            return ""
        wait = (f"{self.other_name} said yes to {self._waiting} · "
                if self._waiting else "")
        return f"{wait}{self._left} left to vote on"

    @rx.var
    def can_undo(self) -> bool:
        return bool(self._last)

    @rx.event
    async def set_group(self, g: str):
        if g in GROUPS:
            self.group = g
            await self._deal()

    @rx.event
    async def vote(self, value: str):
        c = self._card
        if not c or value not in V.VALUES:
            return
        if not await V.write_as(self, c["kind"], c["id"], self.me, value):
            return                  # the header switched person since the deal
        self._last = {"kind": c["kind"], "id": c["id"], "value": value}
        if V.agreed(V.read(c["kind"], [c["id"]])[c["id"]]):
            self.match, self.match_href = c["title"], c["href"]
        else:
            self.match = ""
        await self._deal()

    @rx.event
    async def undo(self):
        """Writing the value already held clears it (verdicts.write), so the card
        is unvoted again and, being first in its tier, comes straight back."""
        last = self._last
        if not last:
            return
        await V.write_as(self, last["kind"], last["id"], self.me, last["value"])
        self._last, self.match = {}, ""
        await self._deal()

    @rx.event
    def clear_match(self):
        self.match = ""


def _vote_button(value: str) -> rx.Component:
    return rx.button(
        rx.text(V.GLYPH[value], as_="span", aria_hidden="true"),
        VOTE_WORD[value],
        on_click=UsState.vote(value), size="4",
        class_name=f"deck-vote deck-{value}",
        custom_attrs={"data-vote": value},
    )


def _deck() -> rx.Component:
    c = UsState.card
    return rx.vstack(
        rx.cond(
            UsState.match != "",
            rx.hstack(
                rx.text("You both want ", rx.link(UsState.match, href=UsState.match_href),
                        size="3", weight="bold"),
                rx.spacer(),
                rx.button("Nice", on_click=UsState.clear_match, size="1", variant="soft"),
                width="100%", align="center", class_name="deck-match", role="status",
            ),
            rx.fragment(),
        ),
        rx.cond(
            UsState.has_card,
            rx.vstack(
                rx.box(
                    rx.hstack(
                        rx.text(c["word"], size="1", class_name="deck-kind",
                                style={"color": c["hue"]}),
                        rx.spacer(),
                        rx.text(c["meta"], size="1", style={"color": "var(--dim)"}),
                        width="100%",
                    ),
                    rx.heading(c["title"], size="8", as_="h2", class_name="deck-title"),
                    rx.cond(c["detail"] != "",
                            rx.text(c["detail"], class_name="prose deck-detail"),
                            rx.fragment()),
                    rx.link("open in its list ↗", href=c["href"], size="1",
                            style={"color": "var(--dim)"}),
                    class_name="deck-card", width="100%",
                    # A new key per card remounts it, so each one deals in.
                    key=c["kind"] + c["id"],
                ),
                rx.hstack(_vote_button(V.DOWN), _vote_button(V.MID), _vote_button(V.UP),
                          spacing="3", width="100%", class_name="deck-votes"),
                spacing="3", width="100%",
            ),
            rx.box(rx.text("Nothing left to vote on here. Pick another group, or come "
                           "back when the other one has voted.", class_name="prose"),
                   class_name="block", width="100%"),
        ),
        rx.hstack(
            rx.text(UsState.tally, size="1", class_name="tnum",
                    style={"color": "var(--dim)"}),
            rx.spacer(),
            rx.button("Undo", on_click=UsState.undo, size="1", variant="ghost",
                      disabled=~UsState.can_undo),
            width="100%", align="center",
        ),
        spacing="3", width="100%", max_width="40rem",
    )


def _match(m: rx.Var) -> rx.Component:
    return rx.link(
        rx.el.span(m["word"], class_name="kind-word", style={"color": m["hue"]}),
        rx.el.span(m["name"], class_name="match-name"),
        href=m["href"], underline="none", class_name="match-row",
    )


def page() -> rx.Component:
    return page_shell(
        "Us", "/us",
        rx.hstack(*[chip(label, UsState.group == key, UsState.set_group(key),
                         hue="var(--mustard)") for key, label in GROUP_LABELS],
                  spacing="2", wrap="wrap", width="100%"),
        rx.cond(UsState.me != "", _deck(),
                rx.text("Pick who you are at the top, and the cards waiting on your "
                        "vote are dealt here, one at a time.", class_name="prose")),
        notice_toast(UsState.notice),
        rx.heading("You both want", size="5", as_="h2", class_name="block-head"),
        rx.cond(
            UsState.matches,
            rx.box(rx.foreach(UsState.matches, _match), class_name="match-list"),
            rx.text("No matches yet. When you both say yes to something, it lands here.",
                    class_name="prose"),
        ),
        aside=rx.text("one at a time, together", size="1", style={"color": "var(--dim)"}),
    )
