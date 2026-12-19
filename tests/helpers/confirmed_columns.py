"""A trader's made-up file read from the columns he confirms, through the routes: the steps a test
takes to get a column-confirmed reading (the confirm-columns flow).

Every file here is made up. Layout A is the one tests/unit/api/test_confirm_columns.py works by
hand: two round trips, RELIANCE (1,310.50 - 1,300.00) x 10 = 105.00 and TCS
(3,390.00 - 3,400.00) x 5 = -50.00.
"""

from __future__ import annotations

import re
import textwrap
from html import unescape

from sqlalchemy import select

from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.form_token import token_for

# The founder's ruling's words, typed here (not read from the code).
LINE = "Read from the columns you confirmed, not a checked {broker} reader."

A_HEADER = ("Contract", "B/S", "Traded Qty", "Trade Price", "Trade Date Time", "Remarks")
LAYOUT_A = textwrap.dedent(
    """\
    Made-up trade report,,,,,
    Contract,B/S,Traded Qty,Trade Price,Trade Date Time,Remarks
    RELIANCE,B,10,1300.00,17-11-2026 09:20:05,made up
    RELIANCE,S,10,1310.50,17-11-2026 10:05:40,made up
    TCS-EQ,B,5,3400.00,18-11-2026 11:00:00,made up
    TCS-EQ,S,5,3390.00,18-11-2026 14:30:00,made up
    """
).encode()

A_PICKS = {
    "symbol": "Contract",
    "side": "B/S",
    "quantity": "Traded Qty",
    "price": "Trade Price",
    "date": "Trade Date Time",
    "time": "in_date",
    "exchange": "none",
    "unit": "units",
}


def said(html: str) -> str:
    html = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.DOTALL)
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def main_of(html: str) -> str:
    return html.split("<main", 1)[1].split("</main>", 1)[0]


def drop(client, *files: tuple[str, bytes], broker: str = "kotak", name: str | None = None):
    data = {"csrf_token": token_for(client), "broker": broker}
    if name:
        data["name"] = name
    return client.post(
        "/upload",
        data=data,
        files=[("file", (n, content, "text/csv")) for n, content in files],
        follow_redirects=False,
    )


def map_id_of(response) -> int:
    assert response.status_code == 303, said(response.text)
    found = re.fullmatch(r"/upload/columns/(\d+)", response.headers["location"])
    assert found, response.headers["location"]
    return int(found.group(1))


def tap(client, map_id: int, field: str, column: str, header=A_HEADER):
    at = column if column in ("in_date", "none", "lots", "units") else header.index(column)
    return client.post(
        f"/upload/columns/{map_id}",
        data={"csrf_token": token_for(client), "field": field, "column": str(at)},
        follow_redirects=False,
    )


def read(client, map_id: int):
    return client.post(
        f"/upload/columns/{map_id}/read",
        data={"csrf_token": token_for(client)},
        follow_redirects=False,
    )


def imports(engine) -> list[m.Import]:
    with make_session(engine) as sess:
        return list(sess.scalars(select(m.Import).order_by(m.Import.id)))


def a_record(client, engine) -> m.Import:
    """Layout A dropped as a Kotak file, every column confirmed, and read: his current reading."""
    map_id = map_id_of(drop(client, ("trades.csv", LAYOUT_A)))
    for field, column in A_PICKS.items():
        assert tap(client, map_id, field, column).status_code == 303
    assert read(client, map_id).status_code in (200, 303)
    return imports(engine)[-1]
