# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Job-lifecycle finite-state machine for the print queue.

Brother PT/QL printers have no multi-job queue (TCP/9100 is a single stream).
The hub serialises jobs per printer and tracks state explicitly. This module
owns the state model only; the worker that drives transitions lives in
`app.services.print_queue`.

State diagram:

    QUEUED ──> PRINTING ──> COMPLETED
       │           ├──────> FAILED
       │           └──────> CANCELLED   (page jobs only, confirmed by the printer)
       │
       ├──> PAUSED ──> QUEUED
       │       └─────> CANCELLED
       │
       ├──> CANCELLED
       └──> FAILED

Mid-print cancel and mid-print pause are NOT supported for tape jobs (Brother
spec — the printer ignores commands once the raster stream starts). An IPP page
job can be cancelled at the printer; the queue enforces the difference.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import UUID


class JobState(StrEnum):
    QUEUED = "queued"
    PAUSED = "paused"
    PRINTING = "printing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


# Terminal states are absorbing — no transitions out.
# PRINTING never returns to QUEUED or PAUSED (Brother spec: no mid-print stop).
_VALID_TRANSITIONS: dict[JobState, frozenset[JobState]] = {
    JobState.QUEUED: frozenset(
        {
            JobState.PRINTING,
            JobState.PAUSED,
            JobState.CANCELLED,
            JobState.FAILED,
        }
    ),
    JobState.PAUSED: frozenset({JobState.QUEUED, JobState.CANCELLED}),
    # PRINTING -> CANCELLED exists for page jobs (IPP), after the printer confirmed a
    # Cancel-Job of a job that never started. Tape jobs never take it: the queue's cancel
    # paths only cancel QUEUED/PAUSED tape jobs (ADR 0039).
    JobState.PRINTING: frozenset({JobState.COMPLETED, JobState.FAILED, JobState.CANCELLED}),
    JobState.COMPLETED: frozenset(),
    JobState.FAILED: frozenset(),
    JobState.CANCELLED: frozenset(),
}

_TERMINAL_STATES: frozenset[JobState] = frozenset(
    {
        JobState.COMPLETED,
        JobState.FAILED,
        JobState.CANCELLED,
    }
)


class InvalidStateTransitionError(Exception):
    """Raised when JobStateMachine.transition() is called with an illegal target."""


@dataclass
class Job:
    """A single print job. In-memory MVP; persistence comes in Phase 5."""

    id: str
    printer_id: UUID
    state: JobState = JobState.QUEUED
    submitted_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    started_at: datetime | None = None
    finished_at: datetime | None = None
    image_payload: bytes | None = field(default=None, repr=False)
    # #168: a job recovered after a restart carries no picture yet; the worker draws it with
    # this (PNG bytes) when it takes the job (``PrintQueue._materialise``). A retry copies it.
    rerender: Callable[[], bytes] | None = field(default=None, repr=False)
    tape_mm: int | None = None
    # `options` carries heterogeneous per-job kwargs (e.g. parent_job_id from
    # retry, downstream printer flags). `Any` is contained to this field and
    # does not leak into transition() logic; a structured type can replace it
    # once the option set stabilises.
    options: dict[str, Any] = field(default_factory=dict)
    error_msg: str | None = None
    error_flags: int | None = None
    # Set by the worker when a PrinterError subclass surfaces from print_image.
    error_code: str | None = None
    error_message: str | None = None
    error_detail: dict[str, Any] | None = None
    retry_count: int = 0
    # Page jobs (IPP) only: payload kind, where the printer reports the job while it is
    # tracked (``waiting`` / ``printing`` / ``stopped``) with the printer's job-state-reasons,
    # and the payload's ``job_summary`` for events (spec 16). ``kind is None`` = tape job.
    kind: str | None = None
    summary: Any = None
    at_printer: str | None = None
    at_printer_reasons: list[str] = field(default_factory=list)
    # asyncio.Event is mutable but safe to use as a dataclass field default_factory:
    # it's constructed when a Job instance is created (not at import time), and
    # since Python 3.10 the Event does not pin to a specific event loop at
    # construction — it binds to the running loop on first wait/set.
    _done_event: asyncio.Event = field(default_factory=asyncio.Event, init=False, repr=False)


class JobStateMachine:
    """Stateless gate-keeper for Job.state mutations.

    All state changes MUST flow through `transition()`. Direct assignment to
    `job.state` bypasses the validity check and the timestamp/event side
    effects — don't do that in production code.
    """

    @staticmethod
    def transition(job: Job, new_state: JobState) -> None:
        """Move `job` to `new_state` if the transition is valid.

        Raises:
            InvalidStateTransitionError: if `new_state` is not reachable from
                `job.state`. The exception message names both states so log
                entries are self-contained.
        """
        if new_state not in _VALID_TRANSITIONS[job.state]:
            raise InvalidStateTransitionError(
                f"Illegal transition {job.state.value} -> {new_state.value}"
            )

        job.state = new_state

        if new_state == JobState.PRINTING and job.started_at is None:
            job.started_at = datetime.now(UTC)

        if new_state in _TERMINAL_STATES:
            job.finished_at = datetime.now(UTC)
            job._done_event.set()
