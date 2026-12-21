"""TICKET-1329 gate 1: every file input a trader sees takes his CSV on a phone.

A laptop's file picker filters by a file's extension; a phone's filters by its media type.
Android often labels a CSV ``text/comma-separated-values`` (or worse), so an input that named
only ``.csv,.txt,.xlsx`` greyed out a file the laptop uploaded fine. Each input below must name
the extensions and the media types phones use for the same files. ``application/octet-stream``
is left out on purpose: it opens the picker to every file. The server still decides by the
file's contents, so naming more here lets nothing unreadable in.

The pages are rendered through the app (the folder's signed-in ``client``), as a trader
reaches them: the upload page before a broker is chosen, with a broker Scope reads, with one
read from the columns he confirms, and the charges step after an upload. The tradebook is the synthetic one the charges tests use.
"""

from __future__ import annotations

import re

import pytest
from sqlalchemy import select

from services.production.db import models as m
from services.production.db.session import make_session
from tests.helpers.add_charges import FILE
from tests.helpers.upload import upload

EXTENSIONS = (".csv", ".txt", ".xlsx")
MEDIA_TYPES = (
    "text/csv",
    "text/comma-separated-values",
    "application/csv",
    "text/plain",
    "application/vnd.ms-excel",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
)
FILE_INPUT = re.compile(r"<input\b[^>]*\btype=\"file\"[^>]*>")
ACCEPT = re.compile(r'\baccept="([^"]*)"')

UPLOAD_PAGES = (
    "/upload",
    "/upload?broker=dhan&mode=upload",  # changed by hand for 1334: the Upload tab, not Connect
    "/upload?broker=groww&mode=upload",  # changed by hand on merging 1278: Groww connects now
    "/upload?broker=other&name=Some%20Broker",
)


def file_inputs(html: str) -> list[str]:
    return FILE_INPUT.findall(html)


def accepted(tag: str) -> list[str]:
    found = ACCEPT.search(tag)
    assert found, f"a file input names nothing it takes: {tag}"
    return [part.strip() for part in found.group(1).split(",")]


def assert_takes_phone_files(html: str, where: str) -> None:
    inputs = file_inputs(html)
    assert inputs, f"{where} has no file input"
    for tag in inputs:
        takes = accepted(tag)
        missing = [want for want in EXTENSIONS + MEDIA_TYPES if want not in takes]
        assert not missing, f"{where}: the file input does not take {missing}"
        assert "application/octet-stream" not in takes, where


@pytest.mark.parametrize("path", UPLOAD_PAGES)
def test_each_upload_file_input_takes_the_phone_media_types(client, path):
    page = client.get(path)
    assert page.status_code == 200
    assert_takes_phone_files(page.text, path)


def test_the_charges_file_input_takes_the_phone_media_types(client, engine):
    assert upload(client, content=FILE).status_code in (302, 303)
    with make_session(engine) as sess:
        import_id = sess.scalars(select(m.Import)).one().id
    path = f"/imports/{import_id}/charges"
    page = client.get(path)
    assert page.status_code == 200
    assert_takes_phone_files(page.text, path)


def test_every_file_input_on_these_pages_names_the_same_list(client):
    """One list, so the inputs cannot drift apart."""
    seen = set()
    for path in UPLOAD_PAGES:
        for tag in file_inputs(client.get(path).text):
            seen.add(ACCEPT.search(tag).group(1) if ACCEPT.search(tag) else "")
    assert len(seen) == 1, seen
