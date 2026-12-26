"""Scope home, page by page review 1 (rikk, 25 Dec 2026): the first screen a trader reads.

What a trader saw on staging, in a 1536 x 647 window:

* The dial card is pinned 104px down and is 750px tall, so the Start here card under the dial,
  with the page's main button, stayed below the screen until the very end of the page.
* The headline named one holding's gain and not its book's: options lost X, the ETF made back Y,
  which reads as X - Y, while the dial shows the whole result.
* "Other options: its8instruments": the summary is a flex box, and a flex box drops the spaces
  around the count.
* The bars said "on 1 trades"; a chapter that was opened said "Read" while its own page counted
  the facts read, so the two disagreed.

The headline's figures, worked by hand from test_scope_home_verdict's fixture before the run:

  options              crude -2,400, NIFTY -100, other -20               -2,520
  stocks               Shree Cement +1,300 held 300 days, INFY -100 -100  +1,100
  the whole file       -2,520 + 1,100                                     -1,420

Today's sentence says Shree Cement "made back 1,300 of it", which reads as -2,520 + 1,300 =
-1,220, not the -1,420 the dial shows. The new one names the book's +1,100, so the sentence
adds up to the dial, and still names Shree Cement and what it made.
"""

from __future__ import annotations

import re
from pathlib import Path

from tests.helpers.scope_chapters import TRIPS as FORTY
from tests.helpers.scope_chapters import readable
from tests.helpers.scope_home_verdict import t
from tests.unit.api.test_scope_home_verdict import options, page, stocks, verdict_line

API = Path("services/production/api")
CSS = API / "static" / "css"
HOME = API / "templates" / "scope" / "home.html"
COMPACT_JS = API / "static" / "js" / "header-compact.js"


def rules() -> list[tuple[str, dict[str, str]]]:
    """Every (selector, declarations) in app.css and the page stylesheets, comments dropped."""
    found = []
    for path in [CSS / "app.css", *sorted((CSS / "pages").glob("*.css"))]:
        text = re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8"), flags=re.S)
        for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", text):
            decls = {}
            for decl in body.split(";"):
                if ":" in decl:
                    key, value = decl.split(":", 1)
                    decls[key.strip()] = value.strip()
            for selector in selectors.split(","):
                found.append((" ".join(selector.split()), decls))
    return found


def declared(selector: str) -> dict[str, str]:
    """Every declaration made for exactly this selector, later rules winning."""
    out: dict[str, str] = {}
    for sel, decls in rules():
        if sel == selector:
            out.update(decls)
    return out


# ---------- the headline adds up to the dial ----------


def detail_line(trips) -> str:
    """The held holding's line: under the held part of Where the money went since Scope's first
    page tells one story (26 Dec 2026), no longer under the headline."""
    html = page(trips=trips)
    if 'class="body-small home-money__held"' not in html:
        return ""
    said = html[html.index('class="body-small home-money__held"') :]
    return readable(said[said.index(">") + 1 : said.index("</p>")])


def test_the_headline_names_the_book_when_it_holds_more_than_the_standout():
    # rikk's review of localhost (25 Dec 2026): the headline says the two figures that add up to
    # the dial; the holding that made most of it is a line under it, not a fifth line of headline.
    # Changed by hand (one story, 26 Dec 2026): the headline is the result, -2,520 + 1,100 =
    # -1,420, the dial's centre; the holding is named under the held part it sits in.
    trips = options() + stocks()
    assert verdict_line(trips) == "Your trades lost ₹1,420."
    assert (
        detail_line(trips) == "Shree Cement, held up to 300 days, made ₹1,300. Held past the day ›"
    )


def test_a_book_that_made_more_than_the_options_lost_is_not_said_to_make_it_back():
    # Shree Cement +2,000 held 300 days, TCS +1,000: the book made 3,000, more than the 2,520 the
    # options lost, and Shree Cement made at least half of it, so it is still named.
    trips = options() + [
        t("2025-01-01", 2000, "Shree Cement", is_option=False, held_days=300),
        t("2026-06-01", 1000, "TCS", is_option=False),
    ]
    # Changed by hand (one story): -2,520 + 3,000 = +480; nothing is said to be made back.
    assert verdict_line(trips) == "Your trades made ₹480."
    assert "made back" not in page(trips=trips)
    assert (
        detail_line(trips) == "Shree Cement, held up to 300 days, made ₹2,000. Held past the day ›"
    )


