# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""SQLModel tables for the sheet archive (spec 7.1).

All lengths are integer hundredths of a millimetre (D16). ``sheet_cells.job_id`` is a plain
UUID column and deliberately not a foreign key (OC-39): a cell must survive its job row.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    false,
)
from sqlmodel import Column, Field, SQLModel


def _now() -> datetime:
    return datetime.now(UTC)


def _dt(*, nullable: bool = False) -> Column[Any]:
    return Column(DateTime(timezone=True), nullable=nullable)


class SheetType(SQLModel, table=True):
    __tablename__ = "sheet_types"
    __table_args__ = (
        CheckConstraint("origin IN ('seed','custom','imported')", name="ck_sheet_types_origin"),
        CheckConstraint(
            "id_placement IN ('auto','margin','back_side','cell')",
            name="ck_sheet_types_id_placement",
        ),
        CheckConstraint(
            "id_margin_band IN ('auto','top','bottom','left','right')",
            name="ck_sheet_types_id_margin_band",
        ),
        CheckConstraint(
            "id_margin_align IN ('start','end')", name="ck_sheet_types_id_margin_align"
        ),
        CheckConstraint("id_margin_offset_hmm >= 0", name="ck_sheet_types_id_margin_offset"),
    )

    id: UUID = Field(default_factory=uuid4, sa_column=Column(Uuid, primary_key=True))
    key: str = Field(sa_column=Column(String, nullable=False, unique=True))
    prefix: str = Field(sa_column=Column(String, nullable=False, unique=True))
    vendor: str | None = Field(default=None, sa_column=Column(String, nullable=True))
    product_codes: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    description: str | None = Field(default=None, sa_column=Column(String, nullable=True))
    allow_qr: bool = Field(default=False, sa_column=Column(Boolean, nullable=False))
    verified: bool = Field(default=False, sa_column=Column(Boolean, nullable=False))
    origin: str = Field(sa_column=Column(String, nullable=False))
    source_name: str | None = Field(default=None, sa_column=Column(String, nullable=True))
    source_url: str | None = Field(default=None, sa_column=Column(String, nullable=True))
    notes: str | None = Field(default=None, sa_column=Column(String, nullable=True))
    archived_at: datetime | None = Field(default=None, sa_column=_dt(nullable=True))
    created_at: datetime = Field(default_factory=_now, sa_column=_dt())
    updated_at: datetime = Field(default_factory=_now, sa_column=_dt())
    created_by: str | None = Field(default=None, sa_column=Column(String, nullable=True))
    # Where the sheet code of a new sheet goes (#350, R-350-1): ``auto`` resolves to ``margin``
    # or ``back_side`` (``app.sheets.id_placement``); ``id_cell`` is the preferred ID cell of a
    # ``cell`` sheet; ``backing_design_id`` names the vendor print on the back of the liner.
    id_placement: str = Field(
        default="auto",
        sa_column=Column(String, nullable=False, server_default="auto"),
    )
    id_cell: int | None = Field(default=None, sa_column=Column(Integer, nullable=True))
    backing_design_id: UUID | None = Field(
        default=None, sa_column=Column(Uuid, ForeignKey("backing_designs.id"), nullable=True)
    )
    # Catalog provenance (ADR 0028, #335): the catalog entry this type is a copy of, the
    # installed revision and the fields hash of the entry's type fields at install. ``None`` for
    # a custom or imported type, and for a type installed from the catalog under a new key.
    catalog_key: str | None = Field(default=None, sa_column=Column(String, nullable=True))
    catalog_revision: int | None = Field(default=None, sa_column=Column(Integer, nullable=True))
    catalog_fields_hash: str | None = Field(default=None, sa_column=Column(String, nullable=True))
    # Where the margin sheet code goes and what it keeps clear of (#246, ADR 0023 D33): the band
    # (``auto`` is the choice of 1.7.x), the end it starts from, the offset along the band in
    # hundredths of a millimetre (D16), the type's own keep-out zones on the front (``{"x", "y",
    # "w", "h", "note"}``, at most 16) and a linked preprint preset, whose zones add to them.
    id_margin_band: str = Field(
        default="auto", sa_column=Column(String, nullable=False, server_default="auto")
    )
    id_margin_align: str = Field(
        default="start", sa_column=Column(String, nullable=False, server_default="start")
    )
    id_margin_offset_hmm: int = Field(
        default=0, sa_column=Column(Integer, nullable=False, server_default="0")
    )
    preprint_zones: list[dict[str, Any]] = Field(
        default_factory=list,
        sa_column=Column(JSON, nullable=False, server_default="[]"),
    )
    preprint_preset_id: UUID | None = Field(
        default=None, sa_column=Column(Uuid, ForeignKey("preprint_presets.id"), nullable=True)
    )


