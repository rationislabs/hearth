"""One "+" that takes anything: a pasted link, a list of links, a line of text.

Links mostly arrive as a pasted chat message that someone then sorts by hand:
strip the ad tracking, check it is not saved already, decide shop or link or
place or idea. This is that sorting, in the app, by rules alone:

- a URL already saved as a link or a shop is skipped;
- a Google Maps link is a place;
- a link on the domain of a saved shop is a note on that shop;
- a URL that looks like a product page or a store is a shop, any other a link;
- a line of plain text is an idea.

The rules guess; every row shows its guess with a picker, so nothing is
saved as the wrong thing without the person seeing it first.
"""
from __future__ import annotations

import re
import urllib.parse as U

import reflex as rx
from sqlmodel import Session, select

TYPES = ["shop", "link", "place", "idea", "note", "skip"]

# Query keys that only identify an ad click. Prefixes, then exact names.
TRACK_PREFIX = ("utm_", "klar_", "tw_", "aw_", "mc_", "pk_", "hsa_")
TRACK_EXACT = {"fbclid", "gclid", "gbraid", "wbraid", "dclid", "msclkid", "ttclid",
               "igshid", "srsltid", "gxid", "trybe", "awc", "campaign_id", "ad_id",
               "adset_id", "_ssoloop", "fbadid", "media_type", "user-type", "audience",
               "ref_src", "_kx", "si"}

# A line copied out of a chat app starts "[11/5/26 6:28 PM] Name: ".
CHAT_PREFIX = re.compile(r"^\s*\[[^\]]*\]\s*[^:]{1,40}:\s*")
URL = re.compile(r"https?://[^\s<>\"']+")
MAPS_HOSTS = ("maps.app.goo.gl", "goo.gl", "maps.google.")
SHOP_PATH = re.compile(r"/(products?|collections|shop|store|p)/", re.I)
MAX_ITEMS = 50                  # one paste; a bigger one is a migration, not a capture


def _engine():
    from .state import ENGINE      # lazy: state imports ui, ui imports this
    return ENGINE


def clean(url: str) -> str:
    """The URL without its ad-tracking parameters; everything else kept."""
    p = U.urlsplit(url.strip().rstrip(".,;)"))
    q = [(k, v) for k, v in U.parse_qsl(p.query, keep_blank_values=True)
         if not k.lower().startswith(TRACK_PREFIX) and k.lower() not in TRACK_EXACT]
    return U.urlunsplit((p.scheme, p.netloc, p.path, U.urlencode(q), p.fragment))


def host(url: str) -> str:
    h = U.urlsplit(url).netloc.lower().split("@")[-1].split(":")[0]
    return h[4:] if h.startswith("www.") else h


def same(url: str) -> str:
    """A key for "is this the link we already have": no fragment, no trailing
    slash, no www, any scheme."""
    p = U.urlsplit(url)
    return host(url) + p.path.rstrip("/") + (f"?{p.query}" if p.query else "")


def base(url: str) -> str:
    """The registrable domain, near enough: us.shop.com and eu.shop.com are
    both shop.com."""
    # ponytail: last two labels, so example.co.uk matches every co.uk shop by
    # name only. Use tldextract if that ever bites.
    return ".".join(host(url).split(".")[-2:])


def brand(url: str) -> str:
    """A first guess at a name from the domain: "de.lounge.com" -> "Lounge"."""
    parts = [p for p in host(url).split(".") if p]
    core = parts[-2] if len(parts) >= 2 else (parts[0] if parts else "")
    return core.replace("-", " ").title()


def split(text: str) -> list[dict]:
    """Paste to items: every URL is one, every other non-empty line is one."""
    items, seen = [], set()
    for line in text.splitlines():
        line = CHAT_PREFIX.sub("", line).strip()
        if not line:
            continue
        urls = URL.findall(line)
        for u in urls:
            c = clean(u)
            if c not in seen:
                seen.add(c)
                items.append({"url": c, "text": ""})
        rest = URL.sub("", line).strip(" -–·:")
        if rest and not urls:
            items.append({"url": "", "text": rest[:500]})
    return items[:MAX_ITEMS]


def classify(items: list[dict], shops: list[dict], link_urls: set[str]) -> list[dict]:
    """The rules. `shops` is [{id, name, url}] of saved shops."""
    by_host = {base(s["url"]): s for s in shops if s["url"]}
    by_name = {s["name"].lower(): s for s in shops}
    saved = {same(u) for u in link_urls}
    out = []
    for it in items:
        u = it["url"]
        row = {"type": "idea", "name": it["text"], "url": u, "detail": "", "target": ""}
        if not u:
            pass
        elif same(u) in saved:
            row.update(type="skip", name=brand(u), detail="already saved as a link")
        elif any(h in host(u) for h in MAPS_HOSTS) or "/maps/" in u:
            m = re.search(r"/maps/place/([^/@]+)", u)
            row.update(type="place",
                       name=U.unquote_plus(m.group(1)) if m else "Place from Maps")
        elif base(u) in by_host or brand(u).lower() in by_name:
            s = by_host.get(base(u)) or by_name[brand(u).lower()]
            if same(u) == same(s["url"]):
                row.update(type="skip", name=s["name"], detail="already saved as a shop")
            else:
                row.update(type="note", name=s["name"], target=str(s["id"]),
                           detail=f"adds the link to {s['name']}")
        elif SHOP_PATH.search(U.urlsplit(u).path) or re.search(
                r"(shop|store)", host(u)) or host(u).endswith((".shop", ".store")):
            row.update(type="shop", name=brand(u))
        else:
            row.update(type="link", name=brand(u))
        out.append(row)
    return out


