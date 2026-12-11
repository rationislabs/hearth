"""News: a high overview of the world.

World desks from different countries, read from their public RSS feeds,
so no key and no account. Each source is capped at PER_SOURCE stories, so DW's
140-item feed cannot drown out NPR's ten, then everything is merged newest
first. Feeds checked live on 2026-10-08 and 2026-10-15.

Fetched in the background on page load and kept for CACHE_MINUTES, so moving
between tabs does not refetch every feed.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import email.utils
import html
import re
import time
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

import reflex as rx

from ..core.ui import chip, data_table, empty_state, filter_row, page_shell

SOURCES = [  # (name, feed, hue)
    ("BBC", "https://feeds.bbci.co.uk/news/world/rss.xml", "#E45F4F"),
    ("NYT", "https://rss.nytimes.com/services/xml/rss/nyt/World.xml", "#B9C6D8"),
    ("NPR", "https://feeds.npr.org/1004/rss.xml", "#538AC6"),
    ("Al Jazeera", "https://www.aljazeera.com/xml/rss/all.xml", "#F2A93B"),
    ("DW", "https://rss.dw.com/rdf/rss-en-all", "#3FB6A8"),
    ("France 24", "https://www.france24.com/en/rss", "#8A7DD8"),
    ("CBC", "https://www.cbc.ca/webfeed/rss/rss-world", "#D2668E"),
    ("UN News", "https://news.un.org/feed/subscribe/en/news/all/rss.xml", "#6FBF73"),
    # The regions the first eight left thin.
    ("Guardian", "https://www.theguardian.com/world/rss", "#7FB7E6"),
    ("SCMP", "https://www.scmp.com/rss/91/feed", "#E8B84A"),
    ("Times of India", "https://timesofindia.indiatimes.com/rssfeeds/296589292.cms", "#E07A3F"),
    ("Japan Times", "https://www.japantimes.co.jp/feed/", "#C9B6F2"),
    ("ABC Australia", "https://www.abc.net.au/news/feed/2942460/rss.xml", "#A1C653"),
    ("Euronews", "https://www.euronews.com/rss?level=theme&name=news", "#5FBE8C"),
]
HUE = {name: hue for name, _, hue in SOURCES}
PER_SOURCE = 10
MAX_AGE_HOURS = 36
CACHE_MINUTES = 15

_cache: tuple[float, list[dict]] = (0.0, [])


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child(el, name: str) -> str:
    for c in el:
        if _local(c.tag) == name:
            return (c.text or "").strip()
    return ""


def _when(el) -> dt.datetime | None:
    """pubDate (RSS 2.0, RFC 822) or dc:date (DW's RSS 1.0, ISO 8601), in UTC."""
    raw = _child(el, "pubDate") or _child(el, "date")
    if not raw:
        return None
    try:
        t = email.utils.parsedate_to_datetime(raw)
    except (TypeError, ValueError):
        try:
            t = dt.datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None
    return (t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)).astimezone(dt.timezone.utc)


def _plain(text: str, limit: int = 220) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


def parse(source: str, xml: bytes) -> list[dict]:
    """Every <item> in an RSS 2.0 or RSS 1.0 feed, newest first."""
    out = []
    for el in ET.fromstring(xml).iter():
        if _local(el.tag) != "item":
            continue
        title, link = _child(el, "title"), _child(el, "link")
        if not title or not link.startswith(("http://", "https://")):
            continue
        out.append({"source": source, "title": _plain(title, 300), "link": link,
                    "summary": _plain(_child(el, "description")), "when": _when(el)})
    return sorted(out, key=lambda i: i["when"] or dt.datetime.min.replace(
        tzinfo=dt.timezone.utc), reverse=True)


def _fetch(src) -> list[dict]:
    name, url, _hue = src
    req = urllib.request.Request(url, headers={"User-Agent": "hearth/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return parse(name, r.read())[:PER_SOURCE]
    except Exception:          # one dead feed must not empty the page
        return []


def merge(per_source: list[list[dict]], now: dt.datetime) -> list[dict]:
    cutoff = now - dt.timedelta(hours=MAX_AGE_HOURS)
    items = [i for batch in per_source for i in batch
             if i["when"] is None or i["when"] >= cutoff]
    return sorted(items, key=lambda i: i["when"] or cutoff, reverse=True)


def ago(when: dt.datetime | None, now: dt.datetime) -> str:
    if when is None:
        return ""
    mins = int((now - when).total_seconds() // 60)
    return f"{mins}m" if mins < 60 else f"{mins // 60}h"


def headlines() -> list[dict]:
    global _cache
    if time.time() - _cache[0] > CACHE_MINUTES * 60 or not _cache[1]:
        with ThreadPoolExecutor(len(SOURCES)) as pool:
            got = list(pool.map(_fetch, SOURCES))
        _cache = (time.time(), merge(got, dt.datetime.now(dt.timezone.utc)))
    return _cache[1]


@dataclasses.dataclass
class Story:
    source: str
    hue: str
    title: str
    link: str
    summary: str
    ago: str


class NewsState(rx.State):
    _items: list[dict] = []
    source: str = ""
    loading: bool = False

    @rx.event(background=True)
    async def load(self):
        async with self:
            if self.loading:
                return
            self.loading = True
        items = await rx.run_in_thread(headlines)
        async with self:
            self._items, self.loading = items, False

    @rx.var
    def stories(self) -> list[Story]:
        now = dt.datetime.now(dt.timezone.utc)
        return [Story(source=i["source"], hue=HUE.get(i["source"], "var(--rule)"),
                      title=i["title"], link=i["link"], summary=i["summary"],
                      ago=ago(i["when"], now))
                for i in self._items if not self.source or i["source"] == self.source]

    @rx.var
    def summary(self) -> str:
        live = len({i["source"] for i in self._items})
        return (f"{len(self._items)} stories from {live} of {len(SOURCES)} desks, "
                f"last {MAX_AGE_HOURS}h")

    @rx.event
    def set_source(self, name: str):
        self.source = "" if name == self.source else name


def _row(s: rx.Var) -> rx.Component:
    return rx.table.row(
        rx.table.cell(rx.badge(s.source, style={"background": s.hue, "color": "var(--ink)"})),
        rx.table.row_header_cell(rx.vstack(
            rx.link(s.title, href=s.link, is_external=True, size="2", weight="bold"),
            rx.text(s.summary, size="1", style={"color": "var(--dim)"}),
            spacing="1", align="start")),
        rx.table.cell(rx.text(s.ago, size="1", class_name="tnum", style={"color": "var(--dim)"})),
    )


def page() -> rx.Component:
    return page_shell(
        "News", "/news",
        filter_row("desk", rx.hstack(
            *[chip(name, NewsState.source == name, NewsState.set_source(name), hue=hue)
              for name, _, hue in SOURCES],
            spacing="2", wrap="wrap")),
        rx.cond(NewsState.loading & (NewsState.stories.length() == 0),
                rx.text("Reading the desks…", size="2", style={"color": "var(--dim)"}),
                rx.box(data_table(["Desk", "Story", "Age"], NewsState.stories, _row,
                                  empty=empty_state("No stories. A feed may be down; "
                                                    "try again in a minute.")),
                       class_name="news-table", width="100%")),
        aside=rx.text(NewsState.summary, size="1", class_name="tnum", style={"color": "var(--dim)"}),
    )