class SheetTypeVersion(SQLModel, table=True):
    """Immutable after insert; geometry in hundredths of a millimetre (D16)."""

    __tablename__ = "sheet_type_versions"
    __table_args__ = (
        UniqueConstraint("type_id", "version", name="uq_sheet_type_versions_type_version"),
        CheckConstraint("shape IN ('rectangle','round')", name="ck_sheet_type_versions_shape"),
        CheckConstraint("page_size IN ('A4','Letter')", name="ck_sheet_type_versions_page_size"),
    )

    id: UUID = Field(default_factory=uuid4, sa_column=Column(Uuid, primary_key=True))
    type_id: UUID = Field(sa_column=Column(Uuid, ForeignKey("sheet_types.id"), nullable=False))
    version: int = Field(sa_column=Column(Integer, nullable=False))
    page_size: str = Field(sa_column=Column(String, nullable=False))
    page_w: int = Field(sa_column=Column(Integer, nullable=False))  # D16
    page_h: int = Field(sa_column=Column(Integer, nullable=False))  # D16
    label_w: int = Field(sa_column=Column(Integer, nullable=False))  # D16
    label_h: int = Field(sa_column=Column(Integer, nullable=False))  # D16
    cols: int = Field(sa_column=Column(Integer, nullable=False))
    rows: int = Field(sa_column=Column(Integer, nullable=False))
    pitch_x: int = Field(sa_column=Column(Integer, nullable=False))  # D16
    pitch_y: int = Field(sa_column=Column(Integer, nullable=False))  # D16
    margin_top: int = Field(sa_column=Column(Integer, nullable=False))  # D16
    margin_left: int = Field(sa_column=Column(Integer, nullable=False))  # D16
    corner_radius: int | None = Field(default=None, sa_column=Column(Integer, nullable=True))  # D16
    shape: str = Field(sa_column=Column(String, nullable=False))
    geometry_hash: str = Field(sa_column=Column(String, nullable=False))
    created_at: datetime = Field(default_factory=_now, sa_column=_dt())
    created_by: str | None = Field(default=None, sa_column=Column(String, nullable=True))
    change_note: str | None = Field(default=None, sa_column=Column(String, nullable=True))


class SheetIdCounter(SQLModel, table=True):
    """Per-prefix counter; never decremented, never reset (spec 7.1)."""

    __tablename__ = "sheet_id_counters"

    prefix: str = Field(sa_column=Column(String, primary_key=True))
    next_value: int = Field(sa_column=Column(Integer, nullable=False))


