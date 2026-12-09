# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Pydantic schemas for the Printers aggregate (Phase 6a REST API).

References:
    docs/superpowers/specs/2026-05-16-phase6a-rest-api-design.md — Printers section
    docs/superpowers/plans/2026-05-16-phase6a-rest-api.md — Task 1 Step 1
"""

from __future__ import annotations

import dataclasses
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_serializer

from app.printer_backends.tape_confirmation import ConfirmationRecord, TapeSendState
from app.schemas._datetime import serialize_datetime_utc
from app.schemas.label_layout import LayoutDefault
from app.schemas.tape import TapeColourName

CONNECTION_READ_DOC = (
    "Connection of the printer. A tape printer's ``snmp`` object carries ``discover`` and "
    "``community_set`` (true when a community is stored); the SNMP community itself is never "
    "returned (#296). Only an admin key receives a tape printer's connection (``host``, "
    "``port``, ``snmp``); every other key gets an empty object (#234)."
)


class PrintConfirmationRead(BaseModel):
    """How a tape printer confirms that a label printed (#393), found by its last test print."""

    channel: Literal["ipp", "label_counter", "none"] = Field(
        description=(
            "``ipp``: the printer reports the job state; ``label_counter``: its label counter "
            "is read before and after; ``none``: neither works, a sent label counts as printed"
        )
    )
    confirm_transport: Literal["ipp", "raw"] = Field(
        description="``ipp``: labels go out as an IPP job; ``raw``: over TCP port 9100"
    )
    label_counter: bool = Field(description="The label counter rose by exactly the labels sent")
    counter_read: bool = Field(
        description=(
            "``false`` while the hub does not read the label counter, because the printer "
            "refused it several times in a row; ``channel`` is then ``none``. It is asked again "
            "after an hour, with every test print and after a restart; for an attached printer "
            "this follows what the hub does now, not only the last stored record"
        )
    )
    ipp_incomplete: bool = Field(
        description=(
            "``true`` when the printer took a test print's IPP job and did not complete it "
            "without a fault to explain it; test prints then stay on TCP 9100 until the host or "
            "port changes"
        )
    )
    confirmed_at: datetime = Field(description="When the test print found it")

    @field_serializer("confirmed_at")
    def _serialise_confirmed_at(self, dt: datetime, _info: object) -> str:
        return serialize_datetime_utc(dt, _info)

    @classmethod
    def from_stored(
        cls, stored: object, live: TapeSendState | None = None
    ) -> PrintConfirmationRead | None:
        """The read view of a stored record; ``None`` for none (never test-printed).

        *live*: the attached backend's confirmation state. Whether the hub reads the label
        counter is then taken from it, not from the stored ``counter_off`` (#398): after a
        restart, and once the retry hour has passed, the hub asks for the counter again at
        once, and the view says so without waiting for a print to store it.
        """
        record = ConfirmationRecord.from_json(stored)
        if record is None:
            return None
        if live is not None:
            record = dataclasses.replace(record, counter_off=not live.ask_counter())
        return cls(
            channel=record.channel,
            confirm_transport=record.confirm_transport,
            label_counter=record.label_counter,
            counter_read=not record.counter_off,
            ipp_incomplete=record.ipp_incomplete,
            confirmed_at=record.confirmed_at,
        )


PRINT_CONFIRMATION_DOC = (
    "Tape printers (#393): how the printer confirms a print, found by its last test print; null "
    "when it was never test-printed since 1.7.0 (the hub then probes IPP when it sends)"
)


WiringState = Literal["wired", "not_wired", "disabled"]
# Why a stored printer could not be wired (#401, ADR 0056). Fixed codes: never exception text.
WiringReason = Literal[
    "model_unknown", "discovery_failed", "invalid_config", "secret_undecryptable", "unexpected"
]

WIRING_DOC = (
    "Whether the hub is connected to this printer: wired, not_wired (it could not be wired when it "
    "was last attached) or disabled (switched off on purpose). Kept in memory: a restart retries"
)
WIRING_REASON_DOC = (
    "Why the printer is not wired, as a fixed code: model_unknown, discovery_failed, "
    "invalid_config, secret_undecryptable (the stored SNMP community cannot be read with this "
    "hub's LABELYARD_SECRET_KEY; enter it again) or unexpected. Never the error text; null "
    "when wired, disabled or unknown"
)
WIRING_AT_DOC = "When the last wiring attempt failed; null unless the printer is not wired"


class PauseRead(BaseModel):
    """Why a printer is paused: ``user`` (manual) or ``printer_error`` (automatic)."""

    source: Literal["user", "printer_error"]
    reason_code: str
    since: datetime

    @field_serializer("since")
    def _serialise_since(self, dt: datetime, _info: object) -> str:
        return serialize_datetime_utc(dt, _info)


class PrinterRead(BaseModel):
    """Full representation of a Printer row, augmented with the paused flag.

    ``paused`` is joined from the ``printer_state`` table; it defaults to
    ``False`` for printers whose state row was not yet created (safe — the
    DB lifespan helper creates state rows at startup, so this only matters
    in tests or during the very first boot).
    """

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    slug: str = ""
    name: str
    model: str
    backend: str
    connection: dict[str, object] = Field(description=CONNECTION_READ_DOC)
    enabled: bool
    paused: bool  # DB flag OR queue worker paused — always set explicitly by callers
    pause: PauseRead | None = None  # reason, when the queue knows one
    created_at: datetime
    updated_at: datetime
    hardware_id: str | None = Field(
        default=None,
        description="Stored device serial, IPP printer-uuid or MAC; admin callers only, else null",
    )
    hardware_id_kind: str | None = Field(
        default=None, description="serial | ipp_uuid | mac; admin callers only, else null"
    )
    hardware_id_seen_at: datetime | None = Field(
        default=None, description="When a probe last saw the stored device; admin callers only"
    )

    observed_id: str | None = Field(
        default=None, description="The differing device of a flagged swap; admin callers only"
    )
    observed_kind: str | None = Field(
        default=None, description="serial | ipp_uuid | mac; admin callers only, else null"
    )
    layout_defaults: dict[str, LayoutDefault] = Field(
        default_factory=dict,
        description=(
            "Stored label layout per tape width in mm (#258), keyed by the width as a string; "
            "the print dialog preselects it. A missing width uses the tape default "
            "(62 and 102 mm across/compact, else along)"
        ),
    )
    print_confirmation: PrintConfirmationRead | None = Field(
        default=None, description=PRINT_CONFIRMATION_DOC
    )
    wiring: WiringState = Field(default="wired", description=WIRING_DOC)
    wiring_reason: WiringReason | None = Field(default=None, description=WIRING_REASON_DOC)
    wiring_at: datetime | None = Field(default=None, description=WIRING_AT_DOC)

    @field_serializer("created_at", "updated_at")
    def _serialise_datetimes(self, dt: datetime, _info: object) -> str:
        return serialize_datetime_utc(dt, _info)

    @field_serializer("wiring_at")
    def _serialise_wiring_at(self, dt: datetime | None, _info: object) -> str | None:
        return serialize_datetime_utc(dt, _info) if dt is not None else None

    @field_serializer("hardware_id_seen_at")
    def _serialise_seen_at(self, dt: datetime | None, _info: object) -> str | None:
        return serialize_datetime_utc(dt, _info) if dt is not None else None


class ReasonRead(BaseModel):
    """One ``printer-state-reasons`` keyword of a page printer (severity suffix removed)."""

    keyword: str
    severity: Literal["report", "warning", "error"]
    blocking: bool


class MarkerRead(BaseModel):
    """One supply (toner, ink, waste container) of a page printer."""

    name: str
    color: str | None
    type: str | None
    level_percent: int | None
    some_remaining: bool
    low: bool
    empty: bool


class TrayStatusRead(BaseModel):
    """A configured tray of a page printer plus what the printer reports as loaded in it."""

    key: str
    label: str
    load_hint: str | None
    enabled: bool
    is_default: bool
    media: str | None = Field(
        default=None, description="Loaded media as the printer reports it; None when not reported"
    )


class TapeRead(BaseModel):
    """The tape loaded in a polled tape printer (``GET /printers/{id}/tape``)."""

    width_mm: int = Field(description="Width of the loaded tape in mm")
    label: str = Field(description='Display label from the printer model, e.g. "62mm DK"')
    media_raw: str | None = Field(
        default=None, description="The media name text as the printer reported it"
    )
    colour: TapeColourName | None = Field(
        default=None, description="Tape colour from the operator's roll record; None if unknown"
    )


class RollRead(BaseModel):
    """The roll recorded for a printer (``GET/PUT /printers/{id}/roll``)."""

    width_mm: int | None = Field(default=None, description="Width of the roll last seen, in mm")
    media_raw: str | None = Field(
        default=None, description="The media name text of the roll as the printer reported it"
    )
    colour: TapeColourName | None = Field(
        default=None, description="Tape colour the operator gave this roll; None if unknown"
    )
    set_at: datetime | None = Field(default=None, description="When the colour was recorded")
    prompt_pending: bool = Field(
        default=False, description="True while the operator is still to be asked for the colour"
    )

    @field_serializer("set_at")
    def _serialise_set_at(self, dt: datetime | None, _info: object) -> str | None:
        return serialize_datetime_utc(dt, _info) if dt is not None else None


class RollColourUpdate(BaseModel):
    """Body of ``PUT /printers/{id}/roll``."""

    model_config = ConfigDict(extra="forbid")

    colour: TapeColourName | None = Field(
        description="The tape colour; null skips the question and clears a recorded colour"
    )
    width_mm: int | None = Field(
        default=None,
        description=(
            "Width of the roll the operator saw. When given and different from the stored "
            "roll, the call answers 409 roll-changed instead of colouring the new roll."
        ),
    )
    media_raw: str | None = Field(
        default=None,
        description="The roll media_raw the operator saw; checked like width_mm when given",
    )


class CalibrationPrintRead(BaseModel):
    """The newest calibration page the hub printed: the tray it came from and when."""

    tray: str
    at: datetime

    @field_serializer("at")
    def _serialise_at(self, dt: datetime, _info: object) -> str:
        return serialize_datetime_utc(dt, _info)


class PrinterStatus(BaseModel):
    """Printer status sourced from the printer_status_cache table.

    The endpoint reads the cache row written by StatusProbeProducer instead
    of doing a synchronous SNMP probe inline.  This makes the response fast
    (<10 ms) even when the printer is offline.

    ``tape_loaded`` is a human-readable string such as
    ``"12mm laminated black/clear"`` or ``None`` when no tape is inserted.
    ``error_state`` mirrors the active PrinterError flags as a string, or
    ``None`` when the printer is ready.
    ``captured_at`` is the UTC timestamp of the probe that last updated the
    cache row.  ``None`` means no successful answer yet: either no probe has completed
    or every probe so far failed (``online`` is then ``False`` with ``last_error``).
    For a page printer (``kind="page"``) that went offline it stays the time of the last
    *successful* reading; ``online`` and ``last_error`` tell that it is stale.
    ``last_probe_age_s`` is the age of the cached reading in seconds (for an
    offline page printer: since its last successful reading).
    ``last_error`` is the error class name of the most recent failed probe.
    ``note`` carries a human-readable hint (e.g. "No probe yet").
    ``polled`` is ``False`` when no status producer runs for the printer (SNMP discovery
    off, printer disabled or not wired). ``stale`` is ``True`` when the last probe attempt
    (``printer_status_cache.updated_at``) is older than
    ``max(90, 3 * probe interval, 2 * max backoff)`` seconds (an IPP printer that stopped answering
    is probed with a backoff of up to 300 s, so its bound is 600 s),
    or implausibly in the future. For an unpolled or stale printer ``online`` is
    ``None`` and the cached values (tape, error state, markers, trays) are not returned;
    ``captured_at`` and ``last_probe_age_s`` stay so a client can show how old the last
    reading is.
    """

    printer_id: UUID
    online: bool | None = Field(
        default=None,
        description="True when the printer responded to the last SNMP probe; None = no probe yet",
    )
    tape_loaded: str | None = Field(
        default=None,
        description='e.g. "12mm laminated black/clear"; None when no tape is loaded',
    )
    tape_width_mm: int | None = Field(
        default=None,
        description="Width of the loaded tape in mm; None when no tape is loaded or unknown",
    )
    media_kind: Literal["continuous", "die_cut"] | None = Field(
        default=None,
        description=(
            "Kind of the loaded roll, derived from the media name the printer reports: "
            "``continuous`` (width only) or ``die_cut`` (a label length is named); None when no "
            "roll is loaded, the printer reports nothing recognisable, or the status is stale or "
            "unpolled. "
            "Printing on a ``die_cut`` roll is refused with 409 ``media_type_mismatch``."
        ),
    )
    label_length_mm: int | None = Field(
        default=None,
        description=(
            "Label length in mm of a ``die_cut`` roll; None for a continuous roll or when unknown"
        ),
    )
    tape_colour: TapeColourName | None = Field(
        default=None,
        description=(
            "Tape colour from the operator's roll record. The printer reports none over the "
            "network, so this stays None until a roll is recorded."
        ),
    )
    roll_prompt: bool = Field(
        default=False,
        description=(
            "True when the roll changed and the operator is still to be asked for the tape "
            "colour (``PUT /printers/{id}/roll``); False for an unpolled or stale printer"
        ),
    )
    error_state: str | None = Field(
        default=None,
        description="Active error flags as a string; None when printer is ready",
    )
    error_flags: list[str] = Field(
        default_factory=list,
        description=(
            "Active RFC 3805 error flags of a fresh tape reading (e.g. ``doorOpen``, ``noPaper``) "
            "in bit order, for a client to put into words. Empty when the printer is ready, "
            "offline, not polled or stale, and for page printers."
        ),
    )
    captured_at: datetime | None = Field(
        default=None,
        description=(
            "UTC timestamp of the probe that produced this reading; None if the printer has "
            "not answered yet (no probe yet, or only failed probes). "
            "A page printer that went offline keeps the time of its last successful reading."
        ),
    )
    last_probe_age_s: int | None = Field(
        default=None,
        description=(
            "Age of the cached reading in seconds; for an offline page printer, "
            "since its last successful reading"
        ),
    )
    last_error: str | None = Field(
        default=None,
        description=(
            "Error class name of the most recent failed probe "
            "(the full message is in the server log)"
        ),
    )
    note: str | None = Field(
        default=None,
        description="Human-readable hint, e.g. 'No probe yet'",
    )
    stale: bool = Field(
        default=False,
        description="True when the last probe attempt is older than the staleness bound",
    )
    polled: bool = Field(
        default=True,
        description="False when no status producer runs for this printer",
    )
    identity_mismatch: bool = Field(
        default=False,
        description=(
            "True while the device behind the printer's address differs from the one the hub "
            "stored (a swapped printer). Sheet and calibration jobs are held meanwhile. Only the "
            "flag is returned here; the identity values are for admins."
        ),
    )
    # Page printers (IPP) only; all ``None`` for tape printers.
    kind: Literal["tape", "page"] | None = Field(
        default=None, description="'page' for IPP page printers; None for tape printers"
    )
    printer_state: Literal["idle", "printing", "stopped"] | None = None
    state_reasons: list[ReasonRead] | None = None
    markers: list[MarkerRead] | None = None
    trays: list[TrayStatusRead] | None = None
    jobs_ahead: int | None = Field(
        default=None, description="Jobs on the printer ahead of the hub's own"
    )
    last_sheet_tray: str | None = Field(
        default=None,
        description=(
            "Tray key of the newest queued, printing or finished sheet page job of this printer "
            "(any API key); None for tape printers and when none exists. Filled on every branch "
            "of the status, also for an unpolled or stale printer."
        ),
    )
    last_calibration_print: CalibrationPrintRead | None = Field(
        default=None,
        description=(
            "Tray and time of the newest queued, printing or finished calibration page job of "
            "this printer; None for tape printers and when none exists."
        ),
    )

    @field_serializer("captured_at")
    def _serialise_captured_at(self, dt: datetime | None, _info: object) -> str | None:
        if dt is None:
            return None
        return serialize_datetime_utc(dt, _info)