def test_one_holding_that_is_the_whole_book_keeps_its_one_sentence():
    # INFY +700 is the whole book: naming the book too would say the same figure twice.
    # Changed by hand (one story): -2,520 + 700 = -1,820; nothing was held, so no holding's line.
    trips = options() + [t("2026-06-01", 700, "INFY", is_option=False)]
    assert verdict_line(trips) == "Your trades lost ₹1,820."
    assert detail_line(trips) == ""


# ---------- words that run together, and plurals ----------


def test_no_summary_on_the_home_page_is_a_flex_or_grid_box():
    """A flex or grid box drops the white space between its children ("its8instruments")."""
    for selector in (
        ".books-chart__other > summary",  # home's list left (ninth review)
        ".screen:has(> .stage--home) .books-chart__other > summary",  # its pill (tenth review)
    ):
        display = declared(selector).get("display", "")
        assert not re.match(r"^(inline-)?(flex|grid)\b", display), (selector, display)


def test_a_book_bar_with_one_trade_says_one_trade():
    html = page(trips=options() + [t("2026-06-01", 700, "INFY", is_option=False)])
    labels = re.findall(r'aria-label="([^"]*): open the trades behind it"', html)
    assert labels, "the book bars open their trades"
    assert not [label for label in labels if " on 1 trades" in label]
    assert any(label.endswith(" on 1 trade") for label in labels), labels


def test_home_draws_no_chapter_list_and_no_chapter_states():
    """Moved by hand (rikk's sixth review, 26 Dec 2026): home lists no chapters (one structure, the dial's), so it draws
    neither "Open chapter N" nor a chapter's Read or Opened state."""
    html = page(trips=FORTY, opened=frozenset({2}))
    assert "Open chapter" not in html and "home__chapter" not in html
    assert " · Read</span>" not in html and ">Opened<" not in html


# ---------- the book chart says which axis is which ----------


def test_each_axis_under_the_book_chart_says_what_it_measures():
    html = page()
    axes = html[html.index('<div class="books-chart__axes">') :]
    axes = axes[: axes.index("</div>") + 6]
    names = re.findall(r'<p class="books-chart__axis-name">([^<]*)</p>', axes)
    assert names == ["Result", "Win rate and break-even, out of 100"]


# ---------- the first screen: the dial card fits, the header gets out of the way ----------


def test_the_header_gets_shorter_once_the_page_scrolls():
    script = COMPACT_JS.read_text(encoding="utf-8")
    assert "scrollY" in script and "data-compact" in script
    assert "header-compact.js" in HOME.read_text(encoding="utf-8")
    compact = declared(".bottom-nav[data-compact]")
    assert compact.get("height") == "56px", compact
    pinned = declared(".screen:has(> .bottom-nav[data-compact]) > .stage:not(.stage--door)")
    assert pinned.get("top") == "72px", pinned


def test_no_other_section_loads_the_shorter_header():
    """Journal, Rules, Account and Home are not part of this review (rikk, 25 Dec 2026)."""
    templates = API / "templates"
    loads = sorted(
        path.relative_to(templates).as_posix()
        for path in templates.rglob("*.html")
        if "header-compact.js" in path.read_text(encoding="utf-8")
    )
    assert loads == ["scope/home.html"]


def test_the_headline_and_its_label_have_their_own_room():
    html = page()
    # Changed by hand (one story): the label goes on to count the trades and the days.
    assert '<p class="label home__eyebrow">Counted from your file: ' in html
    assert '<h1 class="title fact__title home__verdict">' in html
    assert declared(".home__eyebrow").get("margin-top"), "space above the label"
    assert declared(".home__verdict").get("font-size"), "the headline sized for the home page"


# ---------- found on localhost, 1536 x 703: the card capped, but the dial did not give way ----------


def test_on_a_short_laptop_screen_the_card_drops_the_lockup_the_header_already_shows():
    text = re.sub(r"/\*.*?\*/", "", (CSS / "app.css").read_text(encoding="utf-8"), flags=re.S)
    block = re.search(
        r"@media \(min-width: 1024px\) and \(max-height: 820px\) \{(.*?)\n\}", text, flags=re.S
    )
    assert block, "a rule for laptop screens under 820px tall"
    assert re.search(
        r"\.screen:has\(> \.stage:not\(\.stage--door\)\) > \.stage > \.stage__bar \{ display: none; \}",
        block.group(1),
    )


