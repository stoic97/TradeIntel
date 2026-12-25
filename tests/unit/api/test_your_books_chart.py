"""TICKET-1223: "Your books" on Scope home is one chart.

A result bar per book on one rupee scale, its trades, and its win rate marked beside its
break-even on one rate scale. A book under the minimum is hatched and says so. "Other options"
opens into its instruments in a <details>. Every bar and every figure opens its trades. Nothing
new is worked out: every figure is the one home's list and the wins-and-losses page print.

Made-up record, worked out before any run (dates are weekdays; the names are the repo's own
instruments and every figure is invented):

* NIFTY options: 40 round trips in January and February 2024, and 24 in October and November
  2023: 64 trades. 2024 has 40 trades (a rate), 2023 has 24 (under the minimum of 30).
* BANKNIFTY options: 24 round trips in January and February 2024: a named book (20 or more) with
  too few for a rate.
* Crude options 3 trades and WIDGETOIL options 2 trades, in November 2023: each under 20, so
  both are pooled into "Other options" (5 trades).
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlencode

from tests.helpers.read_again import HEADER, send, words

ROOT = Path(__file__).resolve().parents[3]
PAGES_CSS = ROOT / "services" / "production" / "api" / "static" / "css" / "pages"
APP_CSS = ROOT / "services" / "production" / "api" / "static" / "css" / "app.css"
W = 358  # the chart's drawing width, the same the wins-and-losses bar uses


def _weekdays(start: str, n: int) -> list[str]:
    day, out = date.fromisoformat(start), []
    while len(out) < n:
        if day.weekday() < 5:
            out.append(day.isoformat())
        day += timedelta(days=1)
    return out


def _option(day, time, name, expiry, side, value, lot, exchange="NSE", segment="Derivative"):
    return (
        f"{day},{time},{name} {expiry} 20000 CALL,{side},INTRADAY,{exchange},{segment},{lot},"
        f"{value / lot:.2f},{value:.2f},Traded"
    )


def _oil(name, day, time, side, price):
    return (
        f"{day},{time},{name} 19 DEC 5000 CALL,{side},INTRADAY,MCX,Commodity,100,{price}.00,"
        f"{price * 100:.2f},Traded"
    )


def _record() -> bytes:
    rows = [HEADER]
    for name, expiry, start, n, lot in (
        ("NIFTY", "29 FEB", "2024-01-01", 40, 50),
        ("NIFTY", "30 NOV", "2023-10-02", 24, 50),
        ("BANKNIFTY", "28 FEB", "2024-01-01", 24, 15),
    ):
        for i, day in enumerate(_weekdays(start, n)):
            sold = 5100 if i % 3 else 4940
            rows.append(_option(day, "09:30:00", name, expiry, "BUY", 5000, lot))
            rows.append(_option(day, "09:40:00", name, expiry, "SELL", sold, lot))
    for name, days in (
        ("WIDGETOIL", ["2023-11-03", "2023-11-06"]),
        ("CRUDEOIL", ["2023-11-07", "2023-11-08", "2023-11-09"]),
    ):
        for i, day in enumerate(days):
            rows.append(_oil(name, day, "11:00:00", "BUY", 10))
            rows.append(_oil(name, day, "11:30:00", "SELL", 9 if i == 1 else 12))
    return ("\n".join(rows) + "\n").encode()


def _choose(client, period="all", book=""):
    return client.get(
        "/mirror/filter?" + urlencode({"period": period, "book": book, "next": "/mirror"}),
        follow_redirects=False,
    )


def _home(client, period="all") -> str:
    _choose(client, period)
    return client.get("/mirror").text


# ---------- reading the chart the way a trader's page is read ----------


def _section(page: str) -> str:
    found = re.search(r'<section class="books-chart".*?</section>', page, re.DOTALL)
    assert found, "home has no chart section (class books-chart) under Your books"
    return found.group(0)


def _text(block: str, cls: str) -> str:
    found = re.search(
        rf'class="[^"]*\b{cls}\b[^"]*"[^>]*>(.*?)</(?:span|p|a|div)>', block, re.DOTALL
    )
    assert found, f"no {cls} in {block[:300]}"
    return words(found.group(1))


def _rows(page: str) -> dict[str, dict]:
    """Every row of the chart by name, the instruments of "Other options" too."""
    out = {}
    for m in re.finditer(
        r'<li class="books-chart__row" data-book="([^"]+)" data-state="([^"]+)">(.*?)</li>',
        _section(page),
        re.DOTALL,
    ):
        name, state, body = m.groups()
        out[name] = {"state": state, "html": body}
    assert out, "the chart has no rows"
    return out


def _list_line(page: str, name: str) -> tuple[str, str]:
    """What home's own list prints for a book: its result and its trades."""
    # The Scope home review (rikk, 26 Dec 2026): the books' section now ends at the full report's
    # line, where the chapters' heading was.
    line = words(page.split("home__books", 1)[1].split('class="body home__report"', 1)[0])
    found = re.search(rf"(?<![A-Z]){re.escape(name)} ([+−-]?₹[\d,]+) ([\d,]+) trades?\.", line)
    assert found, (name, line)
    return found.group(1), found.group(2)


