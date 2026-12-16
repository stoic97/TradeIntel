"""Shared setup for the Mirror tests: a trader whose history is the contract fixture.

Moved here from test_page.py so the wording-reference test and, later, the Scope
page tests read the same 40-trip history through the same login, rather than each
keeping a copy that can drift. test_dwell.py keeps fixtures of its own, which take
precedence over these by pytest's rules.
"""

from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from services.production.api.app import create_app
from services.production.db.session import make_engine, run_migrations
from tests.helpers import worlds

CSRF = re.compile(r'name="csrf_token"\s+value="([^"]+)"')


@pytest.fixture()
def engine():
    import os

    e = make_engine(os.environ["SCOPE_DB"])
    run_migrations(e)
    return e


@pytest.fixture()
def client(engine, request):
    """A trader with the contract fixture loaded as his history.

    A test module sets TRIPS_REFUSED to read that history with trades set aside.

    A copy of the record built once per worker [TICKET-1125], signed in; where a copy would
    not be what the rows below build (another setting, rows already in the database) the
    history is inserted here, as it was for every test before.
    """
    refused = getattr(request.module, "TRIPS_REFUSED", 0)
    copied = worlds.client_from(worlds.mirror_contract(refused), engine)
    if copied is not None:
        return copied
    worlds.insert_contract_history(engine, refused)
    return worlds.log_in_contract_trader(TestClient(create_app()))
