# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Page submissions in flight, for the release of a job's cells (#298, C26).

A sheet print reserves its cells first (one transaction), then builds, saves and queues each page
job. Between the reservation and the hand-off the cells point at a job id that has no ``jobs`` row
and no queue entry yet, although the page prints a moment later. The release must not decide such
cells. Every function that reserves cells and then submits a page enters ``page_submission`` right
before its reservation and leaves it once its jobs are handed over (or it failed and undid what
it reserved); the lookups and checks before the reservation are outside (whole-branch review
1.8.0, M2). While one runs, the release refuses cells of a job with no row and no queue entry.

The hub is one process (SQLite), so a counter in memory covers every submission. It is read and
changed only from the event loop, without an ``await`` in between.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

__all__ = ["page_submission", "page_submissions_pending"]

_in_flight = 0


def page_submissions_pending() -> bool:
    """True while any page submission is between its reservation and its hand-off."""
    return _in_flight > 0


@asynccontextmanager
async def page_submission() -> AsyncIterator[None]:
    """Count one page submission for as long as the block runs, also when it raises."""
    global _in_flight
    _in_flight += 1
    try:
        yield
    finally:
        _in_flight -= 1
