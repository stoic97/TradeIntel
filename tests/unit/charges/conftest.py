"""Fixtures for the charges tests: a fresh database and a signed-in client on it."""

from __future__ import annotations

import pytest

from tests.helpers.upload import upload_client, upload_engine


@pytest.fixture()
def engine():
    return upload_engine()


@pytest.fixture()
def client(engine):
    return upload_client(engine)
