"""Checks for the rest of /admin and the "+" in the bar: a car date due soon
is marked and bad cell input is refused, a link is only ever a web address,
ideas filter by status and project, News parses both feed formats offline,
and Capture sorts a paste by its rules and saves what it sorted.

    ./hearth/.venv/bin/python tests/test_admin_more.py
"""
import datetime as dt

import reflex as rx
from sqlmodel import Session, select              # noqa: E402

import _db  # first: never the real hearth.db
_db.migrate()

from hearth.core import capture as CP              # noqa: E402
from hearth.core.models import Car, Idea, Link, Place, Shop   # noqa: E402
from hearth.core.state import ENGINE              # noqa: E402
from hearth.pages import admin as AD              # noqa: E402
from hearth.pages import cars as CR               # noqa: E402
from hearth.pages import ideas as ID              # noqa: E402
from hearth.pages import links as LK              # noqa: E402
from hearth.pages import news as NW               # noqa: E402

PREFIX = "zz-test-more-"


def state(cls):
    return rx.State(_reflex_internal_init=True).get_substate(
        cls.get_full_name().split(".")[1:])


def _wipe(model, *ids):
    with Session(ENGINE) as s:
        for i in ids:
            row = s.get(model, i)
            if row:
                s.delete(row)
        s.commit()


def test_a_car_date_within_30_days_is_marked_and_bad_input_refused():
    today = dt.date(2026, 12, 10)
    c = {"service_due": "2026-12-20", "inspection_due": "2027-06-01", "insurance_due": ""}
    assert CR.soon(c, today) == "service_due"
    st = state(CR.CarState)
    st.new_name, st.new_kind = PREFIX + "car", "own"
    st.add()
    with Session(ENGINE) as s:
        cid = s.exec(select(Car).where(Car.name == PREFIX + "car")).one().id
    try:
        st.set_field(cid, "km", "120.000")
        st.set_field(cid, "inspection_due", "not a date")
        assert "not a valid inspection due" in st.notice
        st.set_field(cid, "url", "javascript:alert(1)")
        assert "not a valid url" in st.notice
        st.set_field(cid, "price", "inf")
        with Session(ENGINE) as s:
            car = s.get(Car, cid)
            assert car.km == 120000 and car.inspection_due is None
            assert car.url == "" and car.cents is None
        st.set_field(cid, "name", "")
        assert next(r for r in st.owned if r.id == cid).name == PREFIX + "car"
    finally:
        _wipe(Car, cid)
    st.set_field(cid, "plate", "W-1")
    assert "removed in another tab" in st.notice


def test_a_link_is_only_ever_a_web_address():
    assert LK.clean_url("example.com") == "https://example.com"
    assert LK.clean_url("localhost:8080") == "https://localhost:8080"
    for bad in ("javascript:alert(1)", "file:///etc/passwd", "data:text/html,x",
                "two words", ""):
        assert LK.clean_url(bad) is None, bad
    st = state(LK.LinkState)
    st.new_url = "javascript:alert(1)"
    st.add()
    assert "not a web address" in st.notice


def test_ideas_filter_by_status_and_project():
    st, ids = state(ID.IdeaState), []
    try:
        for text, project in (("garden bench", PREFIX + "garden"),
                              ("tomatoes", PREFIX + "garden"), ("rome", "")):
            st.new_text, st.new_project = PREFIX + text, project
            st.add()
        with Session(ENGINE) as s:
            ids = [i.id for i in s.exec(select(Idea).where(Idea.text.startswith(PREFIX)))]
        mine = lambda: {r.text for r in st.rows if r.text.startswith(PREFIX)}
        assert len(mine()) == 3
        st.set_status(ids[1], "done")
        assert PREFIX + "tomatoes" not in mine(), "done hides until picked"
        st.set_status_filter("done")
        assert mine() == {PREFIX + "tomatoes"}
        st.set_status_filter("done")                     # same chip clears it
        st.set_project_filter(PREFIX + "garden")
        assert mine() == {PREFIX + "garden bench"}
        chip = next(p for p in st.projects if p["name"] == PREFIX + "garden")
        assert chip["on"] and chip["label"].endswith(" 1"), chip
        st.set_status(ids[0], "bogus")
        assert next(r for r in st.rows if r.id == ids[0]).status == "new"
    finally:
        _wipe(Idea, *ids)