def test_the_headline_is_a_sentence_on_a_phone_not_a_poster():
    # 5 lines at 40px on a 390px phone took most of a screen; 28px reads it in 4.
    assert declared(".home__verdict").get("font-size") in ("28px", "clamp(24px, 2vw, 28px)")
    text = re.sub(r"/\*.*?\*/", "", (CSS / "app.css").read_text(encoding="utf-8"), flags=re.S)
    outside_media = re.sub(r"@media[^{]*\{(?:[^{}]*\{[^{}]*\})*[^{}]*\}", "", text)
    assert re.search(r"\.home__verdict \{ font-size: 28px; line-height: 34px; \}", outside_media)


# ---------- rikk's review of localhost, 25 Dec 2026: one story, the dial at full size ----------
# "dial looks small even before scroll, when we scroll it becomes little bigger // do we need start
# here with scope dial? ... right side feels too verbose, no hook, flow doesn't have proper story."


def test_the_dial_is_sized_from_the_screen_so_it_fits_whole():
    dial = declared(".screen:has(> .stage:not(.stage--door)) .stage__dial .scope.scope--desktop")
    assert "100vh" in dial.get("width", ""), dial
    # Moved by hand (rikk's tenth review, 26 Dec 2026): 608px under 1440px wide, 688px from there
    # (test_on_a_wide_screen_every_report_page_gives_the_dial_more_room); declared() reads the last.
    assert "688px" in dial.get("width", ""), "never larger than the wide screen's full size"
    laptop = (CSS / "app.css").read_text(encoding="utf-8")
    assert "min(100%, 608px, calc((100vh - 219px) * 720 / 560))" in laptop


def test_the_dial_keeps_one_size_while_the_page_scrolls():
    """Only the card's place moves with the shorter header; nothing resizes on scroll."""
    pinned = declared(".screen:has(> .bottom-nav[data-compact]) > .stage:not(.stage--door)")
    assert set(pinned) == {"top"}, pinned


def test_on_a_laptop_home_folds_the_filter_into_one_line():
    assert declared(".screen:has(> .stage--home) .report-filter__phone").get("display") == "block"
    assert declared(".screen:has(> .stage--home) .report-filter__desk").get("display") == "none"


def test_on_home_the_broker_line_is_slim():
    chip = declared(".screen:has(> .stage--home) .account-chip")
    assert chip.get("border") == "0" and chip.get("padding") == "0", chip


def test_the_charges_basis_is_one_compact_unit_on_home():
    """Five lines 40px apart sat above the headline; the same words, tight, and the two taps on one
    line. Home only: gross-line is every page's class."""
    lines = declared(".screen:has(> .stage--home) .home-charges__panel > .gross-line")
    assert lines.get("margin") == "var(--space-1) 0", lines
    for tap in (".charges-tap", ".charges-tap__change"):
        inline = declared(f".screen:has(> .stage--home) .home-charges__panel > {tap}")
        assert inline.get("display") == "inline-block", (tap, inline)


def test_the_filter_and_the_broker_share_one_line_on_home():
    # Review round 2: two rows of chrome kept the hook below a 647px screen; one row frees ~40px.
    for part in (".report-filter", ".account-chip"):
        rule = declared(f".screen:has(> .stage--home) {part}")
        assert rule.get("display") == "inline-block", (part, rule)
        assert rule.get("vertical-align") == "middle", (part, rule)


# ---------- rikk's second review of localhost, 25 Dec 2026: a hook, a dropdown, fewer axes ----------


def test_the_filter_opens_as_a_dropdown_panel():
    bar = (API / "templates" / "scope" / "_filter_bar.html").read_text(encoding="utf-8")
    assert '<div class="report-filter__panel">' in bar, "the choices sit in one panel"
    panel = declared(".screen:has(> .stage--home) .report-filter__panel")
    assert panel.get("position") == "absolute" and "overflow" in panel, panel
    script = (API / "static" / "js" / "filter-dropdown.js").read_text(encoding="utf-8")
    assert "Escape" in script and 'removeAttribute("open")' in script
    assert "filter-dropdown.js" in HOME.read_text(encoding="utf-8")