def save(rows: list[dict]) -> dict[str, int]:
    """Write every row that is not a skip. Returns counts by type."""
    from .models import Idea, Link, Place, Shop
    counts: dict[str, int] = {}
    with Session(_engine()) as s:
        for r in rows:
            t, name, url = r["type"], r["name"].strip()[:100], r["url"]
            if t == "shop" and name and url:
                if s.exec(select(Shop).where(Shop.name == name)).first():
                    continue
                s.add(Shop(name=name, url=url))
            elif t == "link" and url:
                if s.exec(select(Link).where(Link.url == url)).first():
                    continue
                s.add(Link(name=name or brand(url), url=url))
            elif t == "place" and name:
                s.add(Place(name=name, maps_url=url, source="manual"))
            elif t == "idea" and (name or url):
                s.add(Idea(text=name or url, notes=url if name and url else ""))
            elif t == "note" and r.get("target") and url:
                shop = s.get(Shop, int(r["target"]))
                if shop is None or url in shop.notes or same(url) == same(shop.url):
                    continue
                shop.notes = (shop.notes + "\n" + url).strip()
                s.add(shop)
            else:
                continue
            counts[t] = counts.get(t, 0) + 1
        s.commit()
    return counts


def _context() -> tuple[list[dict], set[str]]:
    from .models import Link, Shop
    with Session(_engine()) as s:
        shops = [{"id": x.id, "name": x.name, "url": x.url}
                 for x in s.exec(select(Shop).where(Shop.dismissed == False)).all()]  # noqa: E712
        links = {l.url for l in s.exec(select(Link)).all()}
    return shops, links


class CaptureState(rx.State):
    text: str = ""
    rows: list[dict[str, str]] = []
    notice: str = ""

    @rx.event
    def set_text(self, v: str):
        self.text = v

    @rx.event
    def set_type(self, i: int, v: str):
        if v in TYPES and 0 <= i < len(self.rows):
            self.rows[i] = {**self.rows[i], "type": v}

    @rx.event
    def set_name(self, i: int, v: str):
        if 0 <= i < len(self.rows):
            self.rows[i] = {**self.rows[i], "name": v.strip()}

    @rx.event
    def reset_all(self):
        self.text, self.rows, self.notice = "", [], ""

    @rx.event
    def sort(self):
        if not self.text.strip():
            return
        self.notice = ""
        self.rows = classify(split(self.text), *_context())
        if not self.rows:
            self.notice = "nothing to sort"

    @rx.event
    def save_all(self):
        counts = save(self.rows)
        self.notice = ("saved " + ", ".join(f"{n} {t}{'s' if n > 1 else ''}"
                                            for t, n in counts.items())
                       if counts else "nothing new to save")
        self.text, self.rows = "", []


def _row(r: rx.Var, i: rx.Var) -> rx.Component:
    # A grid, not an hstack: in a flex row the select kept its width and the
    # name column collapsed to nothing on a phone.
    return rx.box(
        rx.select(TYPES, value=r["type"], on_change=lambda v: CaptureState.set_type(i, v),
                  size="1", custom_attrs={"aria-label": "Save as"}),
        rx.box(
            rx.input(default_value=r["name"], key=r["url"] + r["name"], size="1",
                     on_blur=lambda v: CaptureState.set_name(i, v), width="100%",
                     custom_attrs={"aria-label": "Name"}),
            rx.text(rx.cond(r["detail"] != "", r["detail"], r["url"]), size="1",
                    class_name="capture-url"),
        ),
        class_name="capture-row",
    )


def capture_button() -> rx.Component:
    """The "+" in the bar and its sheet."""
    return rx.dialog.root(
        rx.dialog.trigger(rx.icon_button(rx.icon("plus", size=18), size="2",
                                         variant="ghost", class_name="nav-plus",
                                         aria_label="Add anything")),
        rx.dialog.content(
            rx.dialog.title("Add anything"),
            rx.dialog.description(
                "Paste links or type an idea. Hearth sorts them into shops, links, "
                "places and ideas, and strips the ad tracking.", size="1",
                style={"color": "var(--dim)"}),
            rx.vstack(
                rx.text_area(placeholder="https://… or “try the new ramen place”",
                             value=CaptureState.text, on_change=CaptureState.set_text,
                             rows="4", width="100%",
                             custom_attrs={"aria-label": "What to add"}),
                rx.hstack(
                    rx.button("Sort", on_click=CaptureState.sort, size="2"),
                    rx.cond(CaptureState.rows,
                            rx.button("Save all", on_click=CaptureState.save_all,
                                      size="2", color_scheme="green"),
                            rx.fragment()),
                    rx.spacer(),
                    rx.dialog.close(rx.button("Close", size="2", variant="soft",
                                              on_click=CaptureState.reset_all)),
                    width="100%", align="center",
                ),
                rx.cond(CaptureState.notice != "",
                        rx.text(CaptureState.notice, size="2", role="status",
                                style={"color": "var(--good)"}),
                        rx.fragment()),
                rx.foreach(CaptureState.rows, _row),
                spacing="3", width="100%", padding_top="0.75rem",
            ),
            max_width="40rem",
        ),
    )
