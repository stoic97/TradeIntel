"""TICKET-1106: the sample's pages say the sample file, never your file; the trader's own pages are unchanged."""

from __future__ import annotations

from fastapi.testclient import TestClient

from services.production.api import scope_map as SM
from services.production.api.app import create_app
from tests.helpers.read_again import send, words

FIRST = SM.CHAPTERS[0].number


def test_the_sample_home_says_the_sample_file(engine):
    page = words(TestClient(create_app()).get("/sample").text)
    assert "Counted from the sample file" in page
    assert "Counted from your file" not in page


def test_the_sample_chapter_says_the_sample_file(engine):
    page = words(TestClient(create_app()).get(f"/sample/chapter/{FIRST}").text)
    assert "counted from the sample file." in page
    assert "counted from your file." not in page


def test_a_traders_own_pages_still_say_your_file(client):
    send(client)
    home = words(client.get("/mirror").text)
    chapter = words(client.get(f"/mirror/chapter/{FIRST}").text)
    assert "Counted from your file" in home
    assert "counted from your file." in chapter
    assert "sample file" not in home
    assert "sample file" not in chapter
