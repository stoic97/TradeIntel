"""Fixtures every test in tests/unit/api gets without importing them (TICKET-945).

They lived in test_upload.py and were imported by name into other test files, which is how a
fixture of the same name gets silently replaced. A test file that needs a different one
defines its own, and that one wins.
"""

import pytest

from tests.helpers.rendered_site import build as build_rendered_site
from tests.helpers.rendered_site import check_untouched
from tests.helpers.upload import upload_client, upload_engine
from tests.helpers.worker_groups import mark_readers


@pytest.fixture()
def engine():
    return upload_engine()


@pytest.fixture()
def client(engine):
    return upload_client(engine)


@pytest.fixture(scope="session")
def rendered_site(tmp_path_factory):
    """Every page the whole-site scans read, rendered once a session; under xdist, once a
    worker (TICKET-1097). Read-only: the session's end checks that no test changed it.
    Every test that reads it is in one xdist_group, so under --dist loadgroup one worker
    renders it (pytest_collection_modifyitems below)."""
    site = build_rendered_site(tmp_path_factory.mktemp("rendered-site"))
    yield site
    check_untouched(site)


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items):
    """Before xdist reads the groups off the tests: every reader of the render in its group."""
    mark_readers(items)
