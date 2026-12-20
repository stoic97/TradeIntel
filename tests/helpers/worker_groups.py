"""Which tests share a pytest-xdist worker: a test in an xdist_group goes with its group,
any other with its file.

The whole-site scans read one render of the site, the session fixture ``rendered_site``
(tests/unit/api/conftest.py). A session fixture is made once a worker, so each worker that
ran one of them rendered the site again, about 150 s each. Every test that reads it is put
in one group (``mark_readers``), and the suite runs with ``--dist loadgroup`` (pyproject's
addopts and CI's Tests step): the group goes to one worker, and the site is rendered once a
run, once a shard in CI.

xdist's own loadgroup sends a test with no group out on its own, as ``--dist load`` does.
The scheduler here sends it with the rest of its file, as ``--dist loadfile`` did, so what a
file builds once a process is still built once. Any other mode keeps xdist's own scheduler.
"""

from __future__ import annotations

import pytest

RENDER_FIXTURE = "rendered_site"
RENDER_GROUP = "rendered_site"
PLUGIN_NAME = "worker-groups"


def mark_readers(items) -> None:
    """Put every test that reads the render, itself or through another fixture, in its group."""
    for item in items:
        if RENDER_FIXTURE in getattr(item, "fixturenames", ()):
            item.add_marker(pytest.mark.xdist_group(RENDER_GROUP))


def scope_of(nodeid: str) -> str:
    """The unit a test goes out to a worker in: its group, else its file. Under loadgroup
    xdist writes the group after the last @ of the id, past any parameters in [...]."""
    if nodeid.rfind("@") > nodeid.rfind("]"):
        return nodeid.rsplit("@", 1)[-1]
    return nodeid.split("::", 1)[0]


def scheduler(config, log):
    """xdist's loadgroup, with a test that has no group kept to its file; None for any
    other mode, which leaves xdist's own scheduler in place."""
    if config.getvalue("dist") != "loadgroup":
        return None
    from xdist.scheduler import LoadGroupScheduling

    class GroupOrFile(LoadGroupScheduling):
        def _split_scope(self, nodeid: str) -> str:
            return scope_of(nodeid)

    return GroupOrFile(config, log)


class _Hook:
    @pytest.hookimpl(optionalhook=True)
    def pytest_xdist_make_scheduler(self, config, log):
        return scheduler(config, log)


def register(config) -> None:
    """Hand xdist the scheduler. Optional: a run without xdist never asks for it."""
    if not config.pluginmanager.has_plugin(PLUGIN_NAME):
        config.pluginmanager.register(_Hook(), PLUGIN_NAME)