RSS2 = b"""<rss><channel>
<item><title>Old</title><link>https://a.example/1</link>
<pubDate>Mon, 07 Dec 2026 08:00:00 GMT</pubDate></item>
<item><title>New &amp; &lt;b&gt;bold&lt;/b&gt;</title><link>https://a.example/2</link>
<description>&lt;p&gt;Summary&lt;/p&gt;</description>
<pubDate>Thu, 10 Dec 2026 08:00:00 GMT</pubDate></item>
<item><title>Bad link</title><link>javascript:x</link></item>
</channel></rss>"""
RSS1 = b"""<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
 xmlns="http://purl.org/rss/1.0/" xmlns:dc="http://purl.org/dc/elements/1.1/">
<item><title>DW story</title><link>https://b.example/1</link>
<dc:date>2026-12-10T07:00:00Z</dc:date></item></rdf:RDF>"""


def test_news_reads_both_feed_formats_and_drops_the_stale():
    a, b = NW.parse("A", RSS2), NW.parse("B", RSS1)
    assert [i["title"] for i in a] == ["New & bold", "Old"], "no javascript: link"
    assert a[0]["summary"] == "Summary"
    now = dt.datetime(2026, 12, 10, 9, tzinfo=dt.timezone.utc)
    merged = NW.merge([a, b], now)
    assert [i["title"] for i in merged] == ["New & bold", "DW story"], "Old is > 36h"
    assert NW.ago(merged[0]["when"], now) == "1h"


def test_capture_sorts_a_paste_and_saves_it():
    paste = ("[1/2/26 9:00 PM] Sam: look https://shop.example.com/products/x"
             "?utm_source=ig&fbclid=1&id=3\n"
             "https://www.google.com/maps/place/Cafe+Kafka/@48.2,16.3\n"
             f"https://{PREFIX}saved.example/a/\n"
             "https://framework.example/\n"
             f"{PREFIX}try the ramen place\n")
    items = CP.split(paste)
    assert items[0]["url"] == "https://shop.example.com/products/x?id=3", "trackers gone"
    shops = [{"id": 1, "name": "Elsewhere", "url": "https://other.example.com"}]
    rows = CP.classify(items, shops, {f"https://{PREFIX}saved.example/a"})
    assert [r["type"] for r in rows] == ["note", "place", "skip", "link", "idea"], rows
    assert rows[1]["name"] == "Cafe Kafka" and rows[3]["name"] == "Framework"
    assert CP.classify(CP.split("https://neu.store/x"), [], set())[0]["type"] == "shop"
    assert len(CP.split("\n".join(f"https://e.example/{i}" for i in range(80)))) == CP.MAX_ITEMS

    rows[0]["type"] = "shop"                      # the picker overrides the guess
    rows[0]["name"] = PREFIX + "shop"
    rows[1]["name"] = PREFIX + "cafe"
    rows[3]["name"] = PREFIX + "framework"
    try:
        assert CP.save(rows) == {"shop": 1, "place": 1, "link": 1, "idea": 1}
        assert CP.save(rows[:1] + rows[3:4]) == {}, "a second save adds nothing"
    finally:
        with Session(ENGINE) as s:
            for model, col in ((Shop, Shop.name), (Place, Place.name), (Link, Link.name),
                               (Idea, Idea.text)):
                for r in s.exec(select(model).where(col.startswith(PREFIX))):
                    s.delete(r)
            s.commit()


def test_admin_renders_its_five_sections():
    html = str(AD.page().render())
    for anchor in ("budget", "cars", "links", "ideas"):
        assert f'"{anchor}"' in html, anchor
    assert "Desk" in str(NW.page().render())


if __name__ == "__main__":
    for fn in (test_a_car_date_within_30_days_is_marked_and_bad_input_refused,
               test_a_link_is_only_ever_a_web_address,
               test_ideas_filter_by_status_and_project,
               test_news_reads_both_feed_formats_and_drops_the_stale,
               test_capture_sorts_a_paste_and_saves_it,
               test_admin_renders_its_five_sections):
        fn()
        print(f"  ok  {fn.__name__}")
    print("admin, news and capture checks passed")