# ---------- 1. one chart, one scale each ----------


def test_home_draws_your_books_as_one_chart(client):
    send(client, _record())
    page = _home(client)
    assert page.count('class="books-chart"') == 1
    rows = _rows(page)
    assert {
        n: r["state"] for n, r in rows.items() if n in ("NIFTY options", "BANKNIFTY options")
    } == {
        "NIFTY options": "counted",
        "BANKNIFTY options": "thin",
    }
    assert "Other options" in rows and rows["Other options"]["state"] == "pooled"


def _x(block: str, cls: str, attr: str) -> float:
    found = re.search(rf'<(?:line|rect)[^>]*class="[^"]*\b{cls}\b[^"]*"[^>]*>', block)
    assert found, f"no {cls} drawn in {block[:400]}"
    value = re.search(rf'{attr}="([\d.\-]+)"', found.group(0))
    assert value, found.group(0)
    return float(value.group(1))


def test_one_rupee_scale_for_every_book(client):
    send(client, _record())
    rows = _rows(_home(client))
    zero = {_x(r["html"], "books-chart__zero", "x1") for r in rows.values()}
    assert len(zero) == 1, zero  # one zero line, in the same place for every book
    nifty, bank = rows["NIFTY options"], rows["BANKNIFTY options"]
    nets = {}
    for name, row in (("NIFTY options", nifty), ("BANKNIFTY options", bank)):
        nets[name] = Decimal(
            re.sub(r"[^\d.]", "", words(_text(row["html"], "books-chart__result")))
        )
    wide = {
        n: _x(r["html"], "books-chart__fill", "width")
        for n, r in (("NIFTY options", nifty), ("BANKNIFTY options", bank))
    }
    # a bar's length is its rupees on the one scale, so the ratio of lengths is the ratio of rupees
    assert (
        abs(
            wide["NIFTY options"] / wide["BANKNIFTY options"]
            - float(nets["NIFTY options"] / nets["BANKNIFTY options"])
        )
        < 0.02
    )


def test_one_rate_scale_for_every_book(client):
    send(client, _record())
    page = _home(client, "2024")
    rows = _rows(page)
    rate_book = rows["NIFTY options"]
    win = _x(rate_book["html"], "books-chart__win", "x1")
    need = _x(rate_book["html"], "books-chart__need", "x1")
    shown = re.search(r"(\d+(?:\.\d)?) of 100", _text(rate_book["html"], "books-chart__rate-text"))
    assert shown
    assert abs(win / W * 100 - float(shown.group(1))) < 1.0, (win, shown.group(1))
    assert need != win


# ---------- 2. every figure is the one home and the wins page print ----------


def test_every_figure_equals_what_home_prints_for_the_same_book_and_period(client):
    send(client, _record())
    for period in ("all", "2023", "2024"):
        page = _home(client, period)
        rows = _rows(page)
        for name, row in rows.items():
            if row["state"] == "instrument":
                continue
            result, trades = _list_line(page, name)
            assert _text(row["html"], "books-chart__result") == result, (period, name)
            assert _text(row["html"], "books-chart__trades").split()[0] == trades, (period, name)