def test_home_leaves_out_the_axes_every_row_already_labels():
    """Each book's row prints its result and its win rate against break-even, so the two shared
    axes under the chart add a second scale to read and nothing else (the dataviz review)."""
    assert declared(".screen:has(> .stage--home) .books-chart__axes").get("display") == "none"


# ---------- review round 1 on localhost (1536 x 647, rikk's file): the hook below the fold ----------


def test_the_charges_caveats_are_quieter_than_the_charges_line():
    """The first line says the charges; the lines after it are its caveats, smaller and muted, so
    the headline and Start here reach the first screen."""
    caveats = declared(
        ".screen:has(> .stage--home) .home-charges__panel > .gross-line + .gross-line"
    )
    assert caveats.get("font-size") == "12px" and caveats.get("color") == "var(--color-muted)", (
        caveats
    )


def test_counted_from_your_file_is_a_quiet_line_not_an_all_caps_label():
    eyebrow = declared(".home__eyebrow")
    assert eyebrow.get("text-transform") == "none" and "13px" in eyebrow.get("font", ""), eyebrow


def test_the_dropdown_rows_are_tighter_for_a_mouse_than_a_finger():
    text = re.sub(r"/\*.*?\*/", "", (CSS / "app.css").read_text(encoding="utf-8"), flags=re.S)
    block = re.search(r"@media \(pointer: fine\) \{(.*?)\n\}", text, flags=re.S)
    assert (
        block
        and ".report-filter__panel .report-filter__choice { min-height: 32px;" in block.group(1)
    )


def test_your_books_and_four_chapters_are_section_headings():
    heading = declared(".screen:has(> .stage--home) .home__heading")
    assert "18px" in heading.get("font", "") and heading.get("text-transform") == "none", heading


def test_review_round_2_brings_the_hook_up():
    """The headline at 28px on a laptop and less room above its label: with the filter and broker on
    one line, the hook and its button reach a 647px screen."""
    assert declared(".home__verdict").get("font-size") == "clamp(24px, 2vw, 28px)"
    assert (
        declared(".screen:has(> .stage--home) .home__eyebrow").get("margin-top") == "var(--space-3)"
    )


def test_the_headline_breaks_into_even_lines():
    """Review round 2: at 28px the headline left "it." alone on its third line."""
    assert declared(".home__verdict").get("text-wrap") == "balance"


# ---------- review round 3 (phone at 390px, rikk's file) ----------


def test_the_dropdown_panel_is_as_wide_as_the_screen_allows_not_the_pill():
    """Round 2 made the filter an inline block as wide as its pill; a panel at 100% of that was
    128px on a phone, wrapping every book."""
    width = declared(".screen:has(> .stage--home) .report-filter__panel").get("width", "")
    assert width == "min(440px, calc(100vw - 32px))", width


def test_home_says_your_books_once():
    """ "Your books" heads the section; the chart's own "Each book on one scale" under it said the
    section twice (its key already says every book is on one rupee scale)."""
    assert declared(".screen:has(> .stage--home) .books-chart__title").get("display") == "none"


# ---------- rikk's third review: the books as one compact row each ----------


def test_on_home_each_book_is_one_compact_row():
    """Name, bar and result on one line on a shared zero, then its trades and win rate small under
    it; the two-mark track goes, its sentence says the same."""
    row = declared(".screen:has(> .stage--home) .books-chart__row")
    assert row.get("display") == "grid" and "grid-template-areas" in row, row
    assert declared(".screen:has(> .stage--home) .books-chart__head").get("display") == "contents"
    assert declared(".screen:has(> .stage--home) .books-chart__rate").get("display") == "none"


def test_home_drops_the_key_that_describes_the_marks_it_no_longer_draws():
    """The key says "the solid mark is the win rate and the dashed mark the break-even rate"; home
    hides those marks (each row says both in words), so a key describing them would be untrue."""
    assert declared(".screen:has(> .stage--home) .books-chart__key").get("display") == "none"


def test_the_dropdown_script_closes_every_fold_on_home():
    """The charges fold closes on Escape or a click outside, as the filter does."""
    script = (API / "static" / "js" / "filter-dropdown.js").read_text(encoding="utf-8")
    assert ".report-filter__phone, .home-charges" in script


# ---------- rikk's eighth review (26 Dec 2026): filter, charges and broker on one line ----------


