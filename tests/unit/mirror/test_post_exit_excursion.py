"""TICKET-1297: the figure is named Post-exit excursion, and Exit capture is shown beside it.

On the desk-terms ticket (comment 18608, signed in 18609) "Left on table" became Post-exit
excursion, with the same definition, and Exit capture was added: realised move / (realised move +
post-exit excursion), before charges, shown only where that sum is above 0 and the realised move
is 0 or more. The fixture below is worked by hand from that formula.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from services.production.api import after_closed as ACL


def row(left: str | None, reason: str | None = None) -> dict:
    """A stored bar-figure row as the job writes it (the same shape the figure's own tests use)."""
    return {
        "underlying": "RELIANCE",
        "reason": None,
        "took": None,
        "after_exit": (),
        "left": None if left is None else Decimal(left),
        "left_reason": reason,
    }


# The signed words, typed from comment 18608 (signed in 18609).
HEADING = "Post-exit excursion"
EXPLAINER = "How far the price moved in your favour after you exited, to that session's close."
CAPTION = "The trades with the largest post-exit excursion, before charges"
CAPTURE_EXPLAINER = (
    "Of the move in your favour from entry to that session's close, the share you had at your exit."
)


def trip(trip_id: str, gross: str | None) -> SimpleNamespace:
    g = None if gross is None else Decimal(gross)
    return SimpleNamespace(
        trip_id=trip_id, trading_day="2026-03-02", symbol="RELIANCE", net=Decimal(1), gross=g
    )


def ctx() -> dict:
    # trade  realised (gross)  excursion   capture, by hand
    #   a        +120             80        120 / 200 = 60
    #   b           0             40          0 / 40  = 0
    #   c         +50              0         50 / 50  = 100 (a zero-move exit)
    #   d         -30             20        not shown: the realised move is below 0
    #   e           0              0        not shown: the sum is 0
    # Total over a, b, c: 170 / (170 + 120) = 58.62..., half up to 59, over 3 trades.
    trips = [trip("a", "120"), trip("b", "0"), trip("c", "50"), trip("d", "-30"), trip("e", "0")]
    stored = {"a": row("80"), "b": row("40"), "c": row("0"), "d": row("20"), "e": row("0")}
    return {"trips": trips, "bars_after_close": stored}


def test_exit_capture_per_trade_equals_the_hand_worked_fixture():
    v = ACL.left_view(ctx())
    capture = {r["trip_id"]: r["capture"] for r in v["rows"]}
    assert capture == {"a": 60, "b": 0, "c": 100, "d": None, "e": None}


def test_exit_capture_in_total_equals_the_hand_worked_fixture():
    v = ACL.left_view(ctx())
    assert (v["capture"], v["capture_trades"]) == (59, 3)


def test_a_trade_without_a_realised_move_has_no_capture():
    c = ctx()
    c["trips"] = [trip("a", None)]
    c["bars_after_close"] = {"a": row("80")}
    v = ACL.left_view(c)
    assert v["rows"][0]["capture"] is None and v["capture"] is None


def test_the_section_says_the_desk_names(client, monkeypatch):
    stored = row("80")

    class Every(dict):
        def get(self, key, default=None):
            return stored

    monkeypatch.setattr(ACL, "load", lambda sess, imp: Every(any=stored))
    text = client.get("/mirror/fact/after-close").text
    section = text.split('id="post-exit-excursion"', 1)[1].split("</section>", 1)[0]
    for words in (HEADING, EXPLAINER, CAPTION, "Exit capture"):
        assert words in section, words
    assert "left on table" not in section.lower()


def test_the_definition_names_post_exit_excursion_and_exit_capture():
    text = Path("docs/product/definitions_v1.md").read_text(encoding="utf-8")
    assert "## 14. Post-exit excursion and Exit capture" in text
    section = text.split("## 14. Post-exit excursion and Exit capture", 1)[1].split("\n## ", 1)[0]
    for phrase in ("comment 18608", "realised move ÷ (realised move + post-exit excursion)"):
        assert phrase in section, phrase