def test_the_win_rate_and_break_even_are_the_ones_the_wins_and_losses_page_prints(client):
    send(client, _record())
    for period in ("all", "2024"):
        page = _home(client, period)
        wins = words(client.get("/mirror/fact/math").text)
        counted = {n: r for n, r in _rows(page).items() if r["state"] == "counted"}
        assert counted, period
        for name, row in counted.items():
            printed = re.search(
                rf"{re.escape(name)} (\d+(?:\.\d)? of 100) · needs (\d+(?:\.\d)? of 100)", wins
            )
            assert printed, (name, period)
            drawn = _text(row["html"], "books-chart__rate-text")
            assert printed.group(1) in drawn and printed.group(2) in drawn, (
                drawn,
                printed.groups(),
            )


def test_the_figures_are_also_a_text_table_nothing_in_it_focusable(client):
    send(client, _record())
    section = _section(_home(client))
    table = re.search(r'<div class="visually-hidden">\s*(<table.*?</table>)', section, re.DOTALL)
    assert table, "the chart's figures are not a visually hidden text table"
    assert "<a " not in table.group(1) and "tabindex" not in table.group(1)
    said = words(table.group(1))
    assert "NIFTY options" in said and "BANKNIFTY options" in said and "Other options" in said


# ---------- 3. colour is for rupees; the sign is also in the shape ----------


def test_colour_belongs_to_rupees_alone(client):
    send(client, _record())
    rows = _rows(_home(client, "2024"))
    for name, row in rows.items():
        for cls in ("books-chart__trades", "books-chart__rate-text"):
            if cls in row["html"]:
                block = re.search(
                    rf'class="[^"]*{cls}[^"]*".*?</(?:p|span|div)>', row["html"], re.DOTALL
                ).group(0)
                assert not re.search(r"num--(gain|loss)|--gain|--loss", block), (name, cls)
        for cls in ("books-chart__win", "books-chart__need"):
            for line in re.findall(rf"<line[^>]*{cls}[^>]*>", row["html"]):
                assert not re.search(r"gain|loss", line), (name, line)


def test_a_gain_is_right_of_the_zero_line_a_loss_left_and_both_carry_the_minus_sign(client):
    send(client, _record())
    rows = _rows(_home(client, "2024"))
    for name, row in rows.items():
        if row["state"] != "counted":
            continue
        zero = _x(row["html"], "books-chart__zero", "x1")
        left = _x(row["html"], "books-chart__fill", "x")
        wide = _x(row["html"], "books-chart__fill", "width")
        result = _text(row["html"], "books-chart__result")
        if result.startswith("−"):
            assert abs(left + wide - zero) < 0.2, name
        else:
            assert result.startswith("+") and abs(left - zero) < 0.2, name


# ---------- 4. under the minimum: hatched, says so, never coloured ----------


def test_a_book_under_the_minimum_is_hatched_says_so_and_is_never_coloured(client):
    send(client, _record())
    page = _home(client, "all")
    thin = _rows(page)["BANKNIFTY options"]
    assert thin["state"] == "thin"
    fill = re.search(r'<rect[^>]*class="[^"]*books-chart__fill[^"]*"[^>]*>', thin["html"])
    assert fill and "chart__hatch" in fill.group(0), thin["html"][:500]
    assert not re.search(r"gain|loss", fill.group(0)), fill.group(0)
    said = words(thin["html"])
    assert re.search(r"under 30|of 30", said), said
    assert "books-chart__win" not in thin["html"], "a book under the minimum draws no rate"


def test_a_year_under_the_minimum_redraws_the_book_hatched(client):
    send(client, _record())
    assert _rows(_home(client, "2024"))["NIFTY options"]["state"] == "counted"
    assert _rows(_home(client, "2023"))["NIFTY options"]["state"] == "thin"
    assert _rows(_home(client, "all"))["NIFTY options"]["state"] == "counted"


# ---------- 5. Other options opens into its instruments, with no script ----------


def test_other_options_opens_into_its_instruments_in_a_details(client):
    send(client, _record())
    page = _home(client)
    section = _section(page)
    found = re.search(r"<details[^>]*>(.*?)</details>", section, re.DOTALL)
    assert found, "Other options has no <details>"
    inside = found.group(1)
    assert "<script" not in section
    for name in ("Crude options", "WIDGETOIL options"):
        row = re.search(
            rf'<li class="books-chart__row" data-book="{name}" data-state="instrument">(.*?)</li>',
            inside,
            re.DOTALL,
        )
        assert row, (name, inside[:600])
        said = words(row.group(1))
        assert re.search(r"[+−-]₹[\d,]+", said), said  # its result
        assert re.search(r"\b[1-9]\d* trades?\b", said), said  # its trades
        assert re.search(r"\b\d+ of 30\b", said), said  # against the minimum for a rate
    assert "BANKNIFTY" not in inside and "NIFTY options" not in inside


