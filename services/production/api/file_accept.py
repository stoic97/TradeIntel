"""What every file input a trader sees offers to take: one list, so the inputs cannot drift.

A laptop's file picker filters by a file's extension; a phone's filters by its media type, and
Android often labels a CSV ``text/comma-separated-values`` or ``text/plain``. An input naming
only extensions greys such a file out on a phone. So the list names both.

``application/octet-stream`` is left out on purpose: it opens the picker to every file. The
server decides what a file is by its contents, so this list only says what the picker offers.
Templates print it as ``accept="{{ file_accept }}"``; a repo test fails a file input without it.
"""

from __future__ import annotations

EXTENSIONS = (".csv", ".txt", ".xlsx")
MEDIA_TYPES = (
    "text/csv",
    "text/comma-separated-values",
    "application/csv",
    "text/plain",
    "application/vnd.ms-excel",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
)
ACCEPT = ",".join(EXTENSIONS + MEDIA_TYPES)


def register(env) -> None:
    env.globals["file_accept"] = ACCEPT
