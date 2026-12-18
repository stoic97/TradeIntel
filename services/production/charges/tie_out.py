"""The broker's own charges beside Scope's: a placeholder until the tie-out is built."""

from __future__ import annotations


def reader_for(format_id):
    return None


def stated(format_id, content, *, raw_hash):
    return None


def tie_out(stated, ours):
    return ()