def test_the_instruments_add_up_to_the_other_options_row(client):
    send(client, _record())
    page = _home(client)
    rows = _rows(page)

    def rupees(text: str) -> int:
        n = int(re.sub(r"[^\d]", "", text))
        return -n if text.startswith("−") else n

    parts = sum(
        rupees(_text(r["html"], "books-chart__result"))
        for r in rows.values()
        if r["state"] == "instrument"
    )
    assert parts == rupees(_text(rows["Other options"]["html"], "books-chart__result"))


# ---------- 6. every bar and every figure opens its trades ----------


def test_every_bar_and_figure_opens_its_trades(client):
    send(client, _record())
    page = _home(client)
    for name, row in _rows(page).items():
        hrefs = re.findall(r'href="([^"]*/trades[^"]*)"', row["html"])
        assert len(hrefs) >= 3, (name, hrefs)  # the bar, the result, the trades
        assert len(set(hrefs)) == 1, (name, hrefs)
        opened = client.get(hrefs[0].replace("&amp;", "&"))
        assert opened.status_code == 200, (name, hrefs[0])


# ---------- 7. no verdict words, nothing estimated ----------


def test_the_chart_says_nothing_of_keeping_dropping_best_worst_or_cost(client):
    send(client, _record())
    said = words(_section(_home(client))).lower()
    for banned in ("keep", "drop", "best", "worst", "cost", "should", "bleed", "carries"):
        assert not re.search(rf"\b{banned}", said), banned


# ---------- 8. the year choice is the one home already has ----------


def test_the_year_is_chosen_on_the_bar_home_already_has_not_a_new_control(client):
    send(client, _record())
    page = _home(client)
    assert "report-filter__choice" in page
    section = _section(page)
    assert not re.search(r"<(form|select|input|button)\b", section), "the chart built a control"


# ---------- 9. styles: a page file, never the end of app.css ----------


def test_the_chart_is_styled_in_its_own_page_file():
    found = sorted(p for p in PAGES_CSS.glob("*.css") if "books-chart__row" in p.read_text("utf-8"))
    assert found, "no file under static/css/pages/ styles the chart"
    assert "books-chart" not in APP_CSS.read_text(encoding="utf-8")


# ---------- 10. the drawer, with made-up rows ----------


def _drawer():
    from services.production.api import charts

    for name in ("BookBar", "books_scale", "books_chart"):
        assert hasattr(charts, name), f"charts.py has no {name}"
    return charts


def _bars(charts):
    return [
        charts.BookBar(
            "Alpha options",
            Decimal(2000),
            40,
            "/t?a",
            Decimal("60"),
            Decimal("40"),
            None,
            "counted",
        ),
        charts.BookBar(
            "Beta options",
            Decimal(-1000),
            35,
            "/t?b",
            Decimal("30"),
            Decimal("55"),
            None,
            "counted",
        ),
        charts.BookBar(
            "Gamma options",
            Decimal(500),
            22,
            "/t?c",
            None,
            None,
            "22 of 30 trades a win rate needs",
            "thin",
        ),
    ]


def test_the_drawer_puts_every_bar_on_one_rupee_scale_and_every_rate_on_one_rate_scale():
    charts = _drawer()
    bars = _bars(charts)
    html = str(charts.books_chart(bars, charts.books_scale(b.net for b in bars), label="Books"))
    rows = re.findall(r'<li class="books-chart__row".*?</li>', html, re.DOTALL)
    assert len(rows) == 3
    zero = {_x(r, "books-chart__zero", "x1") for r in rows}
    assert len(zero) == 1
    widths = [_x(r, "books-chart__fill", "width") for r in rows]
    assert abs(widths[0] / widths[1] - 2.0) < 0.02 and abs(widths[0] / widths[2] - 4.0) < 0.02
    z = zero.pop()
    assert abs(_x(rows[1], "books-chart__fill", "x") + widths[1] - z) < 0.2  # a loss sits left
    assert abs(_x(rows[0], "books-chart__fill", "x") - z) < 0.2  # a gain sits right
    assert abs(_x(rows[0], "books-chart__win", "x1") - 0.6 * W) < 0.5
    assert abs(_x(rows[0], "books-chart__need", "x1") - 0.4 * W) < 0.5
    assert abs(_x(rows[1], "books-chart__win", "x1") - 0.3 * W) < 0.5
    assert "books-chart__win" not in rows[2]


