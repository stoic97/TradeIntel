"""Scope uses the PlusEV mark: the blue square and white chevron of plusev.in.

The brand change was D9-requested on the ticket in comment 18740 ("Scope uses the PlusEV
mark") and signed by rikk in comment 18741. The mark's geometry is typed here from
plusev.in's own icon (stoic97/plusev-web, app/icon.tsx), not read back from these files:
in a 50 x 50 box, a #04408D square with rounded corners (rx 6) and a white chevron
M12.3 30.8 L24.6 15.4 L36.9 30.8, stroke 6.9, round caps and joins.

Pinned here: every icon Scope serves and its design-kit copy draws that mark, the PNGs at
their sizes are blue where the square is, the lockup draws it beside "PlusEV / Scope", it
turns white-with-blue on navy and back to blue in the white nav bar, and the old
bracket-and-dots mark is gone from every icon file, the lockup and the rendered door.
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from services.production.api.app import create_app
from tests.unit.api.templating import template_env

APP = Path("services/production/api/static")
KIT = Path("docs/design/scope-kit/static")
CHEVRON = "M12.3 30.8 L24.6 15.4 L36.9 30.8"
BLUE = (0x04, 0x40, 0x8D)
OLD_BRACKET = "M9.5 3 H3.5 V21"
SVGS = ["favicon.svg", "favicon-16.svg", "app-icon.svg", "mark.svg"]
PNGS = {
    "favicon-16.png": 16,
    "favicon-32.png": 32,
    "favicon-48.png": 48,
    "app-icon-180.png": 180,
    "app-icon-192.png": 192,
    "app-icon-512.png": 512,
}


def png_pixels(path: Path) -> tuple[int, int, list[list[tuple[int, ...]]]]:
    """A PNG's width, height and RGB(A) rows, decoded by hand (8-bit RGB or RGBA only)."""
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n", path
    pos, idat, width, height, channels = 8, b"", 0, 0, 0
    while pos < len(data):
        (length,) = struct.unpack(">I", data[pos : pos + 4])
        kind = data[pos + 4 : pos + 8]
        body = data[pos + 8 : pos + 8 + length]
        if kind == b"IHDR":
            width, height, depth, colour = struct.unpack(">IIBB", body[:10])
            assert depth == 8 and colour in (2, 6), (path, depth, colour)
            channels = 3 if colour == 2 else 4
        elif kind == b"IDAT":
            idat += body
        pos += 12 + length
    raw = zlib.decompress(idat)
    stride = width * channels
    rows: list[bytearray] = []
    prev = bytearray(stride)
    i = 0
    for _ in range(height):
        f = raw[i]
        line = bytearray(raw[i + 1 : i + 1 + stride])
        i += 1 + stride
        for x in range(stride):
            a = line[x - channels] if x >= channels else 0
            b = prev[x]
            c = prev[x - channels] if x >= channels else 0
            if f == 1:
                line[x] = (line[x] + a) & 255
            elif f == 2:
                line[x] = (line[x] + b) & 255
            elif f == 3:
                line[x] = (line[x] + (a + b) // 2) & 255
            elif f == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[x] = (line[x] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        rows.append(line)
        prev = line
    pixels = [
        [tuple(row[x * channels : x * channels + channels]) for x in range(width)] for row in rows
    ]
    return width, height, pixels


@pytest.mark.parametrize("base", [APP, KIT], ids=["app", "kit"])
@pytest.mark.parametrize("name", SVGS)
def test_every_svg_icon_draws_the_plusev_mark(base, name):
    svg = (base / "icons" / name).read_text()
    assert CHEVRON in svg, name
    assert "#04408D" in svg.upper(), name
    assert OLD_BRACKET not in svg, name


@pytest.mark.parametrize("name,side", PNGS.items())
def test_every_png_icon_is_the_blue_square_at_its_size(name, side):
    width, height, px = png_pixels(APP / "icons" / name)
    assert (width, height) == (side, side), name
    # Left edge, halfway down: inside the square's straight edge, away from the chevron.
    r, g, b = px[side // 2][max(1, side // 10)][:3]
    assert max(abs(r - BLUE[0]), abs(g - BLUE[1]), abs(b - BLUE[2])) <= 6, (name, (r, g, b))
    # The chevron's apex: white.
    ax, ay = round(side * 24.6 / 50), round(side * 17.5 / 50)
    assert min(px[ay][ax][:3]) >= 230, (name, px[ay][ax])


def test_the_lockup_draws_the_mark_beside_the_wordmark():
    module = template_env().get_template("_components.html").module
    html = str(module.lockup())
    assert f'<path d="{CHEVRON}"' in html
    assert 'class="lockup__square"' in html and 'class="lockup__chevron"' in html
    assert OLD_BRACKET not in html
    assert '<span class="lockup__name">PlusEV</span><span class="lockup__sub">Scope</span>' in html


def test_the_mark_is_blue_on_white_and_white_on_navy():
    css = (APP / "css" / "components.css").read_text()
    assert ".lockup__square { fill: var(--mark-square); }" in css
    assert ".lockup__chevron { stroke: var(--mark-chevron); }" in css
    assert "--mark-square: var(--color-action-blue); --mark-chevron: #FFFFFF;" in css
    assert "--mark-square: var(--color-on-navy); --mark-chevron: var(--color-action-blue);" in css
    # In the white nav bar on a navy screen the lockup is ink, and the mark is blue again.
    bar = (APP / "css" / "pages" / "nav-bar-lockup.css").read_text()
    assert "--mark-square: var(--color-action-blue); --mark-chevron: #FFFFFF;" in bar


def test_the_old_mark_is_in_no_icon_file_and_not_on_the_door():
    for base in (APP, KIT):
        for path in (base / "icons").iterdir():
            if path.suffix == ".svg":
                assert OLD_BRACKET not in path.read_text(), path
    door = TestClient(create_app()).get("/").text
    assert OLD_BRACKET not in door
    assert CHEVRON in door
