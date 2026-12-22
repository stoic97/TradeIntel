"""TICKET-1271: every broker on step 1 has its own mark, taken from its own website, with the
page and date it came from written down; or, where the broker publishes none Scope could use,
a letter mark that the same document names.

Gate 1: a logo file for each broker (or the documented letter mark). Gate 2: the document has a
line for every file, with its source and date, and no source is another app's. Gate 4: this
test. The broker names are typed from the ticket.
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlparse

from services.production.api import brokers

LOGOS = Path("services/production/api/static/img/brokers")
DOC = Path("docs/design/broker_logos.md")
NAMES = [
    "Zerodha",
    "Dhan",
    "Groww",
    "Upstox",
    "Angel One",
    "Fyers",
    "Kotak Securities",
    "Sahi",
    "5paisa",
    "Motilal Oswal",
    "Paytm Money",
    "Sharekhan",
    "Axis Direct",
    "Alice Blue",
    "Nuvama",
    # Changed by hand: seven brokers joined the registry on 19 Dec 2026, each with a letter mark
    # until its own square mark is taken from its own site.
    "Geojit",
    "HDFC Securities",
    "ICICI Direct",
    "IIFL Securities",
    "INDmoney",
    "mStock",
    "SBI Securities",
]


def rows() -> dict[str, list[str]]:
    table = {}
    for line in DOC.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 4 and cells[0] in NAMES:
            table[cells[0]] = cells
    return table


def test_the_registry_has_the_fifteen_brokers():
    assert sorted(b.name for b in brokers.BROKERS) == sorted(NAMES)


def test_every_broker_has_its_file_or_a_documented_letter_mark():
    table = rows()
    for b in brokers.BROKERS:
        assert b.name in table, b.name
        if b.logo:
            assert (LOGOS / b.logo).is_file(), b.logo
            assert table[b.name][1] == b.logo
        else:
            assert table[b.name][1] == "letter mark", b.name


# Kotak's broker site; kotakneo.com, the registry's link, is its trading app.
_OTHER_OWN_SITES = {
    "Kotak Securities": {"kotaksecurities.com"},
    # SBI Securities has no report link in the registry (its reports aren't walked yet).
    "SBI Securities": {"sbisecurities.in"},
}


def _site(url: str) -> str:
    """The registrable part of a URL's host: console.zerodha.com -> zerodha.com."""
    host = urlparse(url if "://" in url else f"https://{url}").hostname or ""
    return ".".join(host.split(".")[-2:])


def _own_sites(name: str) -> set[str]:
    """The broker's own sites: its registry link's site, plus any listed above."""
    broker = next(b for b in brokers.BROKERS if b.name == name)
    own = {_site(broker.open_url)} if broker.open_url else set()
    return own | _OTHER_OWN_SITES.get(name, set())


def test_every_file_has_its_line_with_a_source_on_the_brokers_own_site_and_a_date():
    table = rows()
    files = {p.name for p in LOGOS.iterdir()}
    assert files == {b.logo for b in brokers.BROKERS if b.logo}
    for name, cells in table.items():
        source, when = cells[2], cells[3]
        assert re.search(r"\d{1,2} \w{3} 20\d\d", when), name
        if cells[1] != "letter mark":
            assert source.startswith("https://"), name
            assert _site(source) in _own_sites(name), (name, source)


def test_no_svg_carries_a_script_or_reaches_outside_itself():
    for p in LOGOS.glob("*.svg"):
        text = p.read_text(encoding="utf-8").lower()
        for bad in (
            "<script",
            "javascript:",
            "onload",
            "onerror",
            'href="http',
            "<image",
            "@import",
        ):
            assert bad not in text, (p.name, bad)


def test_png_logos_are_real_png_images():
    for p in LOGOS.glob("*.png"):
        assert p.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n", p.name


def test_the_three_letter_marks_were_looked_at_again_and_motilal_oswal_has_its_own():
    """TICKET-1381: of the three brokers that showed a letter mark in the Other broker list,
    Motilal Oswal now has its own square mark, taken from its own site's icon. 5paisa and HDFC
    Securities still publish no square mark Scope can use, so they keep the letter mark, and
    their rows carry the date they were looked at again."""
    table = rows()
    motilal = next(b for b in brokers.BROKERS if b.key == "motilal")
    assert motilal.logo == "motilal.png"
    assert (LOGOS / "motilal.png").is_file()
    assert table["Motilal Oswal"][1] == "motilal.png"
    assert table["Motilal Oswal"][2] == "https://www.motilaloswal.com/favicon.ico"
    for key, name in (("5paisa", "5paisa"), ("hdfc", "HDFC Securities")):
        broker = next(b for b in brokers.BROKERS if b.key == key)
        assert broker.logo is None, key
        assert table[name][1] == "letter mark", name
    for name in ("5paisa", "Motilal Oswal", "HDFC Securities"):
        assert table[name][3] == "22 Dec 2026", name