def test_the_drawer_colours_rupees_only_and_hatches_a_thin_book():
    charts = _drawer()
    bars = _bars(charts)
    html = str(charts.books_chart(bars, charts.books_scale(b.net for b in bars), label="Books"))
    rows = re.findall(r'<li class="books-chart__row".*?</li>', html, re.DOTALL)
    assert "books-chart__fill--gain" in rows[0] and "books-chart__fill--loss" in rows[1]
    # TICKET-1344 (rikk's ruling of 19 Dec 2026): a thin book's bar stays hatched and uncoloured,
    # and its rupee figure takes its sign's colour like every other.
    thin_fill = re.search(r"<rect[^>]*books-chart__fill[^>]*>", rows[2]).group(0)
    assert "chart__hatch" in thin_fill and "--gain" not in thin_fill and "--loss" not in thin_fill
    assert re.search(r'books-chart__result num num--(gain|loss)"', rows[2]), rows[2][:300]
    assert "22 of 30 trades a win rate needs" in rows[2]
    for row in rows:
        trades = re.search(r'class="books-chart__trades".*?</(?:span|p|a)>', row, re.DOTALL).group(
            0
        )
        assert "num--" not in trades


def test_the_drawer_carries_its_figures_as_a_hidden_plain_text_table():
    charts = _drawer()
    bars = _bars(charts)
    html = str(charts.books_chart(bars, charts.books_scale(b.net for b in bars), label="Books"))
    table = re.search(r'<div class="visually-hidden">\s*(<table.*?</table>)', html, re.DOTALL)
    assert table and "<a " not in table.group(1) and "tabindex" not in table.group(1)
    assert "+₹2,000" in table.group(1) and "−₹1,000" in table.group(1)


def test_the_drawers_block_is_the_last_in_charts_py():
    source = (ROOT / "services" / "production" / "api" / "charts.py").read_text(encoding="utf-8")
    block = source.rfind("# ---------- books as one chart")
    assert block > 0, "no block 'books as one chart' in charts.py"
    assert "# ----------" not in source[block + 10 :], "another block follows it"


# ---------- 11. the list is folded under the chart ----------


def _your_books(page: str) -> str:
    """Home from the "Your books" heading to the next one."""
    return page.split("Your books", 1)[1].split('class="body home__report"', 1)[0]


def test_the_chart_leads_and_the_list_is_a_closed_fold_right_after_it(client):
    send(client, _record())
    block = _your_books(_home(client))
    chart_at = block.index('<section class="books-chart"')
    fold = re.search(
        r'<details class="home__list"([^>]*)>\s*<summary[^>]*>(.*?)</summary>', block, re.DOTALL
    )
    assert fold, "the list is not in a <details class=home__list>"
    assert chart_at < fold.start() < block.index('<ul class="home__books">')
    assert "open" not in fold.group(1).split(), "the fold is open"
    assert words(fold.group(2)) == "Each book as a list"
    between = block[block.index("</section>", chart_at) + len("</section>") : fold.start()]
    assert not between.strip(), between  # right after the chart, nothing between
    assert "<script" not in block


def test_every_row_and_line_the_list_had_is_still_in_the_fold(client):
    send(client, _record())
    block = _your_books(_home(client))
    found = re.search(r'<details class="home__list".*?</details>', block, re.DOTALL)
    assert found, "the list is not in a <details class=home__list>"
    fold = found.group(0)
    said = words(fold)
    for book in ("BANKNIFTY options", "NIFTY options", "Other options"):
        assert re.search(rf"(?<![A-Z]){book} [+−-]?₹[\d,]+ [\d,]+ trades\.", said), (book, said)
    assert said.count("Worst day:") == 3 and said.count("By year:") == 2
    assert fold.count('<li class="home__book">') == 3