def test_home_puts_the_filter_the_charges_and_the_broker_on_one_line():
    body = declared(".screen:has(> .stage--home) .screen__body")
    assert body.get("display") == "flex" and body.get("flex-wrap") == "wrap", body
    orders = [
        declared(f".screen:has(> .stage--home) .screen__body > {part}").get("order")
        for part in (".report-filter", ".home-charges", ".account-chip")
    ]
    assert orders == ["-3", "-2", "-1"], orders


def test_the_broker_on_home_is_its_icon_and_manage():
    """ "Dhan · From your file of 25 Dec 2026" leaves the line: a screen reader still hears both,
    and the Manage menu lists each account with its state."""
    # The row's own name and plain state only: the Manage menu's rows keep theirs, and a state
    # that is a link (Renew) stays a link.
    for part in ("> .account-chip__who", "> span.account-chip__state"):
        hidden = declared(f".screen:has(> .stage--home) .account-chip__row {part}")
        assert hidden.get("clip") == "rect(0 0 0 0)" and hidden.get("position") == "absolute", part


def test_the_manage_menu_opens_as_a_panel_on_home():
    chip = (API / "templates" / "_account_chip.html").read_text(encoding="utf-8")
    assert '<div class="account-chip__menu">' in chip
    panel = declared(".screen:has(> .stage--home) .account-chip__menu")
    assert panel.get("position") == "absolute", panel


# ---------- rikk's ninth review (26 Dec 2026): the books said once, and what made them ----------


def test_home_has_no_second_list_of_the_books():
    """ "Each book as a list" repeated the chart's books, results and trades on home."""
    html = page()
    assert '<details class="home__list"' not in html and "Each book as a list" not in html


def test_a_book_row_says_how_many_of_its_trades_were_held_past_the_day():
    """Stocks and ETFs was green beside a same-day win rate under break-even: its same-day trades
    lost, its held positions made it. The row says what the result is made of."""
    from decimal import Decimal

    from services.production.api import charts

    def meta(held):
        row = charts.BookBar(
            "Stocks and ETFs", Decimal(1200), 12, None, None, None, None, "thin", held=held
        )
        html = charts._books_row(row, lambda v: 0.0, 0.0)
        return readable(html[html.index('<p class="books-chart__meta">') :].split("</p>", 1)[0])

    assert meta(5) == "12 trades · 5 held past the day"
    assert meta(1) == "12 trades · 1 held past the day"
    assert meta(0) == "12 trades" and meta(None) == "12 trades"


def test_home_leaves_the_win_rate_to_the_wins_and_losses_part():
    """A book's win rate is over its same-day trades, its result over all of them; on home the
    dial's Wins and losses part says the rate, labelled, so the book row does not."""
    assert declared(".screen:has(> .stage--home) .books-chart__rate-line").get("display") == "none"


def test_on_a_laptop_a_book_rows_trades_line_spans_the_row():
    """With the rate line gone from home, the trades and held count take the whole line under the
    bar, so "5 held past the day" does not wrap inside the name's column."""
    css = (CSS / "pages" / "books-chart.css").read_text(encoding="utf-8")
    laptop = css[css.index("@media (min-width: 1024px)") :]
    assert '"name bar result" "meta meta meta"' in laptop, laptop[:300]


# ---------- rikk's tenth review (26 Dec 2026): Other options opens as a dropdown, as the filter does ----------


def test_other_options_opens_as_a_scrolling_panel_on_home():
    """Opened in place, its rows pushed the report links down the page; on home it opens over
    them, as the filter and the charges do, and scrolls when the instruments are many."""
    chart = (API / "templates" / "scope" / "_books_chart.html").read_text(encoding="utf-8")
    assert '<div class="books-chart__other-panel">' in chart
    panel = declared(".screen:has(> .stage--home) .books-chart__other-panel")
    assert panel.get("position") == "absolute" and panel.get("overflow") == "auto", panel
    assert "max-height" in panel, panel
    fold = declared(".screen:has(> .stage--home) .books-chart__other")
    assert fold.get("position") == "relative", fold


def test_other_options_is_a_pill_like_the_filter_on_home():
    pill = declared(".screen:has(> .stage--home) .books-chart__other > summary")
    assert pill.get("border-radius") == "999px" and pill.get("display") == "inline-block", pill


