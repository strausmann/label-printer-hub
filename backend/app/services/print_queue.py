# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Per-printer async work queue mit Persistierungs-Boundary.

Brother PT/QL printers expose TCP/9100 as a single-stream channel — there is
no on-device multi-job queue. The hub serialises jobs per printer by running
one asyncio worker task per printer and feeding it from an asyncio.Queue.

In-Memory dataclass `Job` Instanzen (mit image_payload bytes und
asyncio.Event) leben in `_jobs` während des Worker-Loops. Parallel
persistiert der `JobStore` die SQLModel-Job-Rows in SQLite — siehe
`app/services/job_store.py` (Phase 2).

Internal dependency note: the worker reads `job._done_event` (a private field
on `Job`) to signal completion to `wait_for_job`. `PrintQueue` and
`wait_for_job` are the intended and only legitimate consumers of that event;
the underscore signals "don't touch without thinking".
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import logging
import time
import uuid
from collections.abc import Awaitable, Callable, Coroutine, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from io import BytesIO
from types import MappingProxyType
from typing import Any, Final, Literal, Protocol, runtime_checkable
from uuid import UUID, uuid4

from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.config import MAX_HELD_RUNS_PER_KEY_PER_PRINTER as _MAX_HELD_RUNS_PER_KEY_PER_PRINTER
from app.config import MAX_HELD_RUNS_PER_PRINTER as _MAX_HELD_RUNS_PER_PRINTER
from app.integrations.links import bound_settings, rebased_job_payload
from app.models.job import Job as DbJob
from app.models.job import JobState as DbJobState
from app.models.printer_state import PrinterState
from app.printer_backends.exceptions import (
    ConfirmationUnknownError,
    LabelsNotConfirmedError,
    MediaTypeMismatchError,
    PrinterCoverOpenError,
    PrinterError,
    PrinterOfflineError,
    PrinterReportedError,
    PrintFailedError,
    SnmpQueryError,
    StatusQueryFailedError,
    TapeEmptyError,
    TapeLabelTooLongError,
    TapeMismatchError,
)
from app.printer_backends.ipp.client import JobInfo
from app.printer_backends.ipp.errors import IppError, IppNotFoundError
from app.printer_backends.ipp.job_attrs import is_own_job, wire_job_name
from app.services.job_lifecycle import (
    InvalidStateTransitionError,
    Job,
    JobState,
    JobStateMachine,
)
from app.services.job_store import JobStore, MemoryJobStore
from app.services.layout_engine import LayoutEngine
from app.services.page_job_runner import Deferred, PageJobRunner
from app.services.page_jobs import (
    IDENTITY_HELD_KINDS,
    IDENTITY_MISMATCH_CODE,
    PageJob,
    PagePayload,
    PagePrinter,
    may_recover,
    notify_ended,
    outcome_handler,
    unset_retry_of,
)
from app.sheets.errors import MediaKindMismatchError

_ON_UNKNOWN_TIMEOUT_S = 5.0
"""A handler's ``on_unknown`` runs inside ``start()``; a hanging one must not block startup."""

_PRINT_INTERRUPTED = "print_interrupted"
"""A page job whose row was written, but whose save raised after the commit (266-09)."""

_RECOVERY_REFUSED_CODE = "recovery_refused"
_RECOVERY_REFUSED = "Not printed after the restart: its sheet cells are no longer reserved for it."

MAX_LABELS_PER_TAPE_JOB = 50
"""#277: a tape batch is split into sub-jobs of at most this many labels; sub-job n+1 starts only
after the user confirms it (``confirm_run``), for example after checking or changing the tape."""

TAPE_GROUP_SIZE = 10
"""#277: inside a sub-job the labels go out in groups of this many, one print call each, with an
SNMP status check after each group. When the tape runs out, at most one group has an unknown
outcome. To be confirmed on a real PT-P750W: each group costs one extra feed (pre-roll)."""


# Callback type: called after each state transition.  The optional queue_depth
# kwarg carries the number of non-terminal jobs still in the printer queue at
# the moment of the transition so the event payload reflects the real queue size.
class _StateChangeCallback(Protocol):
    def __call__(
        self,
        job: Job,
        from_state: JobState,
        to_state: JobState,
        queue_depth: int = ...,
    ) -> None: ...


logger = logging.getLogger(__name__)


class PrinterAlreadyActiveError(Exception):
    """Raised by resume_printer() when the printer worker is already ACTIVE.

    The route layer maps this to HTTP 409 with error_code='already_active' so
    clients can distinguish "was paused, now active" (200) from "already active"
    (409) without relying on response body inspection.
    """

    def __init__(self, printer_id: UUID) -> None:
        super().__init__(f"Printer {printer_id!r} is already active")
        self.printer_id = printer_id


class UnrenderableJobError(Exception):
    """Raised by enqueue_persisted() when a stored job cannot be turned into an image.

    Webhook-created rows carry no ``content_type`` / ``label_data`` /
    ``rendered_tape_mm``, and a stored payload can be stale; neither can be
    printed.  The route layer maps this to HTTP 422.
    """


class JobNoLongerQueuedError(Exception):
    """``submit_stored_page_job``: the stored row is no longer ``queued`` (cancelled meanwhile).

    Not a ``SheetApiError``: the Grocy sheet task treats it as "cancelled" and ends quietly.
    """

    def __init__(self, job_id: UUID) -> None:
        super().__init__(f"Job {job_id} is no longer queued")
        self.job_id = job_id


def _is_deferred_sheet_label(payload: Any) -> bool:
    """A Grocy label for a sheet, stored before its sheet was chosen (#281, R-281-16)."""
    return (
        isinstance(payload, Mapping)
        and payload.get("deferred") is True
        and payload.get("deferred_kind") == "sheet_page"
    )


RollColour = Callable[[UUID, int | None, str | None], Awaitable[str | None]]
"""The colour the operator gave the roll ``(printer_id, width_mm, media_raw)`` (#389)."""

DEFERRED_INTERRUPTED = "deferred_interrupted"
"""Error of a deferred job (#281) that a restart or a re-wire caught before it was queued."""

# Payload keys a stored job needs to be re-rendered (recovery and retry).
_REQUIRED_RERENDER_KEYS = frozenset({"content_type", "label_data", "rendered_tape_mm"})

_RECOVERABLE_PRINTER_ERRORS: tuple[type[PrinterError], ...] = (
    TapeMismatchError,
    TapeEmptyError,
    PrinterCoverOpenError,
    PrinterOfflineError,
    MediaTypeMismatchError,
    PrinterReportedError,
    # #393: the printer may still print the job; nothing else goes out until someone checked it
    # (a single job pauses like a run that stops with ``outcome_unknown``).
    ConfirmationUnknownError,
)

_ERROR_CODE_MAP: dict[type[PrinterError], str] = {
    TapeMismatchError: "tape_mismatch",
    TapeEmptyError: "tape_empty",
    PrinterCoverOpenError: "printer_cover_open",
    PrinterOfflineError: "printer_offline",
    StatusQueryFailedError: "printer_status_unavailable",
    PrintFailedError: "print_failed",
    MediaTypeMismatchError: "media_type_mismatch",
    PrinterReportedError: "printer_error",
    LabelsNotConfirmedError: "labels_not_confirmed",
    ConfirmationUnknownError: "outcome_unknown",
    TapeLabelTooLongError: "tape_label_too_long",
}


_UNREACHABLE_TEXT: dict[str, str] = {
    "printer_offline": "The printer could not be reached.",
    "printer_status_unavailable": "The printer's status could not be read.",
}

_PRINTER_ERROR_TEXTS: Final[Mapping[str, str]] = MappingProxyType(
    {
        "tape_mismatch": "The loaded tape does not match the tape the label needs.",
        "tape_empty": "The printer has no tape left.",
        "printer_cover_open": "The printer's cover is open.",
        "printer_offline": _UNREACHABLE_TEXT["printer_offline"],
        "printer_status_unavailable": _UNREACHABLE_TEXT["printer_status_unavailable"],
        "print_failed": "The label could not be printed.",
        "media_type_mismatch": "The loaded roll is die-cut labels; the hub prints on continuous "
        "tape only.",
        "printer_error": "The printer reports an error state.",
        "labels_not_confirmed": "The printer did not confirm every label that was sent.",
        "outcome_unknown": "The printer did not confirm the labels in time and may still print "
        "them; check the printer before you reprint.",
        "tape_label_too_long": "The label is longer than this tape allows.",
    }
)
"""The text a failed job stores for each error code (#405); the structured values go to the
detail, the exception's own message (which can name the printer's address) to the log only."""


def fixed_error_text(code: str) -> str:
    """The fixed text of ``code``; a code without one gets the text of ``print_failed``."""
    return _PRINTER_ERROR_TEXTS.get(code, _PRINTER_ERROR_TEXTS["print_failed"])


def _printer_error_to_record(exc: PrinterError) -> tuple[str, str, dict[str, Any] | None]:
    """Map a PrinterError subclass to (error_code, fixed error text, error_detail)."""
    code = _ERROR_CODE_MAP.get(type(exc), "print_failed")
    detail: dict[str, Any] | None = None
    if isinstance(exc, TapeMismatchError):
        detail = {"expected_mm": exc.expected_mm, "loaded_mm": exc.loaded_mm}
    elif isinstance(exc, MediaTypeMismatchError):
        detail = {"loaded_kind": exc.loaded_kind, "media_raw": exc.media_raw}
    elif isinstance(exc, PrinterReportedError):
        detail = {"flags": exc.flags}
    elif isinstance(exc, LabelsNotConfirmedError):
        detail = {"printed": exc.printed, "expected": exc.expected}
    elif isinstance(exc, TapeLabelTooLongError):
        detail = {"length_mm": exc.length_mm, "max_mm": exc.max_mm}
    # The cause can name the printer's address (a ptouch connection error, a socket error in
    # ``PrintFailedError``) and the record is readable with a read key (#234, #405): a fixed
    # text per code is stored, the cause goes to the log.
    logger.warning("Printer error (%s): %s", code, exc)
    return code, fixed_error_text(code), detail


def _serialize_image_to_png(image: Image.Image) -> bytes:
    """Encode *image* as PNG bytes (CPU-bound; intended for asyncio.to_thread)."""
    buf = BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


class PrinterWorkerState(StrEnum):
    """Per-printer worker state, orthogonal to per-job state."""

    ACTIVE = "active"
    PAUSED = "paused"


PauseSource = Literal["user", "printer_error"]


@dataclass(frozen=True)
class PauseInfo:
    """Why a printer worker is paused (``user`` = manual, else hardware error)."""

    source: PauseSource
    reason_code: str
    since: datetime


# Called with (printer_id, info) after a pause and (printer_id, None) after a resume.
_PauseChangeCallback = Callable[[UUID, "PauseInfo | None"], None]

# #277: called with (run_id, printer_id, state) when a tape run enters or leaves the held list
# (stopped, waiting for a confirmation) without a job event of its own telling the client.
# ``state`` is the run's state, or ``discarded`` / ``finished`` when the run is gone.
_RunChangeCallback = Callable[[UUID, UUID, str], None]


@runtime_checkable
class _PrinterLike(Protocol):
    """Minimal printer contract this queue depends on.

    Real printer plugins (PR for Tasks 2.1/2.2) implement the richer
    PrinterModel Protocol (PR #48). The queue depends only on `id`,
    `print_image`, and (Phase 1k.2) `print_images`.
    `tape_mm` is required as a keyword-only argument so mypy
    strict can verify that conforming printer plugins accept it explicitly;
    `**options` carries driver-specific extras that vary per plugin.
    """

    id: UUID

    async def print_image(self, image: Image.Image, *, tape_mm: int, **options: Any) -> None: ...

    async def print_images(
        self, images: list[Image.Image], *, tape_mm: int, **options: Any
    ) -> None: ...


@dataclass(frozen=False)
class BatchJob:
    """Queue-Item das mehrere Labels in einer Backend-Operation druckt.

    Phase 1k.2: BatchJob ist orthogonal zu Job — der Worker dispatched per
    isinstance. Auf success/failure werden alle job_ids gemeinsam markiert
    (atomic semantics, User-Entscheidung Option 1).
    """

    batch_id: UUID
    printer_id: UUID
    image_payloads: list[bytes]  # PNG-encoded für DB-Konsistenz mit Job.image_payload
    job_ids: list[UUID]
    tape_mm: int
    options: dict[str, Any]
    # #277: the tape run this sub-job belongs to (``None``: a bare batch, no follow-up sub-jobs).
    run_id: UUID | None = None
    # #347: the part of the run this batch prints, fixed when the batch is made (the run's
    # ``current`` moves on while the batch waits in the queue).
    part: int | None = None


RunState = Literal["printing", "awaiting_confirmation", "stopped"]