class Sheet(SQLModel, table=True):
    __tablename__ = "sheets"
    __table_args__ = (
        CheckConstraint("state IN ('active','discarded')", name="ck_sheets_state"),
        CheckConstraint(
            "id_placement IN ('cell','margin','manual','back_side')",
            name="ck_sheets_id_placement",
        ),
        Index("ix_sheets_type_state", "type_id", "state"),
    )

    id: UUID = Field(default_factory=uuid4, sa_column=Column(Uuid, primary_key=True))
    code: str = Field(sa_column=Column(String, nullable=False, unique=True))
    type_id: UUID = Field(sa_column=Column(Uuid, ForeignKey("sheet_types.id"), nullable=False))
    # D14: the version is pinned for the life of the sheet.
    type_version_id: UUID = Field(
        sa_column=Column(Uuid, ForeignKey("sheet_type_versions.id"), nullable=False)
    )
    state: str = Field(default="active", sa_column=Column(String, nullable=False))
    discarded_at: datetime | None = Field(default=None, sa_column=_dt(nullable=True))
    discarded_by: str | None = Field(default=None, sa_column=Column(String, nullable=True))
    # #350 review M5: who switched an unprinted margin sheet to the code on the back. A manual
    # sheet keeps its placement and gets an extra back side instead (``back_side_state``).
    placement_changed_at: datetime | None = Field(default=None, sa_column=_dt(nullable=True))
    placement_changed_by: str | None = Field(default=None, sa_column=Column(String, nullable=True))
    id_placement: str = Field(sa_column=Column(String, nullable=False))
    id_printed: bool = Field(default=False, sa_column=Column(Boolean, nullable=False))
    # An extra code on the back of a sheet whose code is printed elsewhere (1.7.0 acceptance):
    # ``None`` (never asked for), ``pending`` (queued, not confirmed) or ``confirmed``. A
    # ``back_side`` sheet keeps using ``id_printed``.
    back_side_state: str | None = Field(default=None, sa_column=Column(String, nullable=True))
    # The preferred ID cell of a ``cell`` sheet (R-350-7); taken when it is free.
    id_cell_no: int | None = Field(default=None, sa_column=Column(Integer, nullable=True))
    # The feed-direction mark (spec 10.2a) has its own flag, independent of ``id_printed``.
    feed_mark_printed: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, server_default=false()),
    )
    note: str | None = Field(default=None, sa_column=Column(String, nullable=True))
    # #246: where the printed margin code sits (``{"x", "y", "w", "h"}`` in hmm, page
    # coordinates), recorded with ``id_printed``; a feed mark printed later keeps it free.
    # ``None`` for a code printed by 1.7.x or not printed in the margin.
    margin_id_rect: dict[str, Any] | None = Field(
        default=None, sa_column=Column(JSON, nullable=True)
    )
    # Likewise the printed feed mark's box (``{"x", "y", "w", "h"}``), with
    # ``feed_mark_printed``; ``None`` for a mark printed by 1.7.x (at the top band's right end).
    feed_mark_rect: dict[str, Any] | None = Field(
        default=None, sa_column=Column(JSON, nullable=True)
    )
    created_at: datetime = Field(default_factory=_now, sa_column=_dt())
    created_by: str | None = Field(default=None, sa_column=Column(String, nullable=True))
    last_used_at: datetime | None = Field(default=None, sa_column=_dt(nullable=True))


class SheetCell(SQLModel, table=True):
    """One row per non-free cell; a free cell has no row."""

    __tablename__ = "sheet_cells"
    __table_args__ = (
        CheckConstraint("state IN ('reserved','used','unconfirmed')", name="ck_sheet_cells_state"),
        Index("ix_sheet_cells_source_ref", "source", "ref"),
        Index("ix_sheet_cells_job_id", "job_id"),
    )

    sheet_id: UUID = Field(sa_column=Column(Uuid, ForeignKey("sheets.id"), primary_key=True))
    cell_no: int = Field(sa_column=Column(Integer, primary_key=True, autoincrement=False))
    state: str = Field(sa_column=Column(String, nullable=False))
    # Plain column, not a foreign key (OC-39): the cell outlives its job row.
    job_id: UUID | None = Field(default=None, sa_column=Column(Uuid, nullable=True))
    source: str = Field(sa_column=Column(String, nullable=False))
    purpose: str | None = Field(
        default=None, sa_column=Column(String, nullable=True)
    )  # <= 120 chars
    ref: str | None = Field(default=None, sa_column=Column(String, nullable=True))
    marked_by_hand: bool = Field(default=False, sa_column=Column(Boolean, nullable=False))
    updated_at: datetime = Field(default_factory=_now, sa_column=_dt())
    updated_by: str | None = Field(default=None, sa_column=Column(String, nullable=True))
    # #248: what the hub printed into the cell, written at reservation (``cell_label``): source,
    # ref, purpose, content type, the whole label data and the layout; at most 4 KiB as compact
    # JSON. ``None`` for a hand mark, the sheet ID label and every cell printed before 1.8.0.
    label: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON, nullable=True))
    # When the cell turned ``used`` by a print (the job's end, or the resolve by hand).
    printed_at: datetime | None = Field(default=None, sa_column=_dt(nullable=True))


class SheetWriteLock(SQLModel, table=True):
    """Single-row table; writing it first takes SQLite's write lock (``write_lock``)."""

    __tablename__ = "sheet_write_lock"
    __table_args__ = (CheckConstraint("id = 1", name="ck_sheet_write_lock_single_row"),)

    id: int = Field(default=1, sa_column=Column(Integer, primary_key=True, autoincrement=False))
    seq: int = Field(sa_column=Column(Integer, nullable=False))