def test_other_options_closes_on_escape_and_a_click_outside():
    js = (API / "static" / "js" / "filter-dropdown.js").read_text(encoding="utf-8")
    assert ".books-chart__other" in js


def test_a_book_row_names_its_worst_day_and_opens_it():
    """The line under each bar ends on the day the book lost most, the day a trader remembers,
    opening that day (the words of home's old list: "Worst day: 05 Jan 2026, −₹500")."""
    from decimal import Decimal

    from services.production.api import charts

    row = charts.BookBar(
        "Crude options",
        Decimal(-2400),
        20,
        None,
        None,
        None,
        None,
        "thin",
        held=3,
        worst_day="2026-01-05",
        worst_net=Decimal(-500),
    )
    html = charts._books_row(row, lambda v: 0.0, 0.0)
    meta = html[html.index('<p class="books-chart__meta">') :].split("</p>", 1)[0]
    assert readable(meta) == "20 trades · 3 held past the day · Worst day: 05 Jan 2026, −₹500"
    assert 'href="/mirror/day/2026-01-05"' in meta
    never = charts.BookBar("Crude options", Decimal(100), 2, None, None, None, None, "thin")
    html = charts._books_row(never, lambda v: 0.0, 0.0)
    assert "Worst day" not in html


def test_on_a_laptop_the_worst_day_sits_under_the_result():
    css = (CSS / "pages" / "books-chart.css").read_text(encoding="utf-8")
    laptop = css[css.index("@media (min-width: 1024px)") :]
    assert ".screen:has(> .stage--home) .books-chart__worst { float: right; }" in laptop


def test_a_worst_day_opens_the_day_by_its_date_not_by_its_amount():
    """A day page holds every book's trades that day, so a pooled book's worst-day amount can
    differ from its day page's total when another book traded that day too. The date opens the
    day, as home's old list did, and the amount is not a link to "the trades behind it"."""
    from decimal import Decimal

    from services.production.api import charts

    row = charts.BookBar(
        "Other options",
        Decimal(-500),
        5,
        None,
        None,
        None,
        None,
        "pooled",
        worst_day="2026-05-01",
        worst_net=Decimal(-10),
    )
    html = charts._books_row(row, lambda v: 0.0, 0.0)
    worst = html[html.index('<span class="books-chart__worst">') :].split("</p>", 1)[0]
    assert '<a class="figure-link" href="/mirror/day/2026-05-01">01 May 2026</a>' in worst, worst
    assert "open the trades behind it" not in worst, worst


# ---------- rikk's tenth review (26 Dec 2026): a bigger dial where the screen has room ----------


def _wide_blocks(css: str) -> list[str]:
    return re.findall(r"@media \(min-width: 1440px\)[^{]*\{(.*?)\n\}", css, re.DOTALL)


def test_on_a_wide_screen_every_report_page_gives_the_dial_more_room():
    """At 1440px and wider, 92px of empty margin sat each side of a 640px dial column. The
    column and the dial grow on every report page alike, so the dial keeps its size from home
    into a chapter; the height bound still keeps the whole card on the screen."""
    blocks = _wide_blocks((CSS / "app.css").read_text(encoding="utf-8"))
    said = "\n".join(blocks)
    assert "minmax(0, 1fr) minmax(0, 720px) minmax(0, 600px) minmax(0, 1fr)" in said, said
    assert "min(100%, 688px, calc((100vh - 219px) * 720 / 560))" in said, said
    assert "min(100%, 688px, calc((100vh - 172px) * 720 / 560))" in said, said
    for block in blocks:
        for selector in re.findall(r"^\s*([^{}\n]+?)\s*\{", block, re.MULTILINE):
            assert selector.startswith(".screen:has(> .stage:not(.stage--door))"), selector


def test_on_a_phone_the_worst_day_is_a_line_of_its_own():
    """At 390px the worst day broke after its date, leaving its amount alone on the next line."""
    worst = declared(".screen:has(> .stage--home) .books-chart__worst")
    assert worst.get("white-space") == "nowrap", worst
    css = (CSS / "pages" / "books-chart.css").read_text(encoding="utf-8")
    phone = css[: css.index("@media (min-width: 1024px)")]
    assert (
        ".screen:has(> .stage--home) .books-chart__worst { display: block; white-space: nowrap; }"
        in phone
    )
    assert ".screen:has(> .stage--home) .books-chart__sep { display: none; }" in phone