class RunStateError(Exception):
    """A run action that does not fit the run's state (#277); ``code`` is the API error code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class _ReprintPicture:
    """A reprinted label: the payload its new row stores and the picture it prints."""

    payload: dict[str, Any]
    image: bytes


@dataclass
class TapeRun:
    """#277: one tape batch, split into sub-jobs of at most ``MAX_LABELS_PER_TAPE_JOB`` labels.

    ``job_ids`` is the print order (one id per label); ``sub_jobs`` are ``[start, end)`` ranges of
    it. ``current`` is the sub-job that is queued, printing or waiting for the confirmation.
    After a stop, ``unknown`` is the range of the group whose outcome is unknown.
    """

    run_id: UUID
    printer_id: UUID
    tape_mm: int
    options: dict[str, Any]
    job_ids: list[str]
    payloads: dict[str, bytes]
    sub_jobs: list[tuple[int, int]]
    current: int = 0
    state: RunState | Literal["reprinting"] = "printing"
    unknown: tuple[int, int] | None = None
    stop_code: str | None = None
    confirmed: list[str] = field(default_factory=list)
    # After a stop: whether the group's outcome is unknown or nothing of it was sent (the
    # backend refused; then ``unknown`` is the empty range at the group's first label), and the
    # labels a reprint may re-queue.
    stop_kind: Literal["unknown", "refused"] | None = None
    reprintable: set[str] = field(default_factory=set)
    # When the run started to wait (stopped or awaiting confirmation): the oldest held run of a
    # printer is discarded first (``MAX_HELD_RUNS_PER_PRINTER``).
    held_since: float | None = None
    # The API key that submitted the run (``None``: no key, or not known). A held run is only
    # ever discarded for the held limit by a newer held run of the same key.
    api_key_id: UUID | None = None


@dataclass(frozen=True)
class RunInfo:
    """What the API shows of a tape run (#277). Positions are 1-based in print order."""

    run_id: UUID
    printer_id: UUID
    state: RunState
    current_sub_job: int
    sub_jobs: int
    sub_job_size: int
    sub_job_starts: list[int]
    job_ids: list[str]
    confirmed_job_ids: list[str]
    unknown_from: int | None
    unknown_to: int | None
    stop_code: str | None
    stop_kind: Literal["unknown", "refused"] | None
    reprint_from: int | None
    reprint_to: int | None
    # The key that submitted the run (``None``: no key), for the owner check of the API.
    api_key_id: UUID | None = None


@dataclass(frozen=True)
class ReprintResult:
    """The outcome of ``reprint_from``: the new jobs and the run's print order after it.

    ``skipped_job_ids``: labels that could not be re-queued because their stored job is gone
    (cleaned up); they are not in ``job_ids`` any more (M6).

    ``confirmed_job_ids`` are the labels THIS reprint confirmed as printed;
    ``all_confirmed_job_ids`` are all confirmations of the run so far (earlier reprints
    included), also when the run is gone because nothing is left to print.
    """

    new_job_ids: list[UUID]
    confirmed_job_ids: list[UUID]
    job_ids: list[str]
    skipped_job_ids: list[UUID] = field(default_factory=list)
    all_confirmed_job_ids: list[UUID] = field(default_factory=list)


MAX_HELD_RUNS_PER_PRINTER = _MAX_HELD_RUNS_PER_PRINTER
MAX_HELD_RUNS_PER_KEY_PER_PRINTER = _MAX_HELD_RUNS_PER_KEY_PER_PRINTER
"""#277: at most this many runs of one printer wait (stopped, or for a confirmation); a sixth
discards the oldest (its waiting labels are cancelled with ``run_discarded``)."""


WAITING_RUN_PICTURES_TTL_S = 15 * 60
"""263-76: a run that waits for ``/continue`` this long drops the PNGs of its waiting labels;
the continue draws them again from the stored rows."""

QUEUED_RUN_RETRY_AFTER_S = 30
"""The ``Retry-After`` hint of a ``too-many-queued-runs`` answer (a run ends when it prints)."""


class TooManyQueuedRunsError(Exception):
    """263-76: the printer (``scope="printer"``) or the API key (``scope="key"``) already has
    ``limit`` tape runs in the queue."""

    def __init__(self, scope: Literal["printer", "key"], limit: int) -> None:
        super().__init__(f"At most {limit} queued tape runs per {scope}.")
        self.scope = scope
        self.limit = limit


@dataclass
class _RunSlot:
    """One place under the queued-run caps (263-76).

    ``pending``: claimed for a batch that is still being prepared (lookups, render, rows).
    Afterwards it follows ``run`` (a live tape run) or ``job_ids`` (a recovered batch): the slot
    counts while the run is held, or while any of its labels is not terminal or its terminal
    state could not be written (``_unpersisted``).
    """

    printer_id: UUID
    api_key_id: UUID | None
    pending: bool = False
    run: TapeRun | None = None
    job_ids: Sequence[str] = ()


_TERMINAL_JOB_STATES = frozenset({JobState.COMPLETED, JobState.FAILED, JobState.CANCELLED})
_BATCH_OPTION_KEYS = ("auto_cut", "high_resolution", "half_cut", "orientation")


def queued_options(payload: Mapping[str, Any]) -> dict[str, Any]:
    """The send options of a stored row that is queued again (a restart, a retry).

    The stored ``options``; a test label (#377) adds ``drawn_dpi``, the resolution it was
    drawn at (``test_label.dpi``), so the P-touch backend does not scale it a second time
    (whole-branch review 1.8.0, M3). The option is not stored in ``options`` itself, which
    1.7.x reads with a strict schema.
    """
    options = dict(payload.get("options") or {})
    stored = payload.get("test_label")
    if isinstance(stored, dict) and stored.get("dpi") is not None:
        options["drawn_dpi"] = int(stored["dpi"])
    return options


def _recovered_run_id(payload: Mapping[str, Any]) -> UUID | None:
    """The run a stored row belongs to (``tape_run.run_id``), or ``None`` (single label)."""
    tape_run = payload.get("tape_run")
    if not isinstance(tape_run, dict):
        return None
    try:
        return UUID(str(tape_run["run_id"]))
    except (KeyError, ValueError):
        return None


def _split(start: int, end: int) -> list[tuple[int, int]]:
    """``[start, end)`` in sub-jobs of at most ``MAX_LABELS_PER_TAPE_JOB``."""
    return [
        (s, min(s + MAX_LABELS_PER_TAPE_JOB, end))
        for s in range(start, end, MAX_LABELS_PER_TAPE_JOB)
    ]


class PrintQueue:
    """Per-printer async work queue with submit/pause/resume/cancel/retry."""

    def __init__(
        self,
        printers: list[_PrinterLike],
        on_state_change: _StateChangeCallback | None = None,
        store: JobStore | None = None,
        engine: LayoutEngine | None = None,
        on_pause_change: _PauseChangeCallback | None = None,
        page_printers: Sequence[PagePrinter] = (),
        page_runner: PageJobRunner | None = None,
        on_run_change: _RunChangeCallback | None = None,
    ) -> None:
        """Konstruktor.

        Args:
            printers: Liste der Drucker-Objekte (jeder mit ``id`` UUID und
                ``print_image`` Coroutine-Methode).
            on_state_change: Optionaler Callback für SSE-Events. Wird nach
                jeder Job-State-Transition aufgerufen; None deaktiviert das
                Callback ohne sonstige Seiteneffekte.
            store: JobStore für DB-Persistierung der Job-Transitionen.
                Default ist ``MemoryJobStore()`` für Backward-Compat mit
                Pre-Phase-2-Tests — Production-Code wired in Lifespan
                explizit ``SQLiteJobStore`` ein (Task 9).
            engine: LayoutEngine-Instanz für Recovery in start().
                Default ist eine neue ``LayoutEngine()`` — stateless, sicher
                als Singleton.
        """
        self._on_state_change = on_state_change
        self._on_pause_change = on_pause_change
        self._on_run_change = on_run_change
        self._pause_info: dict[UUID, PauseInfo] = {}
        self._store: JobStore = store if store is not None else MemoryJobStore()
        # #389: the colour the operator gave a roll, for the roll a job is sent to (the runtime
        # sets it to ``RollTracker.colour_of``).
        self._roll_colour: (
            Callable[[UUID, int | None, str | None], Awaitable[str | None]] | None
        ) = None
        self._engine: LayoutEngine = engine if engine is not None else LayoutEngine()
        self._printers: dict[UUID, _PrinterLike] = {p.id: p for p in printers}
        # D18: page printers (IPP) get their own queues and worker; tape printers keep theirs.
        self._page_printers: dict[UUID, PagePrinter] = {p.id: p for p in page_printers}
        self._page_runner: PageJobRunner = page_runner or PageJobRunner(
            store=self._store, notify=self._notify_page_change
        )
        # Per page printer: the job a pre-flight deferred, drained before queue.get().
        self._held: dict[UUID, PageJob | None] = dict.fromkeys(self._page_printers)
        # Per page printer: jobs the printer already holds after a restart; the worker
        # resumes their tracking before it takes anything else.
        self._to_resume: dict[UUID, list[PageJob]] = {}
        # Job ids waiting in ``_to_resume`` -> a cancel arrived before the tracking resumed.
        self._resuming: dict[UUID, bool] = {}
        all_ids = [*self._printers, *self._page_printers]
        # Queue type is Job | BatchJob | PageJob | None — None is the sentinel used by
        # stop() to wake workers that are blocked at queue.get().
        self._queues: dict[UUID, asyncio.Queue[Job | BatchJob | PageJob | None]] = {
            pid: asyncio.Queue() for pid in all_ids
        }
        self._worker_states: dict[UUID, PrinterWorkerState] = dict.fromkeys(
            all_ids, PrinterWorkerState.ACTIVE
        )
        self._worker_resume_events: dict[UUID, asyncio.Event] = {
            pid: asyncio.Event() for pid in all_ids
        }
        # All resume events start "set" so a never-paused worker doesn't block.
        for ev in self._worker_resume_events.values():
            ev.set()
        # Jobs this process tracks. A terminal job leaves it an hour after it finished
        # (``forget_job``, driven by ``job_retention.evict_finished`` from the cleanup task);
        # its row stays in the store, which is where the API reads it afterwards.
        self._jobs: dict[str, Job] = {}
        # Ids of jobs that ended in memory while the store write of that end failed: their row
        # may still be ``queued``, and the known id in ``_jobs`` is what keeps a later recovery
        # from printing them. They are never forgotten: the set lives as long as this process
        # (a restart recovers from the store, where such a row is then simply ``queued`` or
        # ``printing``) and grows only by failed store writes, so it stays small.
        self._unpersisted: set[str] = set()
        self._workers: dict[UUID, asyncio.Task[None]] = {}
        self._running: bool = False
        self._stopping: bool = False
        # #224: printers being removed at runtime. Their workers leave a taken job untouched
        # (it stays ``queued`` in the store) and exit; submits for them are refused.
        self._stopping_printers: set[UUID] = set()
        # A removal in progress, per printer: set when it is done (a second remove or an add
        # of the same id waits for it).
        self._removals: dict[UUID, asyncio.Event] = {}
        # An add (or start()'s recovery) in progress, per printer: a remove of the same id
        # waits for it, so it never purges a printer whose recovery or worker is still coming.
        self._adds: dict[UUID, asyncio.Event] = {}
        # #231: printers whose device was flagged as swapped. Sheet and calibration page jobs
        # for them are refused at submit and failed at dispatch. Kept by the identity sink,
        # loaded when a printer is attached; the page worker reads it without a database read.
        self._identity_holds: set[UUID] = set()
        # #277: tape runs that are printing, wait for a confirmation or stopped; a finished run
        # is forgotten.
        self._runs: dict[UUID, TapeRun] = {}
        # 263-76: the places under the queued-run caps, by run id (or claim token while pending).
        self._run_slots: dict[UUID, _RunSlot] = {}

    # --- identity hold (#231) -----------------------------------------------

    def set_identity_hold(self, printer_id: UUID, held: bool) -> None:
        """Hold (or release) sheet and calibration page jobs of *printer_id*.

        Held jobs already in the queue end ``failed`` with ``printer-identity-mismatch`` when
        the worker reaches them; jobs that are printing are not touched.
        """
        if held:
            self._identity_holds.add(printer_id)
        else:
            self._identity_holds.discard(printer_id)

    def is_identity_held(self, printer_id: UUID) -> bool:
        """True while the device behind *printer_id* is flagged as swapped."""
        return printer_id in self._identity_holds

    # --- lifecycle ----------------------------------------------------------

    async def start(self, initially_paused: Mapping[UUID, datetime] | None = None) -> None:
        """Start the workers, recover persisted jobs.

        *initially_paused* (printer id -> pause time) is applied BEFORE any worker
        task exists, so a printer the user stopped never prints a recovered job.
        """
        if self._running:
            return
        ids = list(self._queues)
        # No add can be running for a printer of this snapshot: an add of a known id is a no-op
        # or raises, and an add of an unknown id registers itself in ``_adds`` and, while the
        # queue is not running, returns without a real suspension (``pause_printer`` never
        # awaits). If ``pause_printer`` ever does, this assert is the first thing to fail.
        assert not (set(ids) & self._adds.keys()), "start() found a printer that is being added"
        # I-1: Race-Guard — sofort setzen bevor erster await, damit ein zweiter
        # gleichzeitiger start()-Aufruf am Guard oben scheitert.
        self._running = True
        # Each printer of the snapshot counts as "being added" until its worker exists: a
        # remove that lands during the recovery below waits instead of purging under it.
        starting = {pid: asyncio.Event() for pid in ids}
        self._adds.update(starting)
        try:
            for paused_id, since in (initially_paused or {}).items():
                if paused_id in self._worker_states:
                    # No real suspension here: state is set before any worker is created.
                    await self.pause_printer(paused_id, reason="user", source="user", since=since)
            # A PRINTING page job whose printer is not a page printer of this run (disabled,
            # deleted, or its backend changed) is not seen by the loop below: its outcome is
            # unknown, as it would be for a tape job (R1).
            for orphan in await self._store.list_page_jobs_in_flight():
                if orphan.printer_id not in self._page_printers:
                    await self._settle_unknown_page_job(orphan)
            # Phase 2 Recovery: unterbrochene PRINTING-Jobs markieren + QUEUED re-enqueuen,
            # one printer at a time (``_recover_printer``, shared with a runtime add). A
            # printer added while this runs is not in the snapshot: its add recovers it.
            for printer_id in ids:
                if printer_id in self._queues:  # not removed meanwhile
                    await self._recover_printer(printer_id)

            for printer_id in ids:
                if printer_id in self._workers or printer_id not in self._queues:
                    continue
                self._workers[printer_id] = asyncio.create_task(
                    self._worker_for(printer_id), name=f"printer-worker-{printer_id}"
                )
        except Exception:
            # I-1: Bei Recovery-Fehler _running zurücksetzen, damit ein erneuter
            # start()-Aufruf nicht am Guard scheitert.
            self._running = False
            raise
        finally:
            self._end_adds(starting)

    # --- membership (#224) --------------------------------------------------

    async def add_printer(
        self, printer: _PrinterLike, *, paused_since: datetime | None = None
    ) -> None:
        """Add a tape printer; on a running queue its jobs are recovered and it starts.

        *paused_since* is the persisted manual pause (``printer_state``); it is applied before
        anything of this printer can print. The same object again is a no-op; another object
        under a known id raises ``ValueError``.
        """
        await self._add(printer, page=False, paused_since=paused_since)

    async def add_page_printer(
        self, printer: PagePrinter, *, paused_since: datetime | None = None
    ) -> None:
        """Add a page (IPP) printer; see ``add_printer``."""
        await self._add(printer, page=True, paused_since=paused_since)

    async def _add(
        self, printer: _PrinterLike | PagePrinter, *, page: bool, paused_since: datetime | None
    ) -> None:
        printer_id = printer.id
        await self._await_membership(printer_id)
        # No await from here to the registration of ``_adds``: the checks below and the
        # claim are atomic against another add or a remove of the same id.
        known: _PrinterLike | PagePrinter | None = self._printers.get(
            printer_id
        ) or self._page_printers.get(printer_id)
        if known is not None:
            if known is printer and (printer_id in self._page_printers) == page:
                return
            raise ValueError(f"Another printer is registered under {printer_id}")
        adding = asyncio.Event()
        self._adds[printer_id] = adding
        try:
            await self._add_claimed(printer, printer_id, page=page, paused_since=paused_since)
        finally:
            self._end_adds({printer_id: adding})

    async def _add_claimed(
        self,
        printer: _PrinterLike | PagePrinter,
        printer_id: UUID,
        *,
        page: bool,
        paused_since: datetime | None,
    ) -> None:
        # Registered before the first await: a submit from here on is accepted; it waits in
        # the queue until the worker starts after the recovery.
        if page:
            self._page_printers[printer_id] = printer  # type: ignore[assignment]
            self._held[printer_id] = None
        else:
            self._printers[printer_id] = printer  # type: ignore[assignment]
        self._queues[printer_id] = asyncio.Queue()
        self._worker_states[printer_id] = PrinterWorkerState.ACTIVE
        resume = asyncio.Event()
        resume.set()
        self._worker_resume_events[printer_id] = resume
        try:
            # 1. the pause, so no recovered job can print
            if paused_since is not None:
                await self.pause_printer(
                    printer_id, reason="user", source="user", since=paused_since
                )
            if not self._running:
                return  # start() recovers and starts it
            # 2. recovery (fills ``_to_resume``), 3. the worker last: it takes ``_to_resume``
            # once, before its loop.
            await self._recover_printer(printer_id)
        except BaseException:
            self._purge(printer_id)
            raise
        self._workers[printer_id] = asyncio.create_task(
            self._worker_for(printer_id), name=f"printer-worker-{printer_id}"
        )
        # One turn of the loop: the worker runs up to its first wait before this add ends (and
        # before a concurrent add of the same printer, which waits for ``_adds``, returns).
        await asyncio.sleep(0)
        logger.info("Printer %s added to the running queue", printer_id)

    async def remove_printer(self, printer_id: UUID, timeout_s: float) -> None:
        """Remove a printer from the queue without losing its jobs.

        A job printing now may finish within *timeout_s*; past it the worker is cancelled: a
        tape job still printing ends interrupted (as after a restart), a page job at the
        printer stays ``printing`` and the next add resumes its tracking. Jobs waiting behind
        it are not printed: their rows stay ``queued`` and a later add recovers them. Removing
        an unknown printer is a no-op.
        """
        while True:
            pending = self._removals.get(printer_id)
            if pending is not None:
                await pending.wait()  # a removal of this id is running: it does the work
                return
            adding = self._adds.get(printer_id)
            if adding is None:
                break
            await adding.wait()  # let the add finish (recovery, worker), then remove it
        if printer_id not in self._queues:
            return
        done = asyncio.Event()
        self._removals[printer_id] = done
        self._stopping_printers.add(printer_id)
        try:
            # Wake the worker: out of the pause loop, or out of queue.get() (the sentinel
            # lies behind any waiting job; the worker sees the flag on whatever it takes).
            self._worker_resume_events[printer_id].set()
            self._queues[printer_id].put_nowait(None)
            task = self._workers.pop(printer_id, None)
            if task is not None:
                try:
                    await asyncio.wait({task}, timeout=timeout_s)
                finally:
                    if not task.done():
                        task.cancel()
                        await asyncio.gather(task, return_exceptions=True)
            await self._end_removed_in_flight(printer_id)
        finally:
            self._purge(printer_id)
            self._stopping_printers.discard(printer_id)
            del self._removals[printer_id]
            done.set()
        logger.info("Printer %s removed from the queue", printer_id)

    async def _end_removed_in_flight(self, printer_id: UUID) -> None:
        """End what the cancelled worker left PRINTING, as ``stop()`` and a restart do."""
        interrupted: list[Job] = []
        for job in list(self._jobs.values()):
            if job.printer_id != printer_id or job.state != JobState.PRINTING:
                continue
            if job.kind is not None:
                continue  # page job at the printer: the row stays ``printing``
            job.error_code = "interrupted"
            job.error_message = "Printer removed during job execution"
            job.error_msg = job.error_message
            with contextlib.suppress(InvalidStateTransitionError):
                JobStateMachine.transition(job, JobState.FAILED)
            interrupted.append(job)
        if interrupted:
            await self._store.mark_interrupted(printer_id)
            # The timeout can have cut the worker off before it took the row (``mark_printing``):
            # the job is failed in memory, so its row must be terminal too. A row left ``queued``
            # would be skipped by a later recovery (the id is known) and never end (263-11).
            for job in interrupted:
                row = await self._store.get(UUID(job.id))
                if row is not None and row.state == DbJobState.QUEUED.value:
                    await self._store.mark_failed_code(
                        UUID(job.id), "interrupted", job.error_message or "interrupted", None
                    )

    def _purge(self, printer_id: UUID) -> None:
        """Forget every per-printer entry; waiting jobs stay persisted as ``queued``."""
        for job_id, job in list(self._jobs.items()):
            if job.printer_id == printer_id and job.state in (
                JobState.QUEUED,
                JobState.PAUSED,
                JobState.PRINTING,
            ):
                self._resuming.pop(UUID(job_id), None)
                job._done_event.set()  # release wait_for_job(), as stop() does
                del self._jobs[job_id]
        self._queues.pop(printer_id, None)
        self._worker_states.pop(printer_id, None)
        self._worker_resume_events.pop(printer_id, None)
        self._pause_info.pop(printer_id, None)
        self._identity_holds.discard(printer_id)
        self._held.pop(printer_id, None)
        self._to_resume.pop(printer_id, None)
        # #277: a run of a removed printer cannot be confirmed or reprinted; its waiting labels
        # stay ``queued`` in the store and the next add fails them (they wait for a confirmation).
        for run_id, run in list(self._runs.items()):
            if run.printer_id == printer_id:
                del self._runs[run_id]
        for key, slot in list(self._run_slots.items()):
            if slot.printer_id == printer_id and not slot.pending:
                del self._run_slots[key]
        self._printers.pop(printer_id, None)
        self._page_printers.pop(printer_id, None)

    async def _await_membership(self, printer_id: UUID) -> None:
        """Wait until no add or remove of *printer_id* is in progress."""
        while True:
            busy = self._adds.get(printer_id) or self._removals.get(printer_id)
            if busy is None:
                return
            await busy.wait()

    def _end_adds(self, events: Mapping[UUID, asyncio.Event]) -> None:
        for printer_id, event in events.items():
            if self._adds.get(printer_id) is event:
                del self._adds[printer_id]
            event.set()

    def _removing(self, printer_id: UUID) -> bool:
        return printer_id in self._stopping_printers

    def _worker_for(self, printer_id: UUID) -> Coroutine[Any, Any, None]:
        """The worker coroutine of *printer_id* (D18: tape and page printers differ)."""
        if printer_id in self._page_printers:
            return self._page_worker(printer_id)
        return self._worker(printer_id)

    async def _recover_printer(self, printer_id: UUID) -> None:
        """Restart recovery of one printer, before its worker exists.

        Shared by ``start()`` and a runtime add (``_add``). It does not apply a pause: the
        caller does that first, so no recovered job can print on a printer the user stopped.
        The worker is created afterwards: ``_page_worker`` takes ``_to_resume`` once.
        """
        # mark_interrupted MUSS vor list_pending aufgerufen werden, damit die alten
        # PRINTING-*Tape*-Jobs NICHT in list_pending zurückkommen. PRINTING *page* jobs
        # bleiben (mark_interrupted lässt sie aus) und kommen zurück: _recover_page_jobs
        # nimmt sie auf und filtert den Rest nach QUEUED.
        interrupted = await self._store.mark_interrupted(printer_id)
        if interrupted > 0:
            logger.warning(
                "Recovery: %d PRINTING-Jobs auf Drucker %s als FAILED_RESTART markiert",
                interrupted,
                printer_id,
            )
        pending_db_jobs = await self._store.list_pending(printer_id)
        if printer_id in self._page_printers:  # D18: page jobs render at send time
            await self._recover_page_jobs(printer_id, pending_db_jobs)
            return
        # Queue entries in the original order. The rows of one run (``tape_run.run_id``) share
        # the entry of their first row and print as ONE batch (one pre-roll, 263-15/263-65);
        # a row without a run stays a single job.
        plan: list[Job | UUID] = []
        runs: dict[UUID, list[Job]] = {}
        recovered_keys: dict[UUID, UUID | None] = {}
        for db_job in pending_db_jobs:
            # S-1: StrEnum-Konsistenz — DbJobState.QUEUED.value statt String-Literal
            if db_job.state != DbJobState.QUEUED.value:
                continue
            # A row handed over via enqueue_persisted() before start() is
            # already known; enqueueing it again would print it twice.
            if str(db_job.id) in self._jobs:
                continue
            tape_run = db_job.payload.get("tape_run")
            if isinstance(tape_run, dict) and tape_run.get("awaits_confirmation"):
                # #277: the label belongs to a sub-job that starts only after the user confirms
                # it. That confirmation is not kept across a restart, so the label is never
                # printed on its own: it fails, and the user prints it again.
                await self._store.mark_failed(
                    db_job.id,
                    "tape_run_interrupted: the hub restarted while this label waited for a"
                    " confirmation; print it again",
                )
                continue
            # C-1/I-2: fehlerhafte/veraltete Rows dürfen die Recovery nicht abbrechen.
            # KeyError (fehlendes label_data/content_type), ValidationError
            # (ungültige Struktur), ValueError (ungültiger ContentType-Wert) →
            # Job FAILED markieren und mit dem nächsten Job weitermachen.
            # MED-1/R2-1: Webhook-generated jobs (spoolman/<id>, grocy/<id>) have
            # template_key but NO content_type/label_data/rendered_tape_mm in
            # their payload. Skip gracefully before attempting rerender.
            # R2-1: check all three required keys — a job with content_type +
            # label_data but missing rendered_tape_mm would still fail in
            # _rerender_from_db_payload; guard must cover the full set.
            _missing_keys = _REQUIRED_RERENDER_KEYS - db_job.payload.keys()
            if _missing_keys and db_job.payload.get("deferred") is True:
                # #281 R-281-11: a deferred job whose completion (preflight, tape, render)
                # a restart interrupted. It was never handed to the queue, so it ends once,
                # without a print.
                logger.info("Recovery: deferred job %s ends as failed_restart", db_job.id)
                await self._store.mark_queued_failed_restart(db_job.id, DEFERRED_INTERRUPTED)
                continue
            if _missing_keys:
                skip_msg = (
                    f"Recovery: Skipping job {db_job.id} — payload lacks "
                    f"{sorted(_missing_keys)} "
                    f"(template_key={db_job.template_key!r}). "
                    f"Legacy/webhook-generated jobs cannot be re-rendered."
                )
                logger.info(skip_msg)
                await self._store.mark_failed(
                    db_job.id,
                    f"recovery_skip_legacy_payload: {skip_msg}",
                )
                continue
            # #168: no render here. The worker draws the picture when it takes the job
            # (``_materialise``), so startup does not grow with the backlog; a render that
            # fails then fails only that job.
            wrapper = Job(
                id=str(db_job.id),
                printer_id=db_job.printer_id,
                rerender=self._lazy_render(db_job.payload),
                tape_mm=db_job.payload.get("tape_mm"),
                options=queued_options(db_job.payload),
            )
            self._jobs[str(db_job.id)] = wrapper
            run_id = _recovered_run_id(db_job.payload)
            if run_id is None:
                plan.append(wrapper)
            else:
                if run_id not in runs:
                    runs[run_id] = []
                    plan.append(run_id)
                    recovered_keys[run_id] = db_job.api_key_id
                runs[run_id].append(wrapper)
            logger.info(
                "Recovery: QUEUED-Job %s auf Drucker %s re-enqueued",
                db_job.id,
                printer_id,
            )
        for run_id, members in runs.items():
            # 263-76: a recovered run counts against its printer's cap until it is over.
            self._run_slots[run_id] = _RunSlot(
                printer_id=printer_id,
                api_key_id=recovered_keys.get(run_id),
                job_ids=[m.id for m in members],
            )
        for entry in plan:
            if isinstance(entry, UUID):
                await self._queues[printer_id].put(self._recovered_batch(printer_id, entry, runs))
            else:
                await self._queues[printer_id].put(entry)

    def _lazy_render(self, payload: Mapping[str, Any]) -> Callable[[], bytes]:
        """The deferred render of a recovered row (#168): PNG bytes of its stored payload.

        Blocking (render and encode); ``_materialise`` runs it in a thread. The payload is
        copied, so a later change to the row's dict does not reach the picture.
        """
        stored = dict(payload)

        def render() -> bytes:
            return _serialize_image_to_png(self._rerender_from_db_payload(stored))

        return render

    async def _materialise(self, job: Job) -> bool:
        """Give *job* its picture before it is taken; ``False`` when it must not be printed.

        A job that is no longer queued (cancelled before its turn) is not drawn. A job with a
        picture, or with neither a picture nor a renderer (a dropped picture: the caller handles
        it as before #168), is left as it is. Otherwise the recovered job is drawn now (#168).

        A render that raises fails the job, unless its state changed during the render (a
        cancel won): then nothing is written. The caller checks the state again, with no
        ``await`` before its ``PRINTING`` transition, so a cancel during the render is honoured.
        """
        if job.state != JobState.QUEUED:
            return False
        if job.image_payload is not None or job.rerender is None:
            return True
        try:
            job.image_payload = await asyncio.to_thread(job.rerender)
        except Exception as exc:
            # Read again after the await (mypy keeps the narrowing from the check above).
            state_now: JobState = job.state
            if state_now != JobState.QUEUED:
                return False  # cancelled (or paused) during the render: its state stands
            logger.warning(
                "Recovered job %s cannot be drawn (%s); it fails",
                job.id,
                exc.__class__.__name__,
                exc_info=True,
            )
            error = f"recovery_rerender_failed: {exc.__class__.__name__}"
            job.error_code = "recovery_rerender_failed"
            job.error_msg = error
            JobStateMachine.transition(job, JobState.FAILED)
            self._notify_state_change(
                job,
                JobState.QUEUED,
                JobState.FAILED,
                queue_depth=self._queue_depth(job.printer_id),
            )
            try:
                await self._store.mark_failed(UUID(job.id), error)
            except BaseException as write_exc:
                # The row stays ``queued``: drop the in-memory claim, or a recovery of this
                # printer after a remove and re-add would skip the row (its id is known). The
                # worker goes on; a cancel (removal timeout, stop) propagates.
                self._jobs.pop(job.id, None)
                if not isinstance(write_exc, Exception):
                    raise
                logger.exception("Recovered job %s: its failure could not be stored", job.id)
            return False
        return True

    def _recovered_batch(
        self, printer_id: UUID, run_id: UUID, runs: Mapping[UUID, Sequence[Job]]
    ) -> Job | BatchJob:
        """The queue entry of a recovered run: a batch, or the plain job when it has one label.

        Options are the four a batch print takes (as ``PrintService`` passes them), read from
        the first row: the rows of a run share them. Not a continuable run: the labels that
        waited for a confirmation failed in the loop above, so no sub-job follows.
        """
        members = runs[run_id]
        if len(members) == 1:
            return members[0]
        first = members[0]
        options = {
            key: first.options[key]
            for key in _BATCH_OPTION_KEYS
            if first.options.get(key) is not None
        }
        return BatchJob(
            batch_id=run_id,
            printer_id=printer_id,
            image_payloads=[m.image_payload or b"" for m in members],
            job_ids=[UUID(m.id) for m in members],
            tape_mm=first.tape_mm or 0,
            options=options,
        )

    async def _recover_page_jobs(self, printer_id: UUID, pending: list[DbJob]) -> None:
        """Restart recovery of one page printer's jobs.

        In-flight (PRINTING) jobs are untouched by ``mark_interrupted``: one with an IPP job
        id is handed to the worker for resumed tracking; one without may have been taken by
        the printer (the upload was under way), its outcome is unknown. QUEUED jobs are
        re-enqueued from their payload (rendered at send, not here).
        """
        await self._recover_in_flight_page_jobs(printer_id)
        for db_job in pending:
            if db_job.state != DbJobState.QUEUED.value or str(db_job.id) in self._jobs:
                continue
            if _is_deferred_sheet_label(db_job.payload):
                await self._end_deferred_sheet_label(db_job.id)
                continue
            try:
                payload = PagePayload.model_validate(db_job.payload)
            except ValueError:
                logger.warning("Recovery: page job %s has an invalid payload", db_job.id)
                await self._store.mark_failed(db_job.id, "recovery_invalid_page_payload")
                continue
            if not await self._may_recover_page_job(db_job.id, payload):
                continue
            job = self._new_page_job(db_job.id, printer_id, payload)
            await self._queues[printer_id].put(
                PageJob(job=job, payload=payload, api_key_id=db_job.api_key_id)
            )
            logger.info("Recovery: page job %s re-enqueued on %s", db_job.id, printer_id)

    async def _end_deferred_sheet_label(self, job_id: UUID) -> None:
        """A Grocy sheet label a restart or a re-wire caught before its hand-off (R-281-16).

        It ends ``failed`` with ``deferred_interrupted``, not ``failed_restart``: the page was
        never sent, and the sweep reads ``failed_restart`` as "maybe printed". The outcome
        handler frees the cell it reserved (never started).
        """
        logger.warning("Recovery: Grocy sheet label %s was not handed off; ended", job_id)
        await self._store.mark_failed_code(
            job_id,
            DEFERRED_INTERRUPTED,
            "The hub stopped before the label was handed to the printer.",
            None,
            result={"phase": "ended", "started": False},
        )
        await notify_ended(
            "sheet_page", job_id, state="failed", started=False, error_code=DEFERRED_INTERRUPTED
        )

    async def _may_recover_page_job(self, job_id: UUID, payload: PagePayload) -> bool:
        """The kind's owner agrees that a ``queued`` row prints after a restart (263-47).

        A sheet page prints only onto cells that are still reserved for it: cells freed while
        its end could not be written may carry another print's labels by now. Refused: the row
        ends ``failed`` (never started; the outcome handler frees what is left of it). A check
        that raises leaves the row ``queued`` and unprinted; the next start asks again.
        """
        try:
            allowed = await may_recover(payload.kind, job_id, payload)
        except Exception as exc:
            logger.error(
                "Recovery: page job %s not re-enqueued, its check failed (%s)",
                job_id,
                type(exc).__name__,
            )
            return False
        if allowed:
            return True
        logger.warning("Recovery: page job %s refused: %s", job_id, _RECOVERY_REFUSED)
        await self._store.mark_failed_code(
            job_id,
            _RECOVERY_REFUSED_CODE,
            _RECOVERY_REFUSED,
            None,
            result={"phase": "ended", "started": False},
        )
        await notify_ended(
            payload.kind, job_id, state="failed", started=False, error_code=_RECOVERY_REFUSED_CODE
        )
        return False

    async def _recover_in_flight_page_jobs(self, printer_id: UUID) -> None:
        resumable: list[PageJob] = []
        for row in await self._store.list_page_jobs_in_flight(printer_id):
            result = dict(row.result or {})
            ipp_job_id = result.get("ipp_job_id")
            try:
                payload = PagePayload.model_validate(row.payload)
            except ValueError:
                payload = None
            # "uploading" is an unknown outcome even if the hub never saw the printer accept
            # the document: it may have (R1). Same for a job without an IPP job id.
            if (
                payload is None
                or result.get("phase") == "uploading"
                or not isinstance(ipp_job_id, int)
                or isinstance(ipp_job_id, bool)
            ):
                await self._settle_unknown_page_job(row)
                continue
            job = self._new_page_job(row.id, printer_id, payload)
            JobStateMachine.transition(job, JobState.PRINTING)
            resumable.append(PageJob(job=job, payload=payload, resume_result=result))
            self._resuming[row.id] = False
            logger.info("Recovery: page job %s on %s resumes tracking", row.id, printer_id)
        self._to_resume[printer_id] = resumable

    async def settle_page_jobs_in_flight(self, printer_id: UUID) -> int:
        """End the PRINTING page jobs of *printer_id* as unknown when it is no page printer.

        A page printer re-wired as a tape printer at runtime (#224) never resumes the tracking
        of a page job the printer may still hold: ``start()`` settles such a job at the next
        restart (an orphan of a non-page printer); this does it at once. A no-op while
        *printer_id* is a page printer. Returns the number of jobs settled.
        """
        if printer_id in self._page_printers:
            return 0
        rows = await self._store.list_page_jobs_in_flight(printer_id)
        for row in rows:
            await self._settle_unknown_page_job(row)
        return len(rows)

    async def _settle_unknown_page_job(self, row: DbJob) -> None:
        """A page job that may or may not have printed: ``failed_restart`` and ``on_unknown``."""
        logger.warning("Recovery: page job %s has an unknown outcome", row.id)
        await self._store.mark_failed_restart(row.id, "page_outcome_unknown")
        kind = str((row.payload or {}).get("kind"))
        try:
            async with asyncio.timeout(_ON_UNKNOWN_TIMEOUT_S):
                await outcome_handler(kind).on_unknown(row.id)
        except Exception:
            logger.exception("Page outcome handler on_unknown failed for job %s", row.id)

    def _rerender_from_db_payload(self, payload: dict[str, Any]) -> Image.Image:
        """Reconstruct a PIL Image from a stored job payload.

        Used during startup recovery for QUEUED jobs persisted before crash.
        The payload was produced by PrintService.submit_print_job (Task 15)
        and contains content_type, rendered_tape_mm, and label_data snapshot.
        A test label (#377) carries ``test_label`` and is drawn by its own renderer; a test job
        stored before #377 has none and re-renders through the layout engine as before.

        Raises:
            KeyError: wenn ``label_data`` oder ``content_type`` fehlt.
            ValidationError: wenn ``label_data`` nicht in LabelData passt.
            ValueError: wenn ``content_type`` kein gültiger ContentType-Wert ist.
        """
        from app.schemas.content_type import ContentType, spool_kind
        from app.schemas.label_data import LabelData
        from app.schemas.label_layout import LabelOrientation, QlLayoutPreset

        if "test_label" in payload:
            # #377: the test label has its own renderer; text, band and DPI are stored with it.
            from app.services.test_label import TapeBand, TapeTestText, render_test_label

            stored = payload["test_label"]
            return render_test_label(
                int(payload["rendered_tape_mm"]),
                TapeTestText.from_payload(stored),
                TapeBand(int(stored["px"]), int(stored["dpi"])),
            )

        label_data = LabelData(**payload["label_data"])
        content_type = ContentType(payload["content_type"])
        tape_mm = int(payload["rendered_tape_mm"])
        # #258: jobs store the orientation/preset they were rendered with; jobs queued before
        # #258 have none and get the tape default (their options carry no orientation, so the
        # QL backend falls back to its size heuristic, which fits that default).
        options = payload.get("options") or {}
        orientation = options.get("orientation")
        preset = options.get("layout_preset")
        image = self._engine.render(
            tape_mm=tape_mm,
            content_type=content_type,
            data=label_data,
            orientation=LabelOrientation(orientation) if orientation else None,
            preset=QlLayoutPreset(preset) if preset else None,
        )
        kind = spool_kind(content_type)
        if kind is not None:
            # #346: rendered in its tape's own direction; turned for the batch's direction
            # exactly as the first try did (recovery, re-send and retry alike). A stored
            # ``spool_swatch`` job re-renders as the Swatch label again (#503).
            from app.services.spool_label.orientation import spool_label_for_batch

            image = spool_label_for_batch(
                image,
                LabelOrientation(orientation) if orientation else None,
                tape_mm=tape_mm,
                kind=kind,
            )
        return image

    async def stop(self, timeout_s: float = 30.0) -> None:
        """Stop all workers.

        Workers are signalled to exit and given up to *timeout_s* seconds to
        finish the job they are currently printing. After the timeout, they are
        cancelled forcibly — that leaves the printer in an undefined state for
        that one job. Callers should pass enough timeout to cover a normal
        print.

        After all workers have stopped (gracefully or via cancellation), any
        job still in PRINTING state is transitioned to FAILED with
        error_code='shutdown' and its _done_event is set. This releases any
        caller blocked in wait_for_job() so they receive a FAILED result
        immediately instead of hanging until their own timeout fires.
        """
        self._stopping = True
        # Wake up any worker waiting on a paused resume event so it sees the
        # stop signal.
        for ev in self._worker_resume_events.values():
            ev.set()
        # Put a sentinel (None) onto each queue so workers blocked at queue.get()
        # wake up and see the stop flag.
        for q in self._queues.values():
            await q.put(None)
        # D18: a page worker may be tracking a job at the printer, which can take minutes.
        # The printer keeps the job; it is cancelled here at once instead of being waited
        # for; the next start() resumes the tracking (``_resume_page_jobs``).
        for printer_id in self._page_printers:
            page_task = self._workers.get(printer_id)
            if page_task is not None and not page_task.done():
                page_task.cancel()
        if self._workers:
            try:
                await asyncio.wait_for(
                    asyncio.gather(*self._workers.values(), return_exceptions=True),
                    timeout=timeout_s,
                )
            except TimeoutError:
                for task in self._workers.values():
                    if not task.done():
                        task.cancel()
                await asyncio.gather(*self._workers.values(), return_exceptions=True)
        self._workers.clear()
        self._running = False
        self._stopping = False

        # Release any wait_for_job() callers that are still waiting on a
        # PRINTING job whose worker was cancelled before completion.
        # Transition those jobs to FAILED so their _done_event is set.
        for job in list(self._jobs.values()):
            if job.state == JobState.PRINTING and job.kind is not None:
                # Page job at the printer: the row stays ``printing`` (the printer may
                # still print it); only the in-memory waiters are released.
                job._done_event.set()
                continue
            if job.state == JobState.PRINTING:
                job.error_code = "shutdown"
                job.error_message = "Print queue stopped during job execution"
                job.error_msg = job.error_message  # keep legacy field in sync (see line 466)
                try:
                    JobStateMachine.transition(job, JobState.FAILED)
                    try:
                        await self._store.mark_failed(UUID(job.id), "shutdown")
                    except BaseException:
                        self._unpersisted.add(job.id)
                        raise
                except InvalidStateTransitionError:
                    # Defensive: job already moved to a terminal state by the
                    # worker — just ensure _done_event is set.
                    job._done_event.set()
                logger.warning(
                    "Job %s left in PRINTING state after stop(); marked FAILED(shutdown)",
                    job.id,
                )

    # --- job CRUD -----------------------------------------------------------

    async def submit(
        self,
        printer_id: UUID,
        image: Image.Image,
        tape_mm: int,
        **options: Any,
    ) -> str:
        self._require_tape(printer_id)
        payload = await asyncio.to_thread(_serialize_image_to_png, image)
        job = Job(
            id=str(uuid.uuid4()),
            printer_id=printer_id,
            image_payload=payload,
            tape_mm=tape_mm,
            options=dict(options),
        )
        self._jobs[job.id] = job
        await self._queues[printer_id].put(job)
        logger.info("Job %s queued on %s", job.id, printer_id)
        # No _notify_state_change here: submit() sets the initial state to QUEUED
        # (the default), so there is no real state *transition* to report.
        # Calling _notify_state_change with from_state==to_state==QUEUED would
        # emit a fake job.state_changed event on the EventBus and pollute the SSE
        # stream with spurious HTMX sse-swap updates (bot-review Finding F1).
        return job.id

    async def submit_with_id(
        self,
        job_id: UUID,
        printer_id: UUID,
        image: Image.Image,
        tape_mm: int,
        **options: Any,
    ) -> UUID:
        """Phase 2: Wie submit(), aber mit extern erzeugter job_id.

        Wird von PrintService genutzt, der die DB-Row zuerst anlegt (via
        store.save_queued) und die resultierende UUID hier weitergibt.
        Gibt die job_id unverändert zurück.
        """
        self._require_tape(printer_id)
        if str(job_id) in self._jobs:
            # The caller saved the row before this call; an add's recovery (or start()) read
            # it in between and already queued it from its payload. Queuing it again would
            # replace the in-memory job: the label prints once, but the caller's job would
            # end ``cancelled_before_print`` (the row's pick-up refuses the second copy).
            return job_id
        # Register BEFORE the first await: the caller has already persisted the row as
        # QUEUED, so from now on a cancel/clear can arrive.  If the queue did not track
        # the job yet it would only touch the DB row, answer success, and the job would
        # then be registered and printed anyway (audit R3-1).  The image is attached
        # after the (threaded) serialisation.
        job = Job(
            id=str(job_id),
            printer_id=printer_id,
            tape_mm=tape_mm,
            options=dict(options),
        )
        self._jobs[str(job_id)] = job
        try:
            job.image_payload = await asyncio.to_thread(_serialize_image_to_png, image)
        except BaseException:
            self._drop_unqueued(job)
            raise
        if job.state != JobState.QUEUED:
            return job_id  # cancelled while serialising; cancel() already persisted that
        await self._queues[printer_id].put(job)
        logger.info("Job %s (extern-id) queued on %s", job_id, printer_id)
        return job_id

    async def enqueue_batch(
        self,
        *,
        printer_id: UUID,
        images: list[Image.Image],
        job_ids: list[UUID],
        tape_mm: int,
        options: dict[str, Any],
        run_id: UUID | None = None,
        slot: UUID | None = None,
    ) -> UUID:
        """Submit N images as one tape run (#277): sub-jobs of at most 50, groups of 10.

        Only the first sub-job is queued; each further one waits for ``confirm_run``. *run_id*
        names the run (the API's batch id); a new id is made when it is left out. *slot* is the
        claim of ``claim_run_slot`` (263-76): the run takes it over; without one the run still
        counts against its printer's cap. The same image object (the copies of one item) is
        encoded once, and its labels share that PNG.

        Args:
            printer_id: Target printer (must be registered in self._queues).
            images: PIL Images in print order, len(images) >= 1.
            job_ids: Pre-allocated job UUIDs, one per image. Must be len(images) long.
            tape_mm: Shared tape width (12/18/24/62).
            options: Collective options (auto_cut, high_resolution, half_cut).

        Returns:
            batch_id: New UUID identifying this batch.

        Raises:
            KeyError: unknown printer_id.
            ValueError: len(images) != len(job_ids), or len(images) == 0.
        """
        self._require_tape(printer_id)
        if not images:
            raise ValueError("enqueue_batch requires at least one image")
        if len(images) != len(job_ids):
            raise ValueError(f"images and job_ids length mismatch: {len(images)} vs {len(job_ids)}")

        # Gemini-Review G1 (PR #106): In-Memory Job-Registrierung pro item.
        # OHNE diese Schleife wirft get(job_id)/wait_for_job KeyError, weil
        # die individuellen Jobs nie in self._jobs landen. SSE-Frontend und
        # Hangar-Polling brauchen pro-Item-Job-Records (alle teilen das BatchJob
        # als Owner, aber jeder Job hat eigene id/state/_done_event).
        #
        # Registered BEFORE the first await (audit R3-1): the rows are already QUEUED
        # in the DB, so a cancel/clear during the serialisation below must reach the
        # in-memory jobs instead of only the DB.  The images are attached afterwards.
        registered: list[Job] = []  # jobs this call creates; claimed ones are not ours
        for jid in job_ids:
            if str(jid) in self._jobs:
                # Recovery already queued this row (see submit_with_id): the batch shares
                # the in-memory job, whichever entry reaches the worker first prints it.
                continue
            job = Job(
                id=str(jid),
                printer_id=printer_id,
                tape_mm=tape_mm,
                options=dict(options),
            )
            self._jobs[str(jid)] = job
            registered.append(job)

        # Gemini-Review G1 (PR #106): Parallel PNG-Serialisierung; 263-76: once per distinct
        # image, so the copies of an item share one PNG.
        distinct: dict[int, int] = {}
        unique: list[Image.Image] = []
        for img in images:
            if id(img) not in distinct:
                distinct[id(img)] = len(unique)
                unique.append(img)
        try:
            encoded = await asyncio.gather(
                *[asyncio.to_thread(_serialize_image_to_png, img) for img in unique]
            )
            payloads = [encoded[distinct[id(img)]] for img in images]
        except BaseException:
            for job in registered:
                self._drop_unqueued(job)
            raise
        by_id = {own.id: own for own in registered}
        for jid, payload in zip(job_ids, payloads, strict=True):
            if (own := by_id.get(str(jid))) is not None:
                own.image_payload = payload

        batch_id = run_id or uuid4()
        keys = [str(jid) for jid in job_ids]
        run = TapeRun(
            run_id=batch_id,
            printer_id=printer_id,
            tape_mm=tape_mm,
            options=dict(options),
            job_ids=keys,
            payloads=dict(zip(keys, payloads, strict=True)),
            sub_jobs=_split(0, len(keys)),
        )
        if printer_id not in self._queues or self._removing(printer_id):
            raise KeyError(f"Unknown printer: {printer_id}")  # removed while serialising
        self._runs[batch_id] = run
        # No await from here: the claim becomes the run's place under the caps (263-76).
        claim = self._run_slots.pop(slot, None) if slot is not None else None
        run.api_key_id = claim.api_key_id if claim is not None else None
        self._run_slots[batch_id] = _RunSlot(
            printer_id=printer_id, api_key_id=run.api_key_id, run=run
        )
        self._queues[printer_id].put_nowait(self._sub_job(run))
        logger.info(
            "Batch %s queued on %s with %d items in %d sub-jobs",
            batch_id,
            printer_id,
            len(images),
            len(run.sub_jobs),
        )
        return batch_id

    def _sub_job(self, run: TapeRun) -> BatchJob:
        """The queue item of the run's current sub-job."""
        start, end = run.sub_jobs[run.current]
        ids = run.job_ids[start:end]
        return BatchJob(
            batch_id=run.run_id,
            printer_id=run.printer_id,
            image_payloads=[run.payloads[j] for j in ids],
            job_ids=[UUID(j) for j in ids],
            tape_mm=run.tape_mm,
            options=dict(run.options),
            run_id=run.run_id,
            part=run.current,
        )

    # --- tape runs (#277) ---------------------------------------------------

    def run_info(self, run_id: UUID) -> RunInfo | None:
        """The state of a tape run, or ``None`` when it is finished or unknown."""
        run = self._runs.get(run_id)
        if run is None:
            return None
        unknown = run.unknown if run.stop_kind == "unknown" else None
        reprint = run.unknown if run.state == "stopped" else None
        return RunInfo(
            run_id=run.run_id,
            printer_id=run.printer_id,
            state="printing" if run.state == "reprinting" else run.state,
            current_sub_job=run.current + 1,
            sub_jobs=len(run.sub_jobs),
            sub_job_size=MAX_LABELS_PER_TAPE_JOB,
            sub_job_starts=[start for start, _ in run.sub_jobs],
            job_ids=list(run.job_ids),
            confirmed_job_ids=list(run.confirmed),
            unknown_from=None if unknown is None else unknown[0] + 1,
            unknown_to=None if unknown is None else unknown[1],
            stop_code=run.stop_code,
            stop_kind=run.stop_kind if run.state == "stopped" else None,
            reprint_from=None if reprint is None else reprint[0] + 1,
            reprint_to=None if reprint is None else reprint[1] + 1,
            api_key_id=run.api_key_id,
        )

    def _notify_run_change(self, run: TapeRun, state: str) -> None:
        """Tell the callback that a run entered or left the held list (never raises)."""
        if self._on_run_change is None:
            return
        try:
            self._on_run_change(run.run_id, run.printer_id, state)
        except Exception:
            logger.exception("on_run_change callback raised for run=%s (%s)", run.run_id, state)

    def _live_run(self, run_id: UUID) -> TapeRun:
        run = self._runs.get(run_id)
        if run is None or run.printer_id not in self._queues or self._removing(run.printer_id):
            raise KeyError(f"Unknown run: {run_id}")
        return run

    async def confirm_run(self, run_id: UUID) -> RunInfo:
        """Start the next sub-job of a run that waits for the user's confirmation.

        Raises:
            KeyError: the run is unknown or finished, or its printer is gone.
            RunStateError: ``run_not_awaiting_confirmation``.
        """
        run = self._live_run(run_id)
        while True:
            if run.state != "awaiting_confirmation":
                raise RunStateError(
                    "run_not_awaiting_confirmation", "The run does not wait for a confirmation."
                )
            start, end = run.sub_jobs[run.current]
            missing = [k for k in run.job_ids[start:end] if k not in run.payloads]
            if not missing:
                break
            # 263-76: the pictures were dropped while the run waited; draw them again. The run
            # can change across the awaits: it is looked up and checked again afterwards.
            drawn = await self._redraw(missing)
            run = self._live_run(run_id)
            for key, picture in drawn.items():
                if key in run.job_ids:
                    run.payloads.setdefault(key, picture)
        # No await from the check to the put: two confirmations cannot both start the sub-job.
        run.state = "printing"
        run.held_since = None
        self._queues[run.printer_id].put_nowait(self._sub_job(run))
        self._notify_run_change(run, "printing")
        logger.info("Run %s: sub-job %d confirmed", run_id, run.current + 1)
        info = self.run_info(run_id)
        assert info is not None
        return info

    async def reprint_from(self, run_id: UUID, label: int) -> ReprintResult:
        """Re-queue label *label* (1-based) to the end of the unknown group, plus every label
        that was not started, after the user fixed the tape.

        The labels before *label* in the unknown group count as printed (the user says so). The
        re-queued labels are new jobs with the stored payloads of the old ones, split into
        sub-jobs again; the first starts at once (this call is the go-ahead), and a printer the
        tape end paused is resumed. A manual pause stays.

        Raises:
            KeyError: the run is unknown or finished, or its printer is gone.
            RunStateError: ``run_not_stopped``, ``label_out_of_range``.
        """
        printer_id = self._live_run(run_id).printer_id
        # I2: hold the printer's membership while the rows are written: a removal waits for the
        # reprint (and an add or removal in progress is waited for first), so no new job can be
        # registered for a printer that is purged meanwhile.
        await self._await_membership(printer_id)
        run = self._live_run(run_id)  # gone or removed while waiting: KeyError
        # No await from here to the claims below: the checks and both claims are atomic.
        if run.state != "stopped" or run.unknown is None:
            raise RunStateError("run_not_stopped", "The run has not stopped.")
        start, end = run.unknown
        if not start + 1 <= label <= end + 1:
            raise RunStateError(
                "label_out_of_range",
                f"Reprint from label {start + 1} to {end + 1}.",
            )
        idx = label - 1
        tail = [j for j in run.job_ids[idx:] if j in run.reprintable]
        run.state = "reprinting"  # no second reprint, confirm or discard of this run
        holding = asyncio.Event()
        self._adds[printer_id] = holding
        new_ids: list[str] = []
        skipped: list[str] = []
        try:
            for old in tail:
                row = await self._store.get(UUID(old))
                if row is None:
                    skipped.append(old)  # evicted: nothing left to print it from (M6)
                    continue
                new_id = uuid4()
                payload = dict(row.payload)
                # #389: the reprint records the roll it is sent to, never the source's.
                payload.pop("loaded_roll", None)
                # The reprint repeats its own source, like every retry; a ``retry_of`` copied
                # from the source (itself a retry) would name the wrong job.
                payload["retry_of"] = old
                payload["tape_run"] = {
                    "run_id": str(run.run_id),
                    "awaits_confirmation": len(new_ids) >= MAX_LABELS_PER_TAPE_JOB,
                    "reprint_of": old,
                }
                # R1-3 (audit 1.8.0 run 1): a code stored under an internal base follows the web
                # address set since (ADR 0033). The run's picture carries the old code, so such a
                # label is drawn again from its rebased payload; the others keep their picture.
                picture = await self._reprint_picture(run, old, payload)
                job = Job(
                    id=str(new_id),
                    printer_id=run.printer_id,
                    image_payload=picture.image,
                    tape_mm=run.tape_mm,
                    options=dict(run.options),
                )
                self._jobs[job.id] = job
                new_ids.append(job.id)
                await self._store.save_queued(
                    DbJob(
                        id=new_id,
                        printer_id=row.printer_id,
                        template_key=row.template_key,
                        payload=picture.payload,
                        api_key_id=row.api_key_id,
                        source_ip=row.source_ip,
                    )
                )
                if job.state == JobState.CANCELLED:
                    # Cancelled while its row was saved (263-75): the cancel found no row, the
                    # save has just written ``queued``. Persist it, or a restart prints it.
                    await self._store.mark_cancelled(new_id)
                run.payloads[job.id] = picture.image
        except BaseException:
            # Nothing of the reprint stays behind: the new jobs leave memory and their rows are
            # cancelled, so no recovery ever prints them. The run is stopped as before.
            for key in new_ids:
                self._jobs.pop(key, None)
                run.payloads.pop(key, None)
            # Every row this reprint may have written, the one whose save failed included.
            for key in new_ids:
                with contextlib.suppress(Exception):
                    await self._store.mark_cancelled(UUID(key))
            run.state = "stopped"
            raise
        finally:
            self._end_adds({printer_id: holding})
        confirmed = (
            [j for j in run.job_ids[start:idx] if j in run.reprintable]
            if run.stop_kind == "unknown"
            else []
        )
        run.confirmed.extend(confirmed)
        self._drop_pictures(run, run.job_ids[start:])  # copied to the new jobs, or not needed
        first = run.sub_jobs[run.current][0]
        prefix = run.sub_jobs[: run.current] + ([(first, idx)] if idx > first else [])
        run.job_ids = run.job_ids[:idx] + new_ids
        run.sub_jobs = prefix + _split(idx, len(run.job_ids))
        run.current = len(prefix)
        run.unknown = None
        run.stop_code = None
        run.stop_kind = None
        run.reprintable = set()
        run.held_since = None
        if run.current >= len(run.sub_jobs):  # nothing left to print
            del self._runs[run_id]
            self._notify_run_change(run, "finished")
        else:
            run.state = "printing"
            self._queues[run.printer_id].put_nowait(self._sub_job(run))
            self._notify_run_change(run, "printing")
        info = self._pause_info.get(run.printer_id)
        if self.is_paused(run.printer_id) and info is not None and info.source == "printer_error":
            await self.resume_printer(run.printer_id)
        logger.info("Run %s: reprint from label %d, %d labels", run_id, label, len(new_ids))
        return ReprintResult(
            new_job_ids=[UUID(j) for j in new_ids],
            confirmed_job_ids=[UUID(j) for j in confirmed],
            job_ids=list(run.job_ids),
            skipped_job_ids=[UUID(j) for j in skipped],
            all_confirmed_job_ids=[UUID(j) for j in run.confirmed],
        )

    async def discard_run(self, run_id: UUID, *, code: str = "run_discarded") -> None:
        """Give up a run that waits: its waiting labels are cancelled, the run is forgotten.

        A run that waits for a confirmation cancels the labels of its later sub-jobs (error code
        *code*, an event each). A stopped run's labels have failed already; it only frees them
        (and the pictures it holds). A printing run cannot be discarded.

        Raises:
            KeyError: the run is unknown or finished, or its printer is gone.
            RunStateError: ``run_not_held`` (the run is printing).
        """
        run = self._live_run(run_id)
        if run.state not in ("awaiting_confirmation", "stopped"):
            raise RunStateError("run_not_held", "Only a stopped or waiting run can be discarded.")
        cancelled = self._discard_now(run, code)
        # A client that goes away still gets every row written; a store error reaches the route
        # (5xx, as before) only after the other rows are written (#347 round 4).
        await self._persist_through_cancel(lambda: self._persist_each_cancelled(cancelled))

    def _discard_now(self, run: TapeRun, code: str) -> list[Job]:
        """The in-memory part of ``discard_run`` (no await): forget the held *run*, cancel its
        waiting labels. Returns the cancelled jobs; the caller writes them (``_persist_cancelled``).
        """
        # No await until the run is forgotten: a confirm or reprint after this sees no run.
        del self._runs[run.run_id]
        self._notify_run_change(run, "discarded")
        cancelled: list[Job] = []
        if run.state == "awaiting_confirmation":
            start = run.sub_jobs[run.current][0]
            for key in run.job_ids[start:]:
                job = self._jobs.get(key)
                if job is None or job.state != JobState.QUEUED:
                    continue
                JobStateMachine.transition(job, JobState.CANCELLED)
                # The code lives in memory only: ``mark_cancelled`` stores no reason, and the row
                # has no code field (only ``error`` text, which cancelled rows leave empty).
                # Storing it would change the store contract; after a restart the row still says
                # ``cancelled`` (#347 re-review 3 N3).
                job.error_code = code
                job.error_message = "The waiting part of the print was discarded."
                job.error_msg = job.error_message
                cancelled.append(job)
        for job in cancelled:
            depth = self._queue_depth(run.printer_id)
            self._notify_state_change(job, JobState.QUEUED, JobState.CANCELLED, queue_depth=depth)
        self._drop_pictures(run, run.job_ids)
        logger.warning(
            "Run %s on %s discarded (%s): %d waiting labels cancelled",
            run.run_id,
            run.printer_id,
            code,
            len(cancelled),
        )
        return cancelled

    async def _persist_cancelled(self, jobs: Sequence[Job]) -> None:
        for job in jobs:
            await self._store.mark_cancelled(UUID(job.id))

    async def _persist_each_cancelled(self, jobs: Sequence[Job]) -> None:
        """Write every row of *jobs* ``cancelled`` (already cancelled in memory), past a failing
        one; then raise the first store error. A failed label is kept as unpersisted (its id stays
        known, so this process never forgets or prints it); a later successful write clears it.
        Safe to repeat (``_persist_through_cancel``): ``mark_cancelled`` leaves a written row.
        """
        first: Exception | None = None
        for job in jobs:
            try:
                await self._store.mark_cancelled(UUID(job.id))
            except Exception as exc:
                self._unpersisted.add(job.id)
                first = first or exc
            else:
                self._unpersisted.discard(job.id)
        if first is not None:
            raise first

    async def _persist_discarded(
        self, run_id: UUID | None, jobs: Sequence[Job], *, keep_original: bool
    ) -> None:
        """Write the rows of labels the held limit discarded (already cancelled in memory).

        A cancel during the write still finishes it (``_persist_through_cancel``). A store error
        is logged with the run and the count, never raised: the caller's own outcome stands.
        *keep_original*: the caller is handling another exception and re-raises it, so a cancel
        that lands here is swallowed instead of replacing it; otherwise the cancel propagates.
        """
        try:
            await self._persist_through_cancel(lambda: self._persist_cancelled(jobs))
        except Exception:
            logger.warning(
                "Run %s: %d cancelled labels of discarded runs could not be stored",
                run_id,
                len(jobs),
                exc_info=True,
            )
        except asyncio.CancelledError:
            if not keep_original:
                raise

    def _drop_pictures(self, run: TapeRun | None, keys: Sequence[str]) -> None:
        """Forget the PNG of these labels: in the run and on their in-memory jobs (#277 N2).

        A retry through the API re-renders from the stored row; nothing reads the picture of a
        printed, discarded or reprinted label again.
        """
        for key in keys:
            if run is not None:
                run.payloads.pop(key, None)
            job = self._jobs.get(key)
            if job is not None and job.state in (
                JobState.COMPLETED,
                JobState.FAILED,
                JobState.CANCELLED,
            ):
                job.image_payload = None

    def held_runs(self, printer_id: UUID | None = None) -> list[RunInfo]:
        """The runs that wait (stopped, or for a confirmation), oldest first."""
        held = [
            r
            for r in self._runs.values()
            if r.state in ("awaiting_confirmation", "stopped")
            and (printer_id is None or r.printer_id == printer_id)
        ]
        held.sort(key=lambda r: r.held_since or 0.0)
        return [info for r in held if (info := self.run_info(r.run_id)) is not None]

    async def _bound_held_runs(self, run: TapeRun) -> None:
        """Keep at most ``MAX_HELD_RUNS_PER_PRINTER`` waiting runs per printer (I3), and at most
        ``MAX_HELD_RUNS_PER_KEY_PER_PRINTER`` of one key.

        *run* has just become held. Over the limit, the oldest held runs of *run*'s own key
        (``None`` counts as one key of its own) are discarded, never the runs of another key
        (security review 2: one key must not destroy another key's waiting work). With no
        older run of its own to give up, the printer stays over the limit; ``claim_run_slot``
        refuses a new batch of a key without a held run of its own while the printer is full,
        so the excess is at most the runs that were printing when the printer filled up.
        """
        await self._persist_cancelled(self._bound_held_runs_now(run))

    def _bound_held_runs_now(self, run: TapeRun) -> list[Job]:
        """The in-memory part of ``_bound_held_runs`` (no await, #347): the over-limit runs are
        discarded at once; returns their cancelled labels for the caller to write."""
        cancelled: list[Job] = []
        held = self.held_runs(run.printer_id)
        own = [
            info
            for info in held
            if info.run_id != run.run_id
            and (other := self._runs.get(info.run_id)) is not None
            and other.api_key_id == run.api_key_id
        ]
        # Security review 3: a key keeps at most MAX_HELD_RUNS_PER_KEY_PER_PRINTER held runs on
        # a printer (its share of the five), so it cannot take every held place.
        excess = max(
            len(held) - MAX_HELD_RUNS_PER_PRINTER,
            len(own) + 1 - MAX_HELD_RUNS_PER_KEY_PER_PRINTER,
        )
        if excess <= 0:
            return cancelled
        for info in own[:excess]:
            other = self._runs.get(info.run_id)
            if other is not None and other.state in ("awaiting_confirmation", "stopped"):
                cancelled.extend(self._discard_now(other, "run_discarded_limit"))
        if len(own) < excess:
            logger.warning(
                "Printer %s holds %d runs (limit %d): no older run of the same key to discard",
                run.printer_id,
                len(held) - len(own[:excess]),
                MAX_HELD_RUNS_PER_PRINTER,
            )
        return cancelled

    # --- queued-run caps and waiting pictures (263-76) -----------------------

    def claim_run_slot(
        self,
        printer_id: UUID,
        api_key_id: UUID | None,
        *,
        per_printer: int,
        per_key: int,
        may_hold: bool = True,
    ) -> UUID:
        """Claim a place for one more tape run of *printer_id* and *api_key_id*.

        Synchronous (no await): two concurrent claims cannot both take the last place. The
        claim counts at once, while the batch is still looked up and drawn; ``enqueue_batch``
        hands it to the run, ``release_run_slot`` gives it back when the submit failed. A run
        counts until it is really over: while any of its labels is not terminal and while the
        end of a label could not be written; a held run (stopped, or waiting for a
        confirmation) counts against its key only (security review: one key must not lock the
        printer). A key of ``None`` is limited by the printer's cap only.

        *may_hold*: the batch has more than ``MAX_LABELS_PER_TAPE_JOB`` labels (copies included),
        so it waits for a confirmation after its first sub-job. Only such a batch is refused for
        the printer's full held places; a smaller one is always let through (a smaller run is
        held only when it stops on an error). All callers without a key (browser sessions, SSO)
        are ONE key here (``None``): they share the per-key held share and may give up each
        other's oldest held run.

        Raises:
            TooManyQueuedRunsError: the printer or the key has no place left.
        """
        by_printer = 0
        by_key = 0
        for key, slot in list(self._run_slots.items()):
            weight = self._slot_weight(slot)
            if weight is None:
                del self._run_slots[key]
                continue
            on_printer, on_key = weight
            by_printer += on_printer and slot.printer_id == printer_id
            by_key += on_key and api_key_id is not None and slot.api_key_id == api_key_id
        if by_printer >= per_printer:
            raise TooManyQueuedRunsError("printer", per_printer)
        # Security review 2: a full set of held runs is only made room in by discarding the
        # submitting key's own oldest one. A key without one there would have to push out
        # another key's run: refused instead.
        held_here = [
            r
            for r in self._runs.values()
            if r.printer_id == printer_id and r.state in ("awaiting_confirmation", "stopped")
        ]
        if (
            may_hold
            and len(held_here) >= MAX_HELD_RUNS_PER_PRINTER
            and not any(r.api_key_id == api_key_id for r in held_here)
        ):
            raise TooManyQueuedRunsError("printer", per_printer)
        if api_key_id is not None and by_key >= per_key:
            raise TooManyQueuedRunsError("key", per_key)
        token = uuid4()
        self._run_slots[token] = _RunSlot(
            printer_id=printer_id, api_key_id=api_key_id, pending=True
        )
        return token

    def release_run_slot(self, token: UUID) -> None:
        """Give back a claim that no run took over (idempotent; a taken claim is left alone)."""
        slot = self._run_slots.get(token)
        if slot is not None and slot.pending:
            del self._run_slots[token]

    def _slot_weight(self, slot: _RunSlot) -> tuple[bool, bool] | None:
        """Which caps *slot* counts against: ``(printer, key)``; ``None`` when it is over.

        A held run (stopped, waiting for a confirmation, being reprinted) counts against its
        key only: it does not use the printer, and one key holding runs must not lock the
        printer for every other key. ``MAX_HELD_RUNS_PER_PRINTER`` bounds the held runs of a
        printer instead (the oldest is discarded).
        """
        if slot.pending:
            return True, True
        run = slot.run
        if run is not None and self._runs.get(run.run_id) is run and run.state != "printing":
            return False, True
        for key in run.job_ids if run is not None else slot.job_ids:
            if key in self._unpersisted:
                return True, True
            job = self._jobs.get(key)
            if job is not None and job.state not in _TERMINAL_JOB_STATES:
                return True, True
        return None

    def drop_waiting_pictures(
        self, *, now: float | None = None, max_age_s: float = WAITING_RUN_PICTURES_TTL_S
    ) -> int:
        """Forget the PNGs of the labels of runs that wait for ``/continue`` for *max_age_s*.

        Called from the cleanup task's tick. ``confirm_run`` (and ``reprint_from``) draw a
        dropped picture again from the label's stored row, as a recovery does. Returns how many
        labels lost their picture.
        """
        now = time.monotonic() if now is None else now
        dropped = 0
        for run in self._runs.values():
            if (
                run.state != "awaiting_confirmation"
                or run.held_since is None
                or now - run.held_since < max_age_s
            ):
                continue
            for key in run.job_ids[run.sub_jobs[run.current][0] :]:
                picture = run.payloads.pop(key, None)
                if picture is None:
                    continue
                dropped += 1
                job = self._jobs.get(key)
                if job is not None and job.image_payload is picture:
                    job.image_payload = None
        if dropped:
            logger.info("Dropped the pictures of %d labels of waiting runs", dropped)
        return dropped

    async def _reprint_picture(
        self, run: TapeRun, old: str, payload: dict[str, Any]
    ) -> _ReprintPicture:
        """The picture and the stored payload of one reprinted label.

        The payload with the codes of its looked-up items on the integration's web address
        (``rebased_job_payload``); when that changed something, the label is drawn again from it,
        else the run's picture stays (drawn again from the stored row only when it was dropped).
        """
        rebased = rebased_job_payload(payload, bound_settings())
        if rebased != payload and not _REQUIRED_RERENDER_KEYS - rebased.keys():
            try:
                image = await asyncio.to_thread(self._rerender_from_db_payload, rebased)
                return _ReprintPicture(
                    rebased, await asyncio.to_thread(_serialize_image_to_png, image)
                )
            except Exception as exc:
                logger.warning("Run label %s cannot be drawn again (%s)", old, type(exc).__name__)
                raise RunStateError(
                    "run_pictures_lost",
                    "The waiting labels cannot be drawn again; discard the run and print it again.",
                ) from None
        if old not in run.payloads:  # dropped while the run waited (263-76)
            run.payloads.update(await self._redraw([old]))
        return _ReprintPicture(payload, run.payloads[old])

    async def _redraw(self, keys: Sequence[str]) -> dict[str, bytes]:
        """Draw the labels *keys* again from their stored rows; copies share one PNG.

        Raises:
            RunStateError: ``run_pictures_lost`` (a row is gone or cannot be drawn).
        """
        drawn: dict[str, bytes] = {}
        by_item: dict[str, bytes] = {}
        for key in keys:
            row = await self._store.get(UUID(key))
            payload = dict(row.payload) if row is not None else {}
            if row is None or _REQUIRED_RERENDER_KEYS - payload.keys():
                raise RunStateError(
                    "run_pictures_lost",
                    "The waiting labels cannot be drawn again; discard the run and print it again.",
                )
            item = str(payload.get("copy_master_id") or key)
            if item not in by_item:
                try:
                    image = await asyncio.to_thread(self._rerender_from_db_payload, payload)
                    by_item[item] = await asyncio.to_thread(_serialize_image_to_png, image)
                except Exception as exc:
                    logger.warning(
                        "Run label %s cannot be drawn again (%s)", key, type(exc).__name__
                    )
                    raise RunStateError(
                        "run_pictures_lost",
                        "The waiting labels cannot be drawn again; discard the run and print it "
                        "again.",
                    ) from None
            drawn[key] = by_item[item]
        return drawn

    def _require_tape(self, printer_id: UUID) -> None:
        """D18: tape submission paths refuse page printers; a printer being removed is unknown."""
        if self._removing(printer_id):
            raise KeyError(f"Unknown printer: {printer_id}")
        if printer_id in self._page_printers:
            raise MediaKindMismatchError()
        if printer_id not in self._queues:
            raise KeyError(f"Unknown printer: {printer_id}")

    def _new_page_job(self, job_id: UUID, printer_id: UUID, payload: PagePayload) -> Job:
        """Register the in-memory job of a page job (before any await, like the tape paths)."""
        job = Job(
            id=str(job_id),
            printer_id=printer_id,
            kind=payload.kind,
            summary=payload.detail.get("job_summary"),
        )
        self._jobs[job.id] = job
        return job

    async def submit_page_job(
        self,
        printer_id: UUID,
        payload: PagePayload,
        *,
        api_key_id: UUID | None,
        source_ip: str | None,
        job_id: UUID | None = None,
    ) -> UUID:
        """Persist a QUEUED page job and hand it to the printer's worker.

        Raises:
            MediaKindMismatchError: *printer_id* is a tape printer.
            KeyError: *printer_id* is unknown to the queue.
        """
        if self._removing(printer_id):
            raise KeyError(f"Unknown printer: {printer_id}")
        if printer_id in self._printers:
            raise MediaKindMismatchError()
        if printer_id not in self._page_printers:
            raise KeyError(f"Unknown printer: {printer_id}")
        row = DbJob(
            id=job_id or uuid4(),
            printer_id=printer_id,
            template_key=None,
            payload=payload.model_dump(mode="json", exclude=unset_retry_of(payload)),
            api_key_id=api_key_id,
            source_ip=source_ip,
        )
        job = self._new_page_job(row.id, printer_id, payload)
        try:
            await self._store.save_queued(row)
        except Exception:
            await self._end_unsaved_page_job(job, payload)
            raise
        except BaseException:
            # A cancellation (shutdown, a dropped request): no database await here, it would be
            # cancelled again. A committed row stays ``queued``; the caller counts the page as
            # queued (T7-1) and keeps its cells, so the next start prints it onto its own cells.
            self._drop_unqueued(job)
            raise
        if job.state != JobState.QUEUED:
            # Cancelled (or cleared) while the row was being saved. The cancellation found no
            # row to persist then, and the insert has just written it as ``queued``: persist
            # it again, or a restart would resurrect the cancelled job. (The tape paths save
            # the row first, so their cancel always finds it.)
            if job.state == JobState.CANCELLED:
                await self._store.mark_cancelled(row.id)
            return row.id
        await self._queues[printer_id].put(PageJob(job=job, payload=payload, api_key_id=api_key_id))
        logger.info("Page job %s queued on %s", row.id, printer_id)
        return row.id

    async def submit_stored_page_job(
        self,
        printer_id: UUID,
        payload: PagePayload,
        *,
        api_key_id: UUID | None,
        job_id: UUID,
    ) -> UUID:
        """Hand a stored ``queued`` row (a deferred Grocy label, #281) its payload and queue it.

        The job is registered in memory **before** the payload swap, as ``submit_with_id`` does
        (audit R3-1): a cancel from then on reaches the queue and not only the row. The swap
        writes only while the row is ``queued``; a row cancelled before that raises
        ``JobNoLongerQueuedError`` and the registration is dropped. A cancel between the swap
        and the hand-off to the worker is settled by ``cancel()`` itself; nothing is enqueued.

        Raises:
            MediaKindMismatchError: *printer_id* is a tape printer.
            KeyError: *printer_id* is unknown to the queue.
            JobNoLongerQueuedError: the row is unknown or no longer ``queued``.
        """
        if self._removing(printer_id):
            raise KeyError(f"Unknown printer: {printer_id}")
        if printer_id in self._printers:
            raise MediaKindMismatchError()
        if printer_id not in self._page_printers:
            raise KeyError(f"Unknown printer: {printer_id}")
        job = self._new_page_job(job_id, printer_id, payload)
        try:
            swapped = await self._store.set_queued_payload(
                job_id, payload.model_dump(mode="json", exclude=unset_retry_of(payload))
            )
        except BaseException:
            # A committed swap leaves a ``queued`` page row: the caller keeps its cells (T7-1)
            # and the next start prints it onto them. This process forgets it.
            self._drop_unqueued(job)
            raise
        if not swapped:
            self._drop_unqueued(job)
            raise JobNoLongerQueuedError(job_id)
        if job.state != JobState.QUEUED:
            return job_id  # cancelled after the swap; cancel() persisted it and freed the cells
        await self._queues[printer_id].put(PageJob(job=job, payload=payload, api_key_id=api_key_id))
        logger.info("Stored page job %s queued on %s", job_id, printer_id)
        return job_id

    async def _end_unsaved_page_job(self, job: Job, payload: PagePayload) -> None:
        """``save_queued`` raised, possibly after its commit (266-09).

        A committed ``queued`` row would print at the next start while the caller reports the
        page as not queued and its cells stay reserved. So: no row, the job just leaves memory
        (the caller frees the cells). A row: it ends ``failed`` with ``print_interrupted``, the
        outcome handler frees the cells (never started), the job leaves memory. When the row
        cannot be read or ended, the job stays known, ended and unpersisted: nothing in this
        process prints or evicts it, and its cells stay reserved, because a restart may still
        print the ``queued`` row (the startup sweep settles them then).
        """
        job_id = UUID(job.id)
        try:
            row = await self._store.get(job_id)
            if row is not None and job.state == JobState.CANCELLED:
                # Cancelled while the row was saved: the cancel found no row, and it has told
                # the outcome handler already. Persist the cancel; nothing else to end.
                await self._store.mark_cancelled(job_id)
                row = None
            elif row is not None:
                await self._store.mark_failed_code(
                    job_id,
                    _PRINT_INTERRUPTED,
                    "The job could not be queued.",
                    None,
                    result={"phase": "ended", "started": False},
                )
        except Exception as end_exc:
            # By type only, and without ``exc_info``: the chain holds the save error, and a
            # database error quotes its parameters, i.e. the page payload (266-13).
            logger.error(
                "Page job %s: could not end the job whose save failed (%s)",
                job.id,
                type(end_exc).__name__,
            )
            self._unpersisted.add(job.id)
            if job.state != JobState.QUEUED:
                return  # cancelled meanwhile: that cancel sent its own event and outcome
            job.error_code = _PRINT_INTERRUPTED
            job.error_msg = job.error_message = "The job could not be queued."
            JobStateMachine.transition(job, JobState.FAILED)
            self._notify_page_change(job, JobState.QUEUED, JobState.FAILED)
            return
        # Not atomic against a cancel: the job stays QUEUED across the awaits above, so a cancel
        # in between persists ``cancelled`` and sends ``on_ended(cancelled)``; this may then
        # write ``failed`` (which write lands last decides the row) and send a second
        # ``on_ended`` (harmless: the first freed the cells). Accepted. What must not happen is
        # that a job such a cancel left unpersisted (its write failed) falls out of memory.
        if job.id in self._unpersisted:
            return
        self._drop_unqueued(job)
        if row is not None:
            await notify_ended(
                payload.kind,
                job_id,
                state="failed",
                started=False,
                error_code=_PRINT_INTERRUPTED,
            )

    def is_page_job(self, job_id: str | UUID) -> bool:
        """True if the queue tracks *job_id* as a page job."""
        job = self._jobs.get(str(job_id))
        return job is not None and job.kind is not None

    def is_page_printer(self, printer_id: UUID) -> bool:
        return printer_id in self._page_printers

    async def get(self, job_id: str | UUID) -> Job:
        return self._jobs[str(job_id)]

    async def wait_for_job(self, job_id: str, timeout_s: float = 60.0) -> Job:
        job = self._jobs[job_id]
        # TODO(phase5): expose Job.wait_done() to remove this cross-module
        #               private access to _done_event.
        await asyncio.wait_for(job._done_event.wait(), timeout=timeout_s)
        return job

    # --- per-job control ---------------------------------------------------

    def finished_jobs(self) -> list[tuple[UUID, datetime]]:
        """Terminal jobs the queue still tracks, with the time they finished."""
        return [
            (UUID(job.id), job.finished_at or job.submitted_at)
            for job in self._jobs.values()
            if job.state in _TERMINAL_JOB_STATES and job.id not in self._unpersisted
        ]

    def forget_job(self, job_id: UUID) -> bool:
        """Drop a terminal job (and its image) from memory; its row in the store stays.

        ``False`` for an unknown job, one that is not terminal, one whose terminal state could not
        be written to the store (its known id keeps a recovery from printing it), and one that
        belongs to a tape run the queue still holds (a stopped run reprints from its labels).
        """
        key = str(job_id)
        job = self._jobs.get(key)
        if job is None or job.state not in _TERMINAL_JOB_STATES or key in self._unpersisted:
            return False
        if any(key in run.job_ids for run in self._runs.values()):
            return False
        del self._jobs[key]
        return True

    def has_job(self, job_id: str | UUID) -> bool:
        """True if the queue tracks *job_id* in memory (any state)."""
        return str(job_id) in self._jobs

    def held_state(self, job_id: str | UUID) -> JobState | None:
        """The in-memory state of *job_id*, ``None`` if the queue does not track it.

        Synchronous on purpose: the release of a job's cells (#298) asks it under the write lock,
        after its reads, so a job the queue takes up meanwhile is still seen.
        """
        job = self._jobs.get(str(job_id))
        return None if job is None else job.state

    async def cancel(self, job_id: str) -> bool:
        """Cancel a queued or paused job. Returns False for non-cancellable states.

        The in-memory transition happens before the first ``await`` so it is atomic
        with respect to the worker: the worker either still sees QUEUED (and this
        call then wins the check below) or already moved the job to PRINTING (and
        this call returns False).  The cancellation is then persisted, so the DB
        and the in-memory state cannot disagree about a job that was cancelled.

        Raises:
            KeyError: *job_id* is unknown to the queue.
        """
        job = self._jobs[job_id]
        if job.kind is not None and job.state == JobState.PRINTING:
            # A page job at the printer: send Cancel-Job; the tracking decides the outcome
            # (cancelled, or failed/interrupted when the page had started). The job stays
            # PRINTING until then. A tape job on the wire is never cancelled (ADR 0039).
            if UUID(job_id) in self._resuming:
                # Recovered, tracking not resumed yet: the runner sends Cancel-Job when it
                # picks the job up (``_resume_page_jobs``).
                self._resuming[UUID(job_id)] = True
                return True
            return await self._page_runner.request_cancel(UUID(job_id))
        if job.state not in (JobState.QUEUED, JobState.PAUSED):
            return False
        from_state = job.state
        try:
            JobStateMachine.transition(job, JobState.CANCELLED)
        except InvalidStateTransitionError:
            return False
        self._notify_state_change(
            job,
            from_state,
            JobState.CANCELLED,
            queue_depth=self._queue_depth(job.printer_id),
        )
        self._settle_waiting_run(job.id)
        settled_run, discarded = self._settle_printing_run(job.id)
        # A store failure propagates (the route answers 5xx instead of a false
        # success); the job stays cancelled in memory, so this process never prints it.
        # The held limit may have discarded runs in this step; their rows follow the cancelled
        # label's, and are written even when that write fails or the client goes away (N1).
        try:
            stored = await self._store.mark_cancelled(UUID(job.id))
        except BaseException:
            self._unpersisted.add(job.id)
            if discarded:
                await self._persist_discarded(settled_run, discarded, keep_original=True)
            raise
        if not stored:
            # The in-memory CANCELLED is terminal and stays; the row was changed elsewhere.
            logger.info("cancel of job %s not stored: the row was no longer cancellable", job.id)
        if discarded:
            await self._persist_discarded(settled_run, discarded, keep_original=False)
        if job.kind is not None:
            await notify_ended(
                job.kind, UUID(job.id), state="cancelled", started=False, error_code="cancelled"
            )
        return True

    # --- per-printer control -----------------------------------------------

    async def pause_printer(
        self,
        printer_id: UUID,
        reason: str = "",
        source: PauseSource = "printer_error",
        since: datetime | None = None,
    ) -> None:
        """Pause the worker for a printer. Any in-flight job completes first.

        *source* records who paused (``user`` for the API, ``printer_error`` for
        the automatic pause after a recoverable hardware error); *reason* is the
        machine-readable code shown in the UI.  A user pause replaces an
        automatic one; repeating the same source keeps the original timestamp.
        """
        if printer_id not in self._worker_states:
            raise KeyError(f"Unknown printer: {printer_id}")
        self._worker_states[printer_id] = PrinterWorkerState.PAUSED
        self._worker_resume_events[printer_id].clear()
        previous = self._pause_info.get(printer_id)
        # A user pause is never turned into an automatic one (which the status producer may
        # lift on its own); an automatic pause may become a user pause.
        keep_user = previous is not None and previous.source == "user"
        if previous is None or (previous.source != source and not keep_user):
            info = PauseInfo(
                source=source,
                reason_code="user" if source == "user" else (reason or "unknown"),
                since=since or datetime.now(UTC),
            )
            self._pause_info[printer_id] = info
            self._notify_pause_change(printer_id, info)
        logger.info("Printer %s paused: %s", printer_id, reason)

    def check_label_lengths(
        self, printer_id: UUID, images: list[Image.Image], *, tape_mm: int, **options: Any
    ) -> None:
        """Audit run 27: refuse tape labels longer than the tape allows before they are queued
        (``TapeLabelTooLongError``). A printer without the check (a page printer, a test double)
        or not known here is left to the send. CPU-bound for a large batch: call it in a thread.
        """
        printer = self._printers.get(printer_id)
        check = getattr(printer, "check_label_lengths", None)
        if check is not None:
            check(images, tape_mm=tape_mm, **options)

    def pause_info(self, printer_id: UUID) -> PauseInfo | None:
        """Pause details while the worker is paused, else ``None``."""
        if self._worker_states.get(printer_id) != PrinterWorkerState.PAUSED:
            return None
        return self._pause_info.get(printer_id)

    def is_paused(self, printer_id: UUID) -> bool:
        """True while the worker for *printer_id* is paused."""
        return self._worker_states.get(printer_id) == PrinterWorkerState.PAUSED

    def _notify_pause_change(self, printer_id: UUID, info: PauseInfo | None) -> None:
        if self._on_pause_change is None:
            return
        try:
            self._on_pause_change(printer_id, info)
        except Exception:
            logger.exception("on_pause_change callback failed for %s", printer_id)

    async def resume_printer(self, printer_id: UUID) -> None:
        """Resume a paused printer worker.

        Raises:
            KeyError: if *printer_id* is not known.
            PrinterAlreadyActiveError: if the printer is already ACTIVE.
                The route layer maps this to HTTP 409 with
                ``error_code='already_active'``.
        """
        if printer_id not in self._worker_states:
            raise KeyError(f"Unknown printer: {printer_id}")
        if self._worker_states[printer_id] == PrinterWorkerState.ACTIVE:
            raise PrinterAlreadyActiveError(printer_id)
        self._worker_states[printer_id] = PrinterWorkerState.ACTIVE
        self._pause_info.pop(printer_id, None)
        self._worker_resume_events[printer_id].set()
        self._notify_pause_change(printer_id, None)
        logger.info("Printer %s resumed", printer_id)

    def _queue_depth(self, printer_id: UUID) -> int:
        """Count non-terminal jobs for *printer_id* (QUEUED + PAUSED + PRINTING).

        O(N) over all-time jobs — acceptable at MVP scale. Used to populate
        the queue_depth field in job.state_changed SSE events (Finding #6).
        """
        non_terminal = (JobState.QUEUED, JobState.PAUSED, JobState.PRINTING)
        return sum(
            1 for j in self._jobs.values() if j.printer_id == printer_id and j.state in non_terminal
        )

    async def list_queue(self, printer_id: UUID) -> list[Job]:
        """All non-terminal jobs for a printer (queued + paused + printing).

        O(N) over all-time jobs — acceptable at MVP scale; see TODO(phase5)
        on the _jobs declaration in __init__.
        """
        if printer_id not in self._queues:
            raise KeyError(f"Unknown printer: {printer_id}")
        non_terminal = (JobState.QUEUED, JobState.PAUSED, JobState.PRINTING)
        return [
            j for j in self._jobs.values() if j.printer_id == printer_id and j.state in non_terminal
        ]

    async def clear_queue(self, printer_id: UUID) -> int:
        """Cancel all queued + paused jobs for a printer. Returns the count.

        Like ``cancel()``, every in-memory transition happens before the first
        ``await`` (so the worker cannot pick up a job that is being cleared), and
        the cancellations are persisted afterwards.  A job the worker already took
        (PRINTING) is left alone.

        O(N) over all-time jobs — acceptable at MVP scale; see TODO(phase5)
        on the _jobs declaration in __init__.
        """
        if printer_id not in self._queues:
            raise KeyError(f"Unknown printer: {printer_id}")
        cleared: list[Job] = []
        for job in self._jobs.values():
            if job.printer_id == printer_id and job.state in (
                JobState.QUEUED,
                JobState.PAUSED,
            ):
                from_state = job.state
                JobStateMachine.transition(job, JobState.CANCELLED)
                cleared.append(job)
                self._notify_state_change(
                    job,
                    from_state,
                    JobState.CANCELLED,
                    queue_depth=self._queue_depth(printer_id),
                )
        # One DB fault must not leave the remaining rows QUEUED: persist every job,
        # then surface the first failure (the route answers 5xx, never a false 204).
        first_error: Exception | None = None
        for job in cleared:
            try:
                await self._store.mark_cancelled(UUID(job.id))
            except Exception as exc:
                logger.exception("clear_queue: persisting cancellation of %s failed", job.id)
                self._unpersisted.add(job.id)
                first_error = first_error or exc
        for job in cleared:
            if job.kind is not None:  # queued and held page jobs; tracked ones are PRINTING
                await notify_ended(
                    job.kind,
                    UUID(job.id),
                    state="cancelled",
                    started=False,
                    error_code="cancelled",
                )
        if first_error is not None:
            raise first_error
        return len(cleared)

    async def enqueue_persisted(self, db_job: DbJob) -> None:
        """Hand an already-persisted QUEUED row to the worker (used by retry).

        The row is re-rendered from its stored payload at once (startup
        recovery defers the render to the worker, #168).  Idempotent: a row
        the queue already tracks is not enqueued a second time, so neither a
        repeated call nor a later ``start()`` recovery can print it twice.

        Raises:
            KeyError: the row's printer is not known to the queue.
            UnrenderableJobError: the payload cannot be re-rendered (e.g. a
                webhook-created row, or a payload that no longer validates).
        """
        printer_id = db_job.printer_id
        self._require_tape(printer_id)
        job_key = str(db_job.id)
        if job_key in self._jobs:
            return
        missing = _REQUIRED_RERENDER_KEYS - db_job.payload.keys()
        if missing:
            raise UnrenderableJobError(
                f"Job {db_job.id} payload lacks {sorted(missing)} and cannot be re-rendered"
            )
        # Claim the row BEFORE the slow re-render: from here on the queue tracks it
        # (has_job() is True), so a concurrent cancel()/clear_queue() reaches the
        # in-memory job instead of cancelling only the DB row and then losing the
        # race against the enqueue below.  The image is attached after rendering.
        job = Job(
            id=job_key,
            printer_id=printer_id,
            tape_mm=db_job.payload.get("tape_mm"),
            options=queued_options(db_job.payload),
        )
        self._jobs[job_key] = job
        try:
            image = await asyncio.to_thread(self._rerender_from_db_payload, db_job.payload)
            job.image_payload = await asyncio.to_thread(_serialize_image_to_png, image)
        except Exception as exc:
            self._drop_unqueued(job)
            raise UnrenderableJobError(
                f"Job {db_job.id} could not be re-rendered ({exc.__class__.__name__})"
            ) from exc
        except BaseException:
            # CancelledError (client went away): never leave a claimed, never-queued job.
            self._drop_unqueued(job)
            raise
        try:
            persisted = await self._store.get(db_job.id)
        except BaseException:
            self._drop_unqueued(job)
            raise
        # No await from here to the put: the checks and the enqueue are atomic.
        if job.state != JobState.QUEUED:
            return  # cancelled while rendering; cancel() already persisted that
        if persisted is None or persisted.state != DbJobState.QUEUED.value:
            # Cancelled in the DB before the claim (e.g. by a client that saw the row).
            JobStateMachine.transition(job, JobState.CANCELLED)
            self._notify_state_change(
                job,
                JobState.QUEUED,
                JobState.CANCELLED,
                queue_depth=self._queue_depth(printer_id),
            )
            return
        self._queues[printer_id].put_nowait(job)
        logger.info("Job %s (persisted) queued on %s", job_key, printer_id)

    def _veto_print(self, job: Job) -> None:
        """End an in-memory PRINTING job whose DB row refused the pick-up.

        Nothing is announced: the row already holds its terminal state (cancelled through the
        API), and neither ``printing`` nor ``failed`` was ever true for it (#281 review F5).
        """
        job.error_code = "cancelled_before_print"
        job.error_msg = "cancelled_before_print"
        JobStateMachine.transition(job, JobState.FAILED)
        logger.warning("Job %s not printed: its row is no longer queued", job.id)

    def _drop_unqueued(self, job: Job) -> None:
        """Forget a claimed job that never reached the queue (re-render failed)."""
        if self._jobs.get(job.id) is job:
            del self._jobs[job.id]

    # --- worker loop -------------------------------------------------------

    def _notify_state_change(
        self,
        job: Job,
        from_state: JobState,
        to_state: JobState,
        queue_depth: int = 0,
    ) -> None:
        """Call the on_state_change callback if one is registered.

        ``queue_depth`` is the number of non-terminal jobs in the printer queue
        at the moment of the transition.  It is passed through to the callback
        (PrintQueueProducer.handle_transition) so the SSE event payload carries
        the real queue size rather than always 0 (Finding #6).

        Guarded with try/except so a bug in the callback never crashes the
        worker. The callback is expected to be PrintQueueProducer.handle_transition
        which already has its own internal guard, but defence in depth applies.
        """
        if self._on_state_change is not None:
            try:
                self._on_state_change(job, from_state, to_state, queue_depth=queue_depth)
            except Exception:
                logger.exception(
                    "on_state_change callback raised for job=%s %s->%s",
                    job.id,
                    from_state.value,
                    to_state.value,
                )

    async def _worker(self, printer_id: UUID) -> None:
        """Consume the queue for one printer, one job at a time.

        After popping a job the worker checks the pause state — this handles
        the race where pause_printer() is called while the worker is blocked at
        queue.get(). A sentinel value of None signals that stop() wants the
        worker to exit cleanly.
        """
        printer = self._printers[printer_id]
        queue = self._queues[printer_id]
        while True:
            item = await queue.get()

            if item is None:  # sentinel — stop() requested a clean exit
                return
            if self._removing(printer_id):
                # #224: taken, not started: the job (or batch) stays ``queued`` in the store.
                # (A single job is also guarded below; the batch dispatch right after this needs
                # this check, so it stays for single jobs too.)
                return

            # Phase 1k.2: BatchJob vs Job — dispatch per isinstance
            if isinstance(item, BatchJob):
                await self._process_batch(printer, printer_id, item)
                continue
            if isinstance(item, PageJob):  # pragma: no cover - D18: submit paths refuse this
                logger.error("Tape printer %s got a page job; dropped", printer_id)
                continue

            job = item

            # Wait while paused — pause may have been set while we were idle at
            # queue.get(), so this check must come AFTER the pop. #168: a recovered job is
            # drawn after the wait, on its turn; a pause or a removal during that render is
            # honoured by waiting (or leaving) again before the job is taken. A cancel during
            # the render is seen by the state check below (no await between it and PRINTING).
            drawn = False
            while True:
                while self._worker_states[printer_id] == PrinterWorkerState.PAUSED:
                    if self._stopping or self._removing(printer_id):
                        return
                    await self._wait_for_resume(printer_id)
                if self._removing(printer_id):
                    return  # resumed and removed at once
                if drawn:
                    break
                if not await self._materialise(job):
                    break
                drawn = True
            if not drawn:
                continue

            # Job may have been cancelled or paused between submit and pop.
            if job.state != JobState.QUEUED:
                continue

            # Take the job in memory FIRST, with no await between the check above
            # and this transition: a concurrent cancel()/clear_queue() either ran
            # before (state != QUEUED, skipped above) or now sees PRINTING and
            # refuses.  Persisting first left a window (the DB await) in which a
            # cancel was accepted and the job was printed anyway.
            _from = job.state
            JobStateMachine.transition(job, JobState.PRINTING)

            try:
                # Phase 2: DB-State QUEUED->PRINTING persistieren (bridge: dataclass.id ist str)
                if not await self._store.mark_printing(UUID(job.id)):
                    # The row is no longer QUEUED (cancelled through the API): the DB
                    # is authoritative, never print.  The state machine has no
                    # PRINTING -> CANCELLED edge, so the in-memory job ends FAILED
                    # (which also releases wait_for_job); the terminal row is untouched.
                    self._veto_print(job)
                    continue
                # Announced once the row agreed: a vetoed job never shows as printing (#281).
                self._notify_state_change(
                    job,
                    _from,
                    JobState.PRINTING,
                    queue_depth=self._queue_depth(printer_id),
                )
                if job.tape_mm is None:
                    raise RuntimeError(
                        f"Job {job.id} has no tape_mm — submit() and enqueue_persisted() must "
                        "populate it"
                    )
                if job.image_payload is None:
                    raise RuntimeError(f"Job {job.id} has no image payload")
                image = await asyncio.to_thread(Image.open, BytesIO(job.image_payload))
                try:
                    await printer.print_image(image, tape_mm=job.tape_mm, **job.options)
                finally:
                    # #389: the job records the roll it was sent to (a retry, a reprint or a
                    # recovered job the roll loaded now, never the original's).
                    await self._record_roll_at_send(printer, [job.id])
                # #389: the libraries read nothing back over the network; ask the printer.
                pause_after: PrinterError | None = None
                try:
                    await self._check_after_send(printer, job)
                except PrinterError as exc:
                    if exc.printed is None or exc.printed < 1:
                        raise
                    # #393: the label printed; the error is the printer's state after it.
                    pause_after = exc
                _from = job.state
                JobStateMachine.transition(job, JobState.COMPLETED)
                # The event goes out before the write, as in ``_complete_group``: a removal
                # timeout that cuts in during the write must not swallow it.
                self._notify_state_change(
                    job,
                    _from,
                    JobState.COMPLETED,
                    queue_depth=self._queue_depth(printer_id),
                )
                # Phase 2: DB-State persistieren. The label printed: a removal timeout must not
                # cut the write short (the row would be reported ``failed_restart``).
                await self._persist_through_cancel(
                    functools.partial(self._store.mark_done, UUID(job.id))
                )
                logger.info("Job %s completed on %s", job.id, printer_id)
                if pause_after is not None and isinstance(pause_after, _RECOVERABLE_PRINTER_ERRORS):
                    await self.pause_printer(
                        printer_id, reason=_printer_error_to_record(pause_after)[0]
                    )
            except asyncio.CancelledError:
                # Forcible cancel after stop() timeout — re-raise so the task exits.
                raise
            except PrinterError as exc:
                code, msg, detail = _printer_error_to_record(exc)
                job.error_code = code
                job.error_message = msg
                job.error_detail = detail
                job.error_msg = msg  # legacy field kept in sync
                _from = job.state
                try:
                    JobStateMachine.transition(job, JobState.FAILED)
                    self._notify_state_change(
                        job,
                        _from,
                        JobState.FAILED,
                        queue_depth=self._queue_depth(printer_id),
                    )
                except InvalidStateTransitionError:
                    logger.warning(
                        "Job %s: unexpected state %s after PrinterError; error was: %s",
                        job.id,
                        job.state,
                        exc,
                    )
                # Phase 2: DB-State persistieren (auch wenn Transition fehlschlug)
                await self._store.mark_failed(UUID(job.id), f"{code}: {msg}")
                logger.exception("Job %s failed on %s (printer error)", job.id, printer_id)
                if isinstance(exc, _RECOVERABLE_PRINTER_ERRORS):
                    # Halt the whole printer queue — user must change tape /
                    # close cover / fix connectivity, then POST /api/v1/printer/resume
                    # to release the queue.
                    await self.pause_printer(printer_id, reason=code)
            except Exception as exc:
                # The class name only: the message may name a printer address, and the job is
                # readable with a read key (#234). The traceback is logged below.
                job.error_msg = type(exc).__name__
                _from = job.state
                try:
                    JobStateMachine.transition(job, JobState.FAILED)
                    self._notify_state_change(
                        job,
                        _from,
                        JobState.FAILED,
                        queue_depth=self._queue_depth(printer_id),
                    )
                except InvalidStateTransitionError:
                    # Job was already moved to a terminal state externally.
                    logger.warning(
                        "Job %s: unexpected state %s after exception; error was: %s",
                        job.id,
                        job.state,
                        exc,
                    )
                # Phase 2: DB-State persistieren (auch wenn Transition fehlschlug)
                await self._store.mark_failed(UUID(job.id), type(exc).__name__)
                logger.exception("Job %s failed on %s", job.id, printer_id)

    def set_roll_colour(self, roll_colour: RollColour | None) -> None:
        """#389: where the colour of the roll a job is sent to comes from (the roll record)."""
        self._roll_colour = roll_colour

    async def _record_roll_at_send(self, printer: _PrinterLike, job_ids: list[str]) -> None:
        """#389: store the roll the printer's last send was checked against on each job.

        Overwrites the record made at submit time: a retry, a reprint or a recovered job names
        the roll loaded when it was sent, never the one of the job it repeats. A printer without
        such a read (test fakes, the mock backend) records nothing. Never raises: the record is
        for tracing, it must not change the outcome of the print.
        """
        get = getattr(type(printer), "roll_at_send", None)
        if get is None:
            return
        try:
            roll = get(printer)
            if roll is None:
                return
            colour: str | None = None
            if self._roll_colour is not None:
                width = roll.get("width_mm")
                raw = roll.get("media_raw")
                colour = await self._roll_colour(
                    printer.id,
                    width if isinstance(width, int) else None,
                    raw if isinstance(raw, str) else None,
                )
            record = {**roll, "colour": colour}
            for job_id in job_ids:
                await self._store.set_loaded_roll(UUID(job_id), record)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("The roll of a sent job could not be recorded", exc_info=True)

    @staticmethod
    async def _check_after_send(printer: _PrinterLike, job: Job) -> None:
        """#389: the status check after one tape job was sent (``check_after_send``).

        An error state the printer reports (``PrinterError``) propagates: the job fails with its
        code and the printer pauses, as for any printer error. A status that cannot be read
        after sending says nothing about the label, which was sent: the job counts as printed
        and a warning is logged, never a guess either way. A printer without the check (test
        fakes, page printers) is not checked.
        """
        check = getattr(type(printer), "check_after_send", None)
        if check is None:
            return
        try:
            await check(printer)
        except (PrinterOfflineError, SnmpQueryError, StatusQueryFailedError) as exc:
            logger.warning(
                "Job %s: the status after sending could not be read (%s); counted as printed",
                job.id,
                type(exc).__name__,
            )

    def _notify_page_change(self, job: Job, from_state: JobState, to_state: JobState) -> None:
        """Event hook of the page-job runner (``from == to`` = ``at_printer`` changed)."""
        self._notify_state_change(
            job, from_state, to_state, queue_depth=self._queue_depth(job.printer_id)
        )

    async def _page_worker(self, printer_id: UUID) -> None:
        """D18: consume a page printer's queue, one page job at the printer at a time.

        A job the pre-flight deferred waits in the held slot and is taken before anything
        from the queue, so it keeps its place; the printer is paused with
        ``source="printer_error"`` until the status producer (or the user) resumes it.
        """
        printer = self._page_printers[printer_id]
        queue = self._queues[printer_id]
        await self._resume_page_jobs(printer, printer_id)
        while True:
            item = self._held[printer_id]
            if item is not None:
                self._held[printer_id] = None
            else:
                got = await queue.get()
                if got is None:  # sentinel — stop() requested a clean exit
                    return
                if not isinstance(got, PageJob):  # pragma: no cover - submit paths guard this
                    logger.error("Page printer %s got a tape item; dropped", printer_id)
                    continue
                item = got
            if self._removing(printer_id):
                return  # #224: taken, not started: the row stays ``queued``
            while self._worker_states[printer_id] == PrinterWorkerState.PAUSED:
                if self._stopping or self._removing(printer_id):
                    return
                await self._wait_for_resume(printer_id)
            if self._stopping or self._removing(printer_id):
                return
            if item.job.state != JobState.QUEUED:
                continue  # cancelled (or cleared) while waiting
            if item.payload.kind in IDENTITY_HELD_KINDS and printer_id in self._identity_holds:
                # #231: the device behind the printer changed after the job was queued. It ends
                # through the runner's not-started path, so its outcome handler runs.
                try:
                    await self._page_runner.fail_identity_mismatch(item)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.exception("Page job %s: could not end on an identity hold", item.job.id)
                    self._end_held_in_memory(item)
                continue
            try:
                await self._page_runner.run(printer, item)
            except Deferred as deferred:
                if _state_of(item.job) != JobState.QUEUED:
                    continue  # cancelled during the pre-flight: nothing to hold, no pause
                self._held[printer_id] = item
                await self.pause_printer(
                    printer_id, reason=deferred.reason_code, source="printer_error"
                )
            except asyncio.CancelledError:
                raise
            except Exception:
                await self._page_backstop(item, printer_id)

    def _end_held_in_memory(self, item: PageJob) -> None:
        """A held job whose end could not be written still ends in memory (263-47).

        Without this it would stay ``queued`` in memory, out of the queue: its waiters would
        hang. It ends ``failed`` in memory with the identity code and the event goes out. Its
        row could not be written, so it is kept unpersisted: never evicted, and a re-add in this
        process does not take it up again. Its cells stay reserved for the ``queued`` row: a
        restart re-queues it, and the hold, loaded again from the database, ends it through the
        normal path (which frees them), or it prints onto its own cells.
        """
        job = item.job
        if job.state != JobState.QUEUED:
            return  # it did end (the raise came after the in-memory end), or was cancelled
        job.error_code = IDENTITY_MISMATCH_CODE
        job.error_msg = job.error_message = (
            "The device behind this printer changed; the job was not printed."
        )
        JobStateMachine.transition(job, JobState.FAILED)
        self._unpersisted.add(job.id)
        self._notify_page_change(job, JobState.QUEUED, JobState.FAILED)
        # No ``on_ended``: the cells stay reserved. The row still says ``queued`` and a restart
        # takes it up again; freed cells could be reserved by another print meanwhile, and the
        # page would print over those labels (C4). The cells belong to the row until it ends.

    async def _page_backstop(self, item: PageJob, printer_id: UUID) -> None:
        """The runner ends every job itself; this is the backstop for a bug in it."""
        logger.exception("Page job %s: runner failed on %s", item.job.id, printer_id)
        if _state_of(item.job) == JobState.PRINTING:
            message = "The printer may have printed the page; its outcome is unknown."
            # 1. persist, best effort
            try:
                await self._store.mark_failed_code(UUID(item.job.id), "interrupted", message, None)
            except Exception:
                # The database is failing too; the row stays ``printing`` and the next
                # start settles it. The worker must not die of it. Its end is not written, so
                # it is never evicted (like a tape job whose terminal write failed).
                logger.exception("Page job %s: backstop could not persist the end", item.job.id)
                self._unpersisted.add(item.job.id)
            # 2. the terminal state in memory (this releases the waiters), 3. the same event a
            # normal failure emits, 4. the outcome handler: the page may have printed.
            item.job.error_code = "interrupted"
            item.job.error_message = message
            item.job.error_msg = message
            with contextlib.suppress(InvalidStateTransitionError):
                JobStateMachine.transition(item.job, JobState.FAILED)
            if _state_of(item.job) == JobState.FAILED:
                self._notify_page_change(item.job, JobState.PRINTING, JobState.FAILED)
                try:
                    await notify_ended(
                        item.payload.kind,
                        UUID(item.job.id),
                        state="failed",
                        started=True,
                        error_code="interrupted",
                    )
                except Exception:
                    logger.exception("Page job %s: backstop outcome call failed", item.job.id)

    async def _resume_page_jobs(self, printer: PagePrinter, printer_id: UUID) -> None:
        """Resume tracking of the jobs the printer held across a hub restart.

        Runs before the worker takes anything from its queue, and whether or not the printer
        is paused: the job is at the printer already. One Get-Jobs ``not-completed`` asks what
        the printer still holds; a tracked id it does not list is looked up once, and ends
        ``interrupted`` only if the printer no longer knows it. If the printer cannot be
        asked, nothing is failed: the tracking resumes and waits like any tracked job (OC-23).
        """
        items = self._to_resume.pop(printer_id, [])
        if not items:
            return
        try:
            await self._resume_listed(printer, printer_id, items)
        finally:
            for item in items:
                self._resuming.pop(UUID(item.job.id), None)

    async def _resume_listed(
        self, printer: PagePrinter, printer_id: UUID, items: list[PageJob]
    ) -> None:
        try:
            listed: dict[int, JobInfo] | None = {
                j.job_id: j for j in await printer.client.get_jobs()
            }
        except IppError as exc:
            logger.info("Recovery: %s could not list its jobs (%s)", printer_id, type(exc).__name__)
            listed = None
        for item in items:
            if self._stopping or self._removing(printer_id):
                return
            ipp_job_id = (item.resume_result or {})["ipp_job_id"]
            expected = wire_job_name(item.payload.job_name, item.job.id)
            try:
                if listed is not None:
                    seen = listed.get(ipp_job_id)
                    if seen is not None:
                        # Listed under the stored id: ours only if the name and user are the
                        # hub's (the printer may have reused the id after a reboot).
                        foreign = not is_own_job(seen.name, seen.originating_user, expected)
                    else:
                        foreign = await self._printer_forgot(printer, ipp_job_id, expected)
                    if foreign:
                        await self._page_runner.end_forgotten(item)
                        continue
                # No await between this read and ``resume`` registering the job: a cancel
                # either landed before (and is passed on) or finds the job active.
                cancel = self._resuming.pop(UUID(item.job.id), False)
                await self._page_runner.resume(printer, item, cancel_requested=cancel)
            except asyncio.CancelledError:
                raise
            except Exception:
                await self._page_backstop(item, printer_id)

    @staticmethod
    async def _printer_forgot(printer: PagePrinter, ipp_job_id: int, expected_name: str) -> bool:
        """True when the printer has no such job, or the id now belongs to another job."""
        try:
            info = await printer.client.get_job(ipp_job_id)
        except IppNotFoundError:
            return True
        except IppError:
            return False
        return not is_own_job(info.name, info.originating_user, expected_name)

    async def _process_batch(
        self,
        printer: _PrinterLike,
        printer_id: UUID,
        batch: BatchJob,
    ) -> None:
        """One sub-job of a tape run (#277): groups of ``TAPE_GROUP_SIZE``, checked one by one.

        Each group is one ``print_images`` call followed by the printer's status check
        (``check_status``, the SNMP preflight; a printer without one is not checked). A group
        whose call and check pass is done. When either fails, the run stops: that group's
        outcome is unknown (``outcome_unknown``; the store keeps ``failed_restart``), every label
        after it, in this and the later sub-jobs, is not started (``not_started``), and a
        printer error pauses the printer. ``reprint_from`` picks it up from there.

        Between groups the worker honours a pause, a removal and a stop: the labels not taken
        stay ``queued``. A job cancelled before its group started is skipped.

        Gemini-Review G2 (PR #106): every item goes through JobStateMachine.transition, so
        ``wait_for_job`` and the events see each job.
        """
        if not await self._wait_until_active(printer_id):
            return
        run = self._runs.get(batch.run_id) if batch.run_id is not None else None
        # #347: the run moves on (waits for the next confirmation, or ends) in the same step as the
        # last group's labels turn done, before their rows are written: a client that sees every
        # label of the part done may continue at once, and the hub must already take it.
        moved_on = False
        to_cancel: list[Job] = []
        part = batch.part

        def move_on() -> None:
            # The run waits for the next part (bounded at once: the held limit is exact) or ends.
            # A cancel that emptied the part during the row writes has done it already
            # (``_settle_printing_run``): the run is then past this part, not to be advanced again.
            nonlocal moved_on
            moved_on = True
            if run is not None and part is not None and run.current != part:
                return
            if self._advance_run_now(run) and run is not None:
                to_cancel.extend(self._bound_held_runs_now(run))

        try:
            for start in range(0, len(batch.job_ids), TAPE_GROUP_SIZE):
                group = range(start, min(start + TAPE_GROUP_SIZE, len(batch.job_ids)))
                # #168: the recovered members of the group are drawn first, so the check below
                # sees a stop, a removal or a pause that came during their renders. A run whose
                # members all have their pictures awaits nothing here (unchanged path).
                drew = False
                for idx in group:
                    member = self._jobs.get(str(batch.job_ids[idx]))
                    if (
                        member is not None
                        and member.image_payload is None
                        and member.rerender is not None
                    ):
                        drew = True
                        await self._materialise(member)
                if (start > 0 or drew) and (
                    self._stopping
                    or self._removing(printer_id)
                    or not await self._wait_until_active(printer_id)
                ):
                    return  # the labels not taken stay ``queued``
                active, payloads = await self._take_group(printer_id, batch, group)
                if not active:
                    continue
                raw_images = await asyncio.gather(
                    *[asyncio.to_thread(Image.open, BytesIO(p)) for p in payloads]
                )
                images: list[Image.Image] = list(raw_images)
                later = [str(j) for j in batch.job_ids[group.stop :]]
                try:
                    await printer.print_images(images, tape_mm=batch.tape_mm, **batch.options)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    await self._record_roll_at_send(printer, [job.id for job in active])
                    # A refusal of the backend's own preflight sent nothing: the group did not
                    # print. Anything else may have happened while sending: unknown.
                    nothing_sent = isinstance(exc, PrinterError) and exc.nothing_sent
                    await self._stop_run(
                        printer_id, batch, run, active, later, exc, nothing_sent=nothing_sent
                    )
                    return
                await self._record_roll_at_send(printer, [job.id for job in active])
                check = getattr(printer, "check_status", None)
                if check is not None:
                    try:
                        await check()
                    except asyncio.CancelledError:
                        raise
                    except PrinterError as exc:
                        if exc.printed is None:  # the group was sent: its outcome is unknown
                            await self._stop_run(
                                printer_id, batch, run, active, later, exc, nothing_sent=False
                            )
                            return
                        all_printed = exc.printed >= len(active)
                        if (
                            all_printed
                            and not isinstance(exc, LabelsNotConfirmedError)
                            and not self._run_has_queued_after(batch, run, group.stop)
                        ):
                            # #393 F1: the run's last labels all printed, the bit came with the
                            # last one (the roll is used up): the run finishes, the printer
                            # pauses. A run is "stopped" only with labels left to start.
                            if isinstance(exc, _RECOVERABLE_PRINTER_ERRORS):
                                code = _printer_error_to_record(exc)[0]
                                await self.pause_printer(printer_id, reason=code)
                        elif not (all_printed and isinstance(exc, LabelsNotConfirmedError)):
                            # #393: the printer confirmed the first ``printed`` labels of the
                            # group (in print order); they are done, the rest failed (or, with
                            # all of them printed, the run stops after the group) and the run
                            # stops.
                            await self._stop_unconfirmed(printer_id, batch, run, active, later, exc)
                            return
                        # Every label confirmed (no error state, or nothing left to start): the
                        # group passed.
                    except Exception as exc:  # the group was sent: its outcome is unknown
                        await self._stop_run(
                            printer_id, batch, run, active, later, exc, nothing_sent=False
                        )
                        return
                # The last group that prints is the one after which nothing of the sub-job is queued
                # (labels after it may have been cancelled): not the last by position (#347). No
                # await from this check until ``_complete_group`` calls ``move_on``.
                last = not any(
                    (job := self._jobs.get(str(j))) is not None and job.state == JobState.QUEUED
                    for j in batch.job_ids[group.stop :]
                )
                await self._complete_group(
                    printer_id, batch, active, before_write=move_on if last else None
                )
                # Printed: the pictures are not needed any more (I3). A retry re-renders from the
                # row.
                self._drop_pictures(run, [job.id for job in active])
                if last:
                    break  # nothing of this sub-job is left to take
            logger.info("Batch %s: sub-job done on %s", batch.batch_id, printer_id)
            if not moved_on:  # the sub-job had nothing left to print (cancelled labels)
                move_on()
            await self._persist_cancelled(to_cancel)
        except BaseException:
            # The labels of limit-discarded runs are gone in memory already; their rows are
            # written even when the group's rows failed or the worker is cancelled (R1).
            if to_cancel:
                await self._persist_discarded(batch.run_id, to_cancel, keep_original=True)
            raise

    async def _wait_until_active(self, printer_id: UUID) -> bool:
        """Wait while the printer is paused; ``False`` when the worker must leave instead."""
        waited = False
        while self._worker_states.get(printer_id) == PrinterWorkerState.PAUSED:
            if self._stopping or self._removing(printer_id):
                return False
            waited = True
            await self._wait_for_resume(printer_id)
        return not (waited and self._removing(printer_id))

    async def _wait_for_resume(self, printer_id: UUID) -> None:
        """One wait of a pause loop.

        The resume event can be set while the printer is still paused (a removal or a stop wakes
        the worker; the caller's loop then leaves). Any other wake-up with the state still paused
        clears the event, or the loop would turn without ever yielding.
        """
        event = self._worker_resume_events[printer_id]
        await event.wait()
        if (
            self._worker_resume_events.get(printer_id) is event
            and self._worker_states.get(printer_id) == PrinterWorkerState.PAUSED
            and not self._stopping
            and not self._removing(printer_id)
        ):
            event.clear()

    async def _take_group(
        self, printer_id: UUID, batch: BatchJob, group: range
    ) -> tuple[list[Job], list[bytes]]:
        """QUEUED -> PRINTING for the labels of one group; returns the taken jobs and payloads.

        Gemini-Review G-R2-2 (PR #106): a job that cannot take PRINTING (cancelled) is not
        persisted as printing, and its payload is not sent (no phantom print).
        """
        active_jobs: list[Job] = []
        payloads: list[bytes] = []
        for idx in group:
            jid = batch.job_ids[idx]
            if idx > group.start and self._removing(printer_id):
                # #224: removed while the items were taken: the rest stays ``queued``; the
                # items already taken (rows ``printing``) print together.
                break
            job = self._jobs.get(str(jid))
            if job is None:
                logger.warning("Batch %s: job_id %s not in _jobs (cancelled?)", batch.batch_id, jid)
                continue
            # #168: ``_process_batch`` drew the recovered members already, so this awaits nothing;
            # a member that failed to draw is terminal and skipped like a cancelled one. A member
            # cancelled during its render fails the PRINTING transition and is skipped below.
            if not await self._materialise(job):
                continue
            try:
                JobStateMachine.transition(job, JobState.PRINTING)
                if not await self._store.mark_printing(UUID(job.id)):
                    self._veto_print(job)  # row cancelled via the API: skip item
                    continue
                self._notify_state_change(
                    job,
                    JobState.QUEUED,
                    JobState.PRINTING,
                    queue_depth=self._queue_depth(printer_id),
                )
                active_jobs.append(job)
                # A recovered member's batch slot is empty (``_recovered_batch``): its
                # picture was drawn onto the job above.
                payloads.append(batch.image_payloads[idx] or job.image_payload or b"")
            except InvalidStateTransitionError:
                logger.warning(
                    "Batch %s: job %s skipped — state already %s (cancelled?)",
                    batch.batch_id,
                    job.id,
                    job.state,
                )
        return active_jobs, payloads

    async def _complete_group(
        self,
        printer_id: UUID,
        batch: BatchJob,
        active: list[Job],
        *,
        before_write: Callable[[], None] | None = None,
    ) -> None:
        # Every printed label is completed in memory first (no await), then the rows are written
        # as one step that a removal timeout cannot cut short: the rest of the group printed
        # too and must not be reported ``failed_restart`` (263-64).
        completed: list[Job] = []
        for job in active:
            try:
                JobStateMachine.transition(job, JobState.COMPLETED)
            except InvalidStateTransitionError:
                logger.warning(
                    "Batch %s: success-transition of %s failed (state=%s)",
                    batch.batch_id,
                    job.id,
                    job.state,
                )
                continue
            self._notify_state_change(
                job,
                JobState.PRINTING,
                JobState.COMPLETED,
                queue_depth=self._queue_depth(printer_id),
            )
            completed.append(job)
        if before_write is not None:
            before_write()  # still the step that announced the labels done (#347)
        await self._persist_through_cancel(lambda: self._mark_done_all(completed))

    async def _mark_done_all(self, pending: list[Job]) -> None:
        """Write the rows of *pending* done; a label leaves the list once its row is written."""
        while pending:
            await self._store.mark_done(UUID(pending[0].id))
            pending.pop(0)

    async def _persist_through_cancel(self, write: Callable[[], Awaitable[None]]) -> None:
        """Run a store write that records a print that happened; if the worker is cancelled
        meanwhile (the removal timeout), write again to the end and re-raise the cancel.

        *write* must be safe to repeat (``mark_done`` is: a row that is not ``printing`` is left).
        """
        try:
            await write()
        except asyncio.CancelledError:
            with contextlib.suppress(Exception):
                await asyncio.shield(write())
            raise

    def _run_has_queued_after(self, batch: BatchJob, run: TapeRun | None, stop: int) -> bool:
        """A label after the group (this sub-job's or a later one's) is still queued."""
        keys = [str(j) for j in batch.job_ids[stop:]]
        if run is not None and run.current < len(run.sub_jobs):
            keys += run.job_ids[run.sub_jobs[run.current][1] :]
        return any(
            (job := self._jobs.get(key)) is not None and job.state == JobState.QUEUED
            for key in keys
        )

    async def _stop_unconfirmed(
        self,
        printer_id: UUID,
        batch: BatchJob,
        run: TapeRun | None,
        active: list[Job],
        later: list[str],
        exc: PrinterError,
    ) -> None:
        """#393: the first ``exc.printed`` labels of the group printed, the rest did not.

        The printed ones are completed like a group that passed; the others fail with the
        error's code (``labels_not_confirmed``, or the blocking bit's, e.g. ``tape_empty``),
        every label after the group is not started, and the run stops so that ``reprint_from``
        starts at the first label that did not print. A blocking bit pauses the printer as
        always; a plain shortfall does not.
        """
        count = max(0, min(exc.printed or 0, len(active)))
        printed = active[:count]
        # The part this group belongs to, taken before the rows are written: a cancel of the
        # part's other labels in that window ends the part and moves the run on (M3).
        part = run.current if run is not None else None
        # With every label printed the run stops right after the group: nothing of it is
        # reprinted, a reprint starts at the first label that was not started.
        resume_at = (
            run.job_ids.index(active[-1].id) + 1
            if run is not None and active and count >= len(active)
            else None
        )
        if printed:
            await self._complete_group(printer_id, batch, printed)
            self._drop_pictures(run, [job.id for job in printed])
        await self._stop_run(
            printer_id,
            batch,
            run,
            active[count:],
            later,
            exc,
            nothing_sent=False,
            not_printed=True,
            resume_at=resume_at,
            part=part,
        )

    async def _stop_run(
        self,
        printer_id: UUID,
        batch: BatchJob,
        run: TapeRun | None,
        active: list[Job],
        later: list[str],
        exc: Exception,
        *,
        nothing_sent: bool,
        not_printed: bool = False,
        resume_at: int | None = None,
        part: int | None = None,
    ) -> None:
        """A group failed and the run stops; every label after the group is not started.

        *not_printed* (#393, an error with a known printed count): *active* are the labels the
        printer did not print. They fail with the error's code (a reprint starts at the first of
        them, as after a refusal: ``stop_kind`` ``refused``). A plain shortfall
        (``LabelsNotConfirmedError``) does not pause the printer. *resume_at*: the group printed
        completely (*active* is empty); the run stops before this index of its print order.

        *nothing_sent* (the backend refused before sending, ``PrinterError.nothing_sent``): the
        group's labels did not print; they fail with the real error code. Otherwise the group's
        outcome is unknown (``outcome_unknown``; the store keeps ``failed_restart``).

        Order (M1): the printer is paused first, then the run turns ``stopped`` with all labels
        set in memory (no await in between), then the events, then the store. A reprint that
        follows any event finds a stopped run and a printer it may resume.

        *part*: the sub-job of the group, taken before any await of the caller. A cancel of the
        part's last queued labels while this stop waited may have moved the run on to the next
        part (or finished it); the stop applies to the group's part, not the one it moved to.
        """
        if run is not None and part is None:
            part = run.current
        if isinstance(exc, PrinterError):
            cause, cause_msg, cause_detail = _printer_error_to_record(exc)
        else:
            cause, cause_msg, cause_detail = (
                "batch_failed",
                f"batch print failed: {type(exc).__name__}",
                None,
            )
        if (
            isinstance(exc, PrinterError)
            # A shortfall and a label too long for the tape are not the printer's state: the
            # printer stays free for the next job, as for a single job (audit run 27).
            and not isinstance(exc, (LabelsNotConfirmedError, TapeLabelTooLongError))
            and printer_id in self._worker_states
        ):
            await self.pause_printer(printer_id, reason=cause)
        if run is not None and self._runs.get(run.run_id) is not run:
            # Finished meanwhile: every label after the group was cancelled, nothing is held.
            run = None
        if run is not None:
            if part is not None:
                run.current = part
            later = [*later, *run.job_ids[run.sub_jobs[run.current][1] :]]
        group_failed: list[Job] = []  # jobs that took FAILED here (M8: only these are stored)
        if not_printed:
            code, message = cause, cause_msg
            detail: dict[str, Any] = dict(cause_detail or {})
        elif nothing_sent:
            code, message = cause, cause_msg
            detail = {**(cause_detail or {}), "nothing_sent": True}
        else:
            code = "outcome_unknown"
            message = f"The labels of this group may or may not have printed: {cause_msg}"
            detail = {"cause": cause, "cause_message": cause_msg, **(cause_detail or {})}
        for job in active:
            try:
                JobStateMachine.transition(job, JobState.FAILED)
            except InvalidStateTransitionError:
                logger.warning("Batch %s: %s already %s", batch.batch_id, job.id, job.state)
                continue
            job.error_code = code
            job.error_message = message
            job.error_msg = message
            job.error_detail = dict(detail)
            group_failed.append(job)
        not_started: list[Job] = []
        for key in later:
            waiting = self._jobs.get(key)
            if waiting is None or waiting.state != JobState.QUEUED:
                continue  # cancelled meanwhile: it stays cancelled
            JobStateMachine.transition(waiting, JobState.FAILED)
            waiting.error_code = "not_started"
            waiting.error_message = "The print stopped before this label."
            waiting.error_msg = waiting.error_message
            waiting.error_detail = {"cause": cause}
            not_started.append(waiting)
        not_printed = nothing_sent or not_printed
        if run is not None and (active or resume_at is not None):
            if active:
                first = run.job_ids.index(active[0].id)
                last = run.job_ids.index(active[-1].id)
                run.unknown = (first, first if not_printed else last + 1)
            else:
                assert resume_at is not None
                run.unknown = (resume_at, resume_at)
            run.stop_kind = "refused" if not_printed else "unknown"
            run.reprintable = {j.id for j in (*group_failed, *not_started)}
            run.state = "stopped"
            run.stop_code = cause
            run.held_since = time.monotonic()
            self._notify_run_change(run, "stopped")
        for job in group_failed:
            depth = self._queue_depth(printer_id)
            self._notify_state_change(job, JobState.PRINTING, JobState.FAILED, queue_depth=depth)
        for job in not_started:
            depth = self._queue_depth(printer_id)
            self._notify_state_change(job, JobState.QUEUED, JobState.FAILED, queue_depth=depth)
        for job in group_failed:
            if not_printed:
                await self._store.mark_failed(UUID(job.id), f"{cause}: {cause_msg}")
            else:
                await self._store.mark_failed_restart(UUID(job.id), f"outcome_unknown: {cause}")
        for job in not_started:
            await self._store.mark_failed(UUID(job.id), f"not_started: {cause}")
        logger.warning(
            "Batch %s stopped on %s (%s, %s): %d labels in the group, %d not started",
            batch.batch_id,
            printer_id,
            cause,
            "not printed"
            if not_printed and not nothing_sent
            else ("nothing sent" if nothing_sent else "outcome unknown"),
            len(group_failed),
            len(not_started),
            exc_info=exc,
        )
        if run is not None and run.state == "stopped":
            await self._bound_held_runs(run)

    def _advance_run_now(self, run: TapeRun | None) -> bool:
        """After a sub-job: wait for the confirmation of the next one, or forget a finished run.

        No await (#347): it runs in the step that announces the sub-job's last labels done.
        Returns whether the run now waits; the caller then bounds the held runs.
        """
        if run is None or self._runs.get(run.run_id) is not run or run.state != "printing":
            return False
        nxt = self._next_open_part(run, run.current + 1)
        if nxt is None:
            del self._runs[run.run_id]
            return False
        run.current = nxt
        run.state = "awaiting_confirmation"
        run.held_since = time.monotonic()
        # No job event follows this state: the jobs page learns of the waiting run here.
        self._notify_run_change(run, "awaiting_confirmation")
        logger.info("Run %s: sub-job %d waits for a confirmation", run.run_id, nxt + 1)
        return True

    def _next_open_part(self, run: TapeRun, start: int) -> int | None:
        """The first sub-job from *start* on with a queued label, or ``None``."""
        for nxt in range(start, len(run.sub_jobs)):
            s, e = run.sub_jobs[nxt]
            if any(
                (job := self._jobs.get(j)) is not None and job.state == JobState.QUEUED
                for j in run.job_ids[s:e]
            ):
                return nxt
        return None

    def _settle_printing_run(self, job_id: str) -> tuple[UUID | None, list[Job]]:
        """A label of a printing part was cancelled (#347 re-review R2): when nothing of that part
        is queued or at the printer any more, the part is over in memory (its last group is only
        being written). The run then waits for the next part now, not after the writes.
        No await. Returns the run and the labels of runs the held limit discarded (to be stored)."""
        for run in list(self._runs.values()):
            if run.state != "printing" or job_id not in run.job_ids:
                continue
            s, e = run.sub_jobs[run.current]
            if job_id not in run.job_ids[s:e]:
                return None, []
            if any(
                (job := self._jobs.get(j)) is not None
                and job.state in (JobState.QUEUED, JobState.PRINTING)
                for j in run.job_ids[s:e]
            ):
                return None, []
            if self._advance_run_now(run):
                return run.run_id, self._bound_held_runs_now(run)
            return None, []
        return None, []

    def _settle_waiting_run(self, job_id: str) -> None:
        """A label of a waiting part was cancelled (#347 review M3): when nothing of that part is
        queued any more, the run waits for the next part with a queued label, or it is over.
        No await: it runs in the step of the cancel."""
        for run in list(self._runs.values()):
            if run.state != "awaiting_confirmation" or job_id not in run.job_ids:
                continue
            nxt = self._next_open_part(run, run.current)
            if nxt == run.current:
                return
            if nxt is None:
                del self._runs[run.run_id]
                self._drop_pictures(run, run.job_ids)
                self._notify_run_change(run, "finished")
                logger.info("Run %s: every waiting label was cancelled", run.run_id)
                return
            run.current = nxt
            self._notify_run_change(run, "awaiting_confirmation")
            return


def _state_of(job: Job) -> JobState:
    """The job's current state (read through a call: it changes across awaits)."""
    return job.state


async def load_manual_pauses(session: AsyncSession) -> dict[UUID, datetime]:
    """Printers whose ``printer_state.paused`` flag is set, with the time it was set.

    Pass the result to ``PrintQueue.start(initially_paused=...)``: a fresh queue
    starts every worker ACTIVE, so without it a printer the user stopped would
    print recovered jobs again after a restart while the UI still says Paused.
    """
    result = await session.execute(select(PrinterState).where(col(PrinterState.paused).is_(True)))
    paused: dict[UUID, datetime] = {}
    for row in result.scalars().all():
        since = row.updated_at
        paused[row.printer_id] = since if since.tzinfo else since.replace(tzinfo=UTC)
    return paused
