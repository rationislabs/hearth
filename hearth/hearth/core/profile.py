"""Who is using this browser, and the two names to show.

Kept in the browser's localStorage, not the database: the tailnet is the only
login and one identity can cover both people's devices, so the server cannot
know who is holding the phone. The header toggle switches in one tap, because
one phone shared by both people is a supported case. This is the honour
system, on purpose.
"""
from datetime import datetime

import reflex as rx

from . import household as H


class ProfileState(rx.State):
    me: str = rx.LocalStorage("", name="couples_me", sync=True)   # name kept from before the rename: the browser remembers who you are under it
    names: dict[str, str] = {s: "" for s in H.SLOTS}
    initials: dict[str, str] = {s: s for s in H.SLOTS}
    backup_warning: str = ""

    @rx.event
    def load(self):
        self.names = H.names()
        self.initials = {s: (n[:1].upper() or s) for s, n in self.names.items()}
        self.backup_warning = H.backup_warning(datetime.now())
        if self.me not in H.SLOTS:     # cleared, or a value from an older build
            self.me = ""

    @rx.event
    def gate(self, route: str):
        """First on_load of every page: fresh names, and /setup until it is done."""
        self.load()
        target = H.setup_redirect(route, H.settings().setup_done)
        if target:
            return rx.redirect(target)

    @rx.event
    def pick(self, slot: str):
        if slot not in H.SLOTS:
            return
        self.me = slot
        # Most pages read `me` in the browser and redraw on their own. Us, Me and Check-in
        # compute theirs for one person on the server, so they reload.
        return reload_for(self.router.page.path)


def reload_for(path: str):
    """What a pick on `path` reloads. Check-in rows are private, so every pick
    clears them, and /checkin itself reloads them for the new person."""
    from ..pages.checkin import CheckinState             # pages import this module
    if path == "/checkin":
        return CheckinState.load
    if path == "/us":
        from ..pages.us import UsState
        return [UsState.load, CheckinState.clear]
    if path == "/me":
        from ..pages.rooms import RoomState
        return [RoomState.load_me, CheckinState.clear]
    return CheckinState.clear


def toggle() -> rx.Component:
    """Who this browser votes as: one name, and one tap hands the phone over.

    Both names side by side read as two equal buttons and left you checking
    which one was lit. Now the bar says whose phone this is; tapping it
    switches to the other person, so a shared phone still takes one tap. Only
    before anyone has picked do both names show, as the question it is.
    """
    a, b = H.SLOTS[0], H.SLOTS[1]
    return rx.cond(
        ProfileState.me == "",
        rx.hstack(
            rx.text("Who's this?", size="1", style={"color": "var(--dim)"}),
            *[rx.button(ProfileState.names[s], size="1", variant="surface",
                        on_click=ProfileState.pick(s)) for s in H.SLOTS],
            spacing="1", align="center", class_name="profile-toggle",
        ),
        rx.el.button(
            rx.el.span(ProfileState.initials[ProfileState.me], class_name="me-dot"),
            rx.el.span(ProfileState.names[ProfileState.me], class_name="me-name"),
            rx.icon("arrow-left-right", size=12, class_name="me-swap"),
            type="button",
            on_click=ProfileState.pick(rx.cond(ProfileState.me == a, b, a)),
            title="Tap to hand the phone over",
            aria_label="Voting as " + ProfileState.names[ProfileState.me] + ". Switch person.",
            class_name="me-chip",
        ),
    )
