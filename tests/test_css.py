"""Structural checks on assets/hearth.css.

These exist because of a real failure: the bubbly block sat at the end of the
file, and a script that rebuilt the tail from the generated marker onward
deleted it silently. Nobody noticed for two sessions, and a commit message
claimed it had been kept while it was not in the tree.

    ./.venv/bin/python test_css.py
"""
import pathlib
import sys

import _db  # noqa: F401  (first: never the real hearth.db)

CSS = pathlib.Path(__file__).resolve().parents[1] / "hearth" / "assets" / "hearth.css"


def text():
    return CSS.read_text()


def test_braces_balance():
    t = text()
    assert t.count("{") == t.count("}"), "unbalanced braces"


def test_the_bubbly_block_is_present():
    """It was lost once."""
    t = text()
    assert "BUBBLY" in t, "the bubbly block is gone again"
    assert ".tonight-card { border-radius" in t


def test_the_container_width_targets_the_element_that_carries_it():
    """Radix puts max-width on .rt-ContainerInner. Overriding .rt-Container
    changes nothing, which is exactly what happened the first time."""
    t = text()
    assert "--container-4: 1440px" in t, "the width token was not raised"
    assert "max-width: none; width: 100%;\n  padding-left" not in t, \
        "the old no-op .rt-Container override is back"


def test_no_page_still_sets_container_padding_inline():
    """An inline padding on rx.container beats every gutter rule here."""
    import pathlib as _p
    # rglob: the package is split into core/ and pages/, a flat glob misses both
    for f in (_p.Path(__file__).resolve().parents[1] / "hearth" / "hearth").rglob("*.py"):
        assert 'padding="1.75rem 1.5rem"' not in f.read_text(), f.name


def test_the_navbar_breaks_out_of_the_container():
    """The container caps at 1440px, so cancelling its gutter only reached the
    container's edges, not the window's. The bar has to break out."""
    t = text()
    nav = t[t.index(".nav {"):t.index("}", t.index(".nav {"))]
    assert "margin-inline: calc(50% - 50vw)" in nav, \
        "the navbar is back inside the container's width"
    assert "width: 100vw" in nav, \
        "a negative margin moves an edge; it does not stretch the box"
    assert "position: sticky" in nav

    # An inline width on the hstack beats all of the above, silently.
    import pathlib as _p
    ui = (_p.Path(__file__).resolve().parents[1] / "hearth" / "hearth" / "core" / "ui.py").read_text()
    bar = ui[ui.index("def navbar("):ui.index("def chip(")]
    code = "\n".join(l for l in bar.split("\n")
                     if not l.lstrip().startswith("#"))
    assert 'width="100%"' not in code, "navbar has an inline width again"


def test_the_bar_has_four_tabs_and_no_decoration():
    """Tonight, Together, Collections, Home; no daily emoji, no backup sentence."""
    from hearth.core.ui import TABS, navbar
    assert [t[0] for t in TABS] == ["Tonight", "Together", "Collections", "Home"]
    js = str(navbar("/").render())
    assert "nav-emoji" not in js and "nav-backup-warning" not in js


def test_every_paged_table_has_prev_next_above_and_below():
    """Two pairs per paged table, so a long page never needs scrolling back up.
    Recipes is a list now, with one pair below it, shown only past one page.
    Rendered rather than grepped: catalog_table is one function drawing two tables."""
    from hearth import hearth as L
    from hearth.pages import convo, dates, music, recipes
    # convo's question card carries a Prev/Next pair of its own
    for name, page, want in (("library", L.index, 2),
                             ("convo", convo.page, 3), ("dates", dates.page, 2),
                             ("recipes", recipes.index, 1), ("music", music.page, 2)):
        js = str(page().render())
        assert js.count('"Prev"') == js.count('"Next"') == want, name


def test_the_phone_tab_bar_lists_every_tab_and_marks_this_page():
    """Below 48em the tabs move to a bar at the bottom. Every tab is in it, and
    a collection page lights Collections."""
    from hearth.core.ui import TABS
    from hearth.pages import convo
    js = str(convo.page().render())
    assert js.count("tabbar-item") == len(TABS)
    assert js.count("tabbar-item on") == 1
    assert js.count("strip-item on") == 1, "the collections strip lost its place"

def test_every_block_is_present():
    t = text()
    for name in (".nav {", ".toast {", ".question-card {", ".vote-btn {",
                 ".tonight-card {"):
        assert name in t, f"{name} missing"


def test_phone_tables_scroll_in_one_place():
    """The 34rem floor sat on Radix's table root, so on a phone the root and
    the box around it both scrolled sideways. It belongs on the table inside
    Radix's own scroll viewport."""
    import re as _re
    src = CSS.parent.parent / "hearth"
    hits = [f"{f.name}:{n}" for f in sorted(src.rglob("*.py"))
            for n, line in enumerate(f.read_text().splitlines(), 1)
            if _re.search(r'min_width=\["34rem"', line)]
    assert not hits, f"table roots still carry the floor: {hits}"
    assert _re.search(r"@media \(max-width: 47\.99em\)\s*\{\s*\.rt-TableRootTable\s*\{\s*min-width: 34rem",
                      text()), "the floor is not on .rt-TableRootTable below 48em"


if __name__ == "__main__":
    for fn in (test_braces_balance,
               test_the_bubbly_block_is_present,
               test_the_container_width_targets_the_element_that_carries_it,
               test_no_page_still_sets_container_padding_inline,
               test_the_navbar_breaks_out_of_the_container,
               test_the_bar_has_four_tabs_and_no_decoration,
               test_every_paged_table_has_prev_next_above_and_below,
               test_the_phone_tab_bar_lists_every_tab_and_marks_this_page,
               test_every_block_is_present,
               test_phone_tables_scroll_in_one_place):
        fn()
        print(f"  ok  {fn.__name__}")
    print("css checks passed")
